"""Sparse direct solves: Intel MKL PARDISO when installed (about 10x faster on 3D stiffness
matrices), SuperLU otherwise. splu(A).solve(b) is a drop-in for scipy's, including the
RuntimeError on a singular matrix that the solvers use to detect unrestrained parts.

PARDISO is called directly (not through pypardiso's solver, which converts the index arrays
on every solve). Three things keep it fast:
- symmetric matrices (stiffness, mass: symmetric to round-off) are factored as symmetric
  indefinite, mtype -2: half the memory and about twice as fast as the general mtype 11;
- the 1-based index arrays PARDISO wants are made once per sparsity pattern;
- a released factorization keeps its fill-reducing reordering, and the next matrix with the
  same pattern (a Newton iteration, a time step) reuses it and only refactors numerically;
- one step of iterative refinement per solve instead of MKL's default two (two after
  perturbed pivots); the residual stays at round-off.
"""

import ctypes
import os
import weakref

os.environ.setdefault("MKL_NUM_THREADS", str(max(1, min(8, (os.cpu_count() or 2) // 2))))
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu as _superlu
from pathlib import Path


def _mkl_path():
    """pypardiso searches the whole environment for mkl_rt on every solver it creates. Find it once."""
    import sys
    for folder, pattern in (("lib", "libmkl_rt.so*"), ("lib", "libmkl_rt*.dylib"), ("Library/bin", "mkl_rt*.dll")):
        hits = sorted(Path(sys.prefix, folder).glob(pattern), key=lambda p: len(str(p)))
        if hits:
            return str(hits[0])
    return None


if "PYPARDISO_MKL_RT" not in os.environ and (_found := _mkl_path()):
    os.environ["PYPARDISO_MKL_RT"] = _found
try:
    from pypardiso import PyPardisoSolver  # availability check, and the library it found

    _lib = PyPardisoSolver()._mkl_pardiso  # argtypes set by pypardiso
    _init = PyPardisoSolver().libmkl.pardisoinit
except Exception:  # not installed, or no MKL for this platform (Apple Silicon)
    PyPardisoSolver = None
    _lib = None

# Below this size SuperLU's lower overhead wins.
MIN_PARDISO = 3000
# Solve-node limits (nodes, 3 DOF each). PARDISO handles far larger direct solves than SuperLU.
DIRECT_LIMIT = 120000 if PyPardisoSolver is not None else 18000
ITERATIVE_ABOVE = 60000 if PyPardisoSolver is not None else 18000
# Treated as symmetric when every |a_ij - a_ji| is below this times max |a| (assembly round-off
# is about 1e-16 there; any physical asymmetry, friction or flow, is many orders larger).
SYMMETRY_TOLERANCE = 1e-14
_PT = np.int64 if ctypes.sizeof(ctypes.c_void_p) == 8 else np.int32


class PardisoError(Exception):
    """PARDISO's own error codes (out of memory, bad input), as pypardiso raised them."""


class _Pattern:
    """A CSR sparsity pattern with what PARDISO needs from it, made once and shared."""

    def __init__(self, A):
        self.n, self.nnz = A.shape[0], A.nnz
        # The matrix's own arrays (scipy never changes a matrix's index arrays in place).
        self.indptr, self.indices = A.indptr, A.indices
        self._general = self._transpose = None
        self.pools = {}  # mtype -> analysed handles whose factorizations were released

    def same(self, A):
        return (A.shape[0] == self.n and A.nnz == self.nnz and np.array_equal(A.indptr, self.indptr)
                and np.array_equal(A.indices, self.indices))

    def general(self):
        """1-based CSR arrays of the pattern itself, for the general factorization."""
        if self._general is None:
            self._general = ((self.indptr + 1).astype(np.int32), (self.indices + 1).astype(np.int32))
        return self._general

    def transpose(self):
        """The upper triangle of U = pattern(A) | pattern(A^T), for a symmetric factorization: per
        U entry (i, j), the positions in A.data of (i, j) and of (j, i) (nnz where A has none),
        and U's 1-based CSR arrays. Linear time (sparse transposes, no sorting of keys)."""
        if self._transpose is None:
            n, m = self.n, self.nnz
            Q = sparse.csr_matrix((np.arange(1, m + 1, dtype=np.float64), self.indices, self.indptr), shape=(n, n))
            # Both positions in one exact float: (i, j)'s + (m + 1) * (j, i)'s, 0 where absent.
            R = (Q + Q.T.tocsr() * float(m + 1)).tocsr()
            R.sort_indices()
            rows = np.repeat(np.arange(n, dtype=np.int32), np.diff(R.indptr))
            upper = R.indices >= rows
            code = R.data[upper].astype(np.int64)
            ja = (R.indices[upper] + 1).astype(np.int32)
            del R
            small = np.int32 if m < 2**31 - 1 else np.int64
            here, mirror = (code % (m + 1) - 1).astype(small), (code // (m + 1) - 1).astype(small)
            del code
            here[here < 0] = m
            mirror[mirror < 0] = m
            ia = np.concatenate([[1], np.cumsum(np.bincount(rows[upper], minlength=n)) + 1]).astype(np.int32)
            self._transpose = (here, mirror, ia, ja)
        return self._transpose


_patterns = []  # most recent first; two kept


def _pattern(A):
    for i, p in enumerate(_patterns):
        if p.same(A):
            _patterns.insert(0, _patterns.pop(i))
            return p
    p = _Pattern(A)
    _patterns.insert(0, p)
    for old in _patterns[2:]:
        for pool in old.pools.values():
            for handle in pool:
                _call(handle, -1, old.n, None, None, None)
    del _patterns[2:]
    return p


class _Handle:
    def __init__(self, mtype):
        self.pt = np.zeros(64, dtype=_PT)
        self.iparm = np.zeros(64, dtype=np.int32)
        self.mtype = mtype
        # MKL's defaults for this matrix type, then ours on top (iparm[0] = 1: use them).
        _init(self.pt.ctypes.data_as(ctypes.c_void_p), ctypes.byref(ctypes.c_int32(mtype)), self.iparm.ctypes.data_as(ctypes.c_void_p))
        self.iparm[0] = 1


def _call(handle, phase, n, a, ia, ja, b=None):
    """One pardiso() call. b: (n, k) Fortran-ordered right-hand sides; returns x like b."""
    error = ctypes.c_int32(0)
    i32 = ctypes.POINTER(ctypes.c_int32)
    f64 = ctypes.POINTER(ctypes.c_double)
    empty = np.zeros(1)
    nrhs = 1 if b is None else b.shape[1]
    x = np.zeros_like(b, order="F") if b is not None else np.zeros(1)
    b = b if b is not None else np.zeros(1)
    none = np.zeros(1, dtype=np.int32)
    _lib(handle.pt.ctypes.data_as(ctypes.POINTER(ctypes.c_int64 if _PT is np.int64 else ctypes.c_int32)),
         ctypes.byref(ctypes.c_int32(1)), ctypes.byref(ctypes.c_int32(1)), ctypes.byref(ctypes.c_int32(handle.mtype)),
         ctypes.byref(ctypes.c_int32(phase)), ctypes.byref(ctypes.c_int32(n)),
         (a if a is not None else empty).ctypes.data_as(f64), (ia if ia is not None else none).ctypes.data_as(i32),
         (ja if ja is not None else none).ctypes.data_as(i32), np.zeros(0, dtype=np.int32).ctypes.data_as(i32),
         ctypes.byref(ctypes.c_int32(nrhs)), handle.iparm.ctypes.data_as(i32), ctypes.byref(ctypes.c_int32(0)),
         b.ctypes.data_as(f64), x.ctypes.data_as(f64), ctypes.byref(error))
    if error.value != 0:
        raise PardisoError(f"PARDISO error {error.value}")
    return x


def _release(pattern, handle):
    """Free a factorization's L and U but keep its reordering for the next matrix of this pattern."""
    try:
        _call(handle, 0, pattern.n, None, None, None)
        pool = pattern.pools.setdefault(handle.mtype, [])
        pool.append(handle)
        while len(pool) > 1:
            _call(pool.pop(0), -1, pattern.n, None, None, None)
    except Exception:
        pass


def _symmetric_upper(pattern, data):
    """The upper triangle of the nearest symmetric matrix (in the 1-based arrays of
    pattern.transpose()), or None when the matrix is not symmetric to round-off. A function
    of its own so its temporaries are gone before PARDISO allocates the factors."""
    here, mirror = pattern.transpose()[:2]
    padded = np.append(data, 0.0)  # position nnz: an entry the matrix does not store
    values, other = padded[here], padded[mirror]
    del padded
    if np.abs(values - other).max(initial=0.0) > SYMMETRY_TOLERANCE * np.abs(data).max(initial=0.0):
        return None
    values += other
    values *= 0.5
    return values


class _Pardiso:
    def __init__(self, A):
        A = A.tocsr()
        A.sort_indices()
        if A.dtype != np.float64:
            A = A.astype(np.float64)
        if not np.diff(A.indptr).all():
            raise RuntimeError("Factor is exactly singular")
        self.A, self.shape = A, A.shape
        self.pattern = _pattern(A)
        self._factor(reuse=True)

    def _factor(self, reuse, general=False):
        p, A = self.pattern, self.A
        upper = None if general else _symmetric_upper(p, A.data)
        if upper is not None:
            self.a, (self.ia, self.ja), mtype = upper, p.transpose()[2:], -2
        else:
            self.a, (self.ia, self.ja), mtype = A.data, p.general(), 11
        symmetric = upper is not None
        pool = p.pools.get(mtype) if reuse else None
        self.reused = bool(pool)
        if getattr(self, "_release", None):
            self._release()  # a refactor: the old factorization goes back to the pool now
        self.handle = pool.pop() if pool else _Handle(mtype)
        self.symmetric = symmetric
        _call(self.handle, 22 if self.reused else 12, p.n, self.a, self.ia, self.ja)
        self.perturbed = self.handle.iparm[13] > 0
        # Iterative refinement: one step leaves the residual at round-off (1.6e-13 against
        # 1.4e-13 with MKL's default two) at half the cost of a solve; two after perturbed pivots.
        self.handle.iparm[7] = 2 if self.perturbed else 1
        # Check the first solve when pivots were perturbed (near singular) or the ordering was reused.
        self.checked = not (self.perturbed or self.reused)
        self._release = weakref.finalize(self, _release, p, self.handle)
        self._release.atexit = False

    def _solve(self, b):
        rhs = np.asfortranarray(b.reshape(self.shape[0], -1))
        x = _call(self.handle, 33, self.shape[0], self.a, self.ia, self.ja, rhs)
        return np.ascontiguousarray(x).reshape(b.shape)

    def solve(self, b):
        b = np.asarray(b, dtype=np.float64)
        x = self._solve(b)
        if not self.checked:
            # Accept only if the solution actually satisfies the system.
            if not self._good(x, b) and self.reused:
                self._factor(reuse=False, general=not self.symmetric)  # a fresh ordering for these values
                x = self._solve(b)
            if not self._good(x, b) and self.symmetric:
                # Symmetric indefinite (a saddle point) with perturbed pivots: the general
                # factorization scales and matches by value, which these systems need.
                self._factor(reuse=False, general=True)
                x = self._solve(b)
            if not self._good(x, b):
                raise RuntimeError("Factor is exactly singular")
            self.checked = True
        return x

    def _good(self, x, b):
        r = self.A @ x - b
        return np.all(np.isfinite(x)) and np.linalg.norm(r) <= 1e-8 * max(np.linalg.norm(b), 1e-300)


def splu(A, permc_spec=None, **kwargs):
    if _lib is not None and A.shape[0] >= MIN_PARDISO and not kwargs:
        return _Pardiso(sparse.csr_matrix(A) if not sparse.issparse(A) else A)
    return _superlu(sparse.csc_matrix(A), **({"permc_spec": permc_spec} if permc_spec else {}), **kwargs)


def backend():
    return "PARDISO" if _lib is not None else "SuperLU"
