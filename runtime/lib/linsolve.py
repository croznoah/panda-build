"""Sparse direct solves: Intel MKL PARDISO when installed (about 10x faster on 3D stiffness
matrices), SuperLU otherwise. splu(A).solve(b) is a drop-in for scipy's, including the
RuntimeError on a singular matrix that the solvers use to detect unrestrained parts."""

import os

os.environ.setdefault("MKL_NUM_THREADS", str(max(1, min(8, (os.cpu_count() or 2) // 2))))
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import splu as _superlu

def _mkl_path():
    """pypardiso searches the whole environment for mkl_rt on every solver it creates. Find it once."""
    import sys
    for folder, pattern in (("lib", "libmkl_rt.so*"), ("lib", "libmkl_rt*.dylib"), ("Library/bin", "mkl_rt*.dll")):
        hits = sorted(Path(sys.prefix, folder).glob(pattern), key=lambda p: len(str(p)))
        if hits:
            return str(hits[0])
    return None


from pathlib import Path

if "PYPARDISO_MKL_RT" not in os.environ and (_found := _mkl_path()):
    os.environ["PYPARDISO_MKL_RT"] = _found
try:
    from pypardiso import PyPardisoSolver
except Exception:  # not installed, or no MKL for this platform (Apple Silicon)
    PyPardisoSolver = None

# Below this size SuperLU's lower overhead wins.
MIN_PARDISO = 3000
# Solve-node limits (nodes, 3 DOF each). PARDISO handles far larger direct solves than SuperLU.
DIRECT_LIMIT = 120000 if PyPardisoSolver is not None else 18000
ITERATIVE_ABOVE = 60000 if PyPardisoSolver is not None else 18000


class _Pardiso:
    def __init__(self, A):
        self.A = A.tocsr()
        self.A.sort_indices()
        if not np.diff(self.A.indptr).all():
            raise RuntimeError("Factor is exactly singular")
        self.s = PyPardisoSolver(mtype=11)
        self.s.set_iparm(12, 0)
        self.s.set_phase(12)
        self.s._call_pardiso(self.A, np.zeros((A.shape[0], 1)))
        self.perturbed = self.s.get_iparm(14) > 0
        self.shape = A.shape
        self.checked = not self.perturbed

    def solve(self, b):
        b = np.asarray(b, dtype=np.float64)
        self.s.set_phase(33)
        x = self.s._call_pardiso(self.A, np.asfortranarray(b))
        if not self.checked:
            # Perturbed pivots: accept only if the solution actually satisfies the system.
            r = self.A @ x - b
            if not np.all(np.isfinite(x)) or np.linalg.norm(r) > 1e-8 * max(np.linalg.norm(b), 1e-300):
                raise RuntimeError("Factor is exactly singular")
            self.checked = True
        return x

    def __del__(self):
        try:
            self.s.free_memory(everything=True)
        except Exception:
            pass


def splu(A, permc_spec=None, **kwargs):
    if PyPardisoSolver is not None and A.shape[0] >= MIN_PARDISO and not kwargs:
        return _Pardiso(sparse.csr_matrix(A) if not sparse.issparse(A) else A)
    return _superlu(sparse.csc_matrix(A), **({"permc_spec": permc_spec} if permc_spec else {}), **kwargs)


def backend():
    return "PARDISO" if PyPardisoSolver is not None else "SuperLU"
