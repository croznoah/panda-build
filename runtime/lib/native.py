"""Rust kernels (native/simkern) for hot numpy paths, loaded with ctypes.

The library sits in runtime/lib/native/ (npm run build:native, or the installer build).
Every function here returns None when the library is missing or refuses the input,
and the caller then runs its numpy code, so results never depend on having it.
PANDA_NATIVE=0 turns it off (for comparisons).
"""

import ctypes
import os
import sys
from pathlib import Path

import numpy as np

_NAMES = {"linux": "libpanda_simkern.so", "darwin": "libpanda_simkern.dylib", "win32": "panda_simkern.dll"}
# Same thread count MKL gets in linsolve: half the cores, at most 8.
THREADS = max(1, min(8, (os.cpu_count() or 2) // 2))


def _load():
    if os.environ.get("PANDA_NATIVE", "1") == "0":
        return None
    name = _NAMES.get(sys.platform)
    path = Path(__file__).resolve().parent / "native" / name if name else None
    if not path or not path.exists():
        return None
    try:
        lib = ctypes.CDLL(str(path))
    except OSError:
        return None
    f64p, i64p, u8p, size = (ctypes.POINTER(ctypes.c_double), ctypes.POINTER(ctypes.c_int64),
                             ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t)
    lib.closest_min.argtypes = [f64p, size, f64p, size, i64p, size, f64p, size]
    lib.closest_min.restype = ctypes.c_int
    lib.printed_step.argtypes = [f64p, size, i64p, size, size, f64p, size, f64p, f64p, f64p, f64p, f64p,
                                 ctypes.c_double, ctypes.c_double, f64p, u8p, f64p, size]
    lib.printed_step.restype = ctypes.c_int
    lib.rays_first_hit.argtypes = [f64p, f64p, size, f64p, size, f64p, i64p, size]
    lib.rays_first_hit.restype = ctypes.c_int
    lib.assemble_blocks.argtypes = [f64p, i64p, f64p, i64p, size, size, size, i64p, size, f64p, f64p, f64p, ctypes.POINTER(ctypes.c_int32), f64p, size, size]
    lib.assemble_blocks.restype = ctypes.c_int
    lib.csr_pattern.argtypes = [i64p, i64p, size, size, i64p, ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(ctypes.c_int32), ctypes.POINTER(size), size]
    lib.csr_pattern.restype = ctypes.c_int
    lib.airflow_terms.argtypes = [f64p, i64p, f64p, f64p, f64p, f64p, f64p, size, size, size, ctypes.c_double, ctypes.c_double,
                                  ctypes.POINTER(ctypes.c_int32), f64p, size, f64p, f64p, size]
    lib.airflow_terms.restype = ctypes.c_int
    return lib


_lib = _load()
available = _lib is not None


def _f64(a):
    return np.ascontiguousarray(a, dtype=np.float64)


def _strided(a):
    """a as float64 without copying when its strides allow it, and its strides in elements."""
    a = np.asarray(a)
    if a.dtype != np.float64 or any(st < 0 or st % 8 for st in a.strides):
        a = np.ascontiguousarray(a, dtype=np.float64)
    return a, np.array([st // 8 for st in a.strides], dtype=np.int64)


def _ptr(a, kind):
    return a.ctypes.data_as(ctypes.POINTER(kind))


def closest_min(points, tris, idx):
    """min over j of printing._closest(points[i], tris[idx[i, j]]), bit for bit; None to fall back."""
    if _lib is None:
        return None
    points, tris = _f64(points), _f64(tris)
    idx = np.ascontiguousarray(idx, dtype=np.int64)
    n = len(points)
    k = idx.size // max(n, 1)
    if points.shape != (n, 3) or tris.ndim != 3 or tris.shape[1:] != (3, 3) or idx.size != n * k or k == 0:
        return None
    out = np.empty(n)
    code = _lib.closest_min(_ptr(points, ctypes.c_double), n, _ptr(tris, ctypes.c_double), len(tris),
                            _ptr(idx, ctypes.c_int64), k, _ptr(out, ctypes.c_double), THREADS)
    return out if code == 0 else None


def rays_first_hit(origins, dirs, tris):
    """printing._rays: (distance, triangle) of each ray's first hit, bit for bit; None to fall back."""
    if _lib is None:
        return None
    origins, dirs, tris = _f64(origins), _f64(dirs), _f64(tris)
    n = len(origins)
    if origins.shape != (n, 3) or dirs.shape != (n, 3) or tris.ndim != 3 or tris.shape[1:] != (3, 3):
        return None
    best, which = np.empty(n), np.empty(n, dtype=np.int64)
    code = _lib.rays_first_hit(_ptr(origins, ctypes.c_double), _ptr(dirs, ctypes.c_double), n, _ptr(tris, ctypes.c_double),
                               len(tris), _ptr(best, ctypes.c_double), _ptr(which, ctypes.c_int64), THREADS)
    return (best, which) if code == 0 else None


def assemble_blocks(Gw, G, C, elements=None, weight=None, slot=None, ndata=0):
    """fastasm.Kernel.subset's einsum "eqal,eqiljk,eqbk->eaibj" over the listed elements
    (None: all), Gw scaled by weight per listed element. Returns the blocks
    Ke (ne, na, 3, na, 3), or with slot (an int32 CSR position per Ke entry) the summed CSR
    values (ndata,). None to fall back to numpy."""
    if _lib is None:
        return None
    (Gw, gws), (G, gs), C = _strided(Gw), _strided(G), _f64(C)
    if Gw.ndim != 4 or Gw.shape[3] != 3 or G.shape != Gw.shape:
        return None
    total, nq, na = Gw.shape[:3]
    elems = None if elements is None else np.ascontiguousarray(elements, dtype=np.int64)
    ne = total if elems is None else len(elems)
    if C.shape != (ne, nq, 3, 3, 3, 3):
        return None
    if weight is not None:
        weight = _f64(np.broadcast_to(weight, (ne,)))
    data = None
    if slot is not None:
        slot = np.ascontiguousarray(slot, dtype=np.int32)
        if slot.size != ne * 9 * na * na:
            return None
        data = np.zeros(ndata)
    ke = np.empty((ne if slot is None else min(ne, 2048), na, 3, na, 3))  # with slot: one batch (BATCH in assemble_blocks)
    null = ctypes.POINTER(ctypes.c_double)()
    code = _lib.assemble_blocks(
        _ptr(Gw, ctypes.c_double), _ptr(gws, ctypes.c_int64), _ptr(G, ctypes.c_double), _ptr(gs, ctypes.c_int64), total, nq, na,
        _ptr(elems, ctypes.c_int64) if elems is not None else ctypes.POINTER(ctypes.c_int64)(), ne,
        _ptr(weight, ctypes.c_double) if weight is not None else null, _ptr(C, ctypes.c_double), _ptr(ke, ctypes.c_double),
        _ptr(slot, ctypes.c_int32) if slot is not None else ctypes.POINTER(ctypes.c_int32)(),
        _ptr(data, ctypes.c_double) if data is not None else null, ndata, THREADS)
    if code != 0:
        return None
    return data if slot is not None else ke


def csr_pattern(rows, cols, size):
    """fastasm.Kernel._pattern: (slot, indices, indptr) of COO entries in a size x size
    matrix, the same numbers numpy builds (slot as int32, half the memory). None to fall back."""
    if _lib is None:
        return None
    rows = np.ascontiguousarray(rows, dtype=np.int64).ravel()
    cols = np.ascontiguousarray(cols, dtype=np.int64).ravel()
    if rows.shape != cols.shape or len(rows) >= 2**31 - 1:
        return None
    m = len(rows)
    indptr, indices, slot = np.empty(size + 1, dtype=np.int64), np.empty(m, dtype=np.int32), np.empty(m, dtype=np.int32)
    nnz = ctypes.c_size_t(0)
    code = _lib.csr_pattern(_ptr(rows, ctypes.c_int64), _ptr(cols, ctypes.c_int64), m, size, _ptr(indptr, ctypes.c_int64),
                            _ptr(indices, ctypes.c_int32), _ptr(slot, ctypes.c_int32), ctypes.byref(nnz), THREADS)
    if code != 0:
        return None
    return slot, indices[: nnz.value].copy(), indptr


def airflow_terms(G, Phi, dx, lap, h, ue, rho, nu, slot, ndata):
    """simulation_airflow flow_terms per element: (stab (ne, na, na), fe (ne, na, 3), J values
    summed into a CSR pattern through slot), or None to fall back. Arrays as there, contiguous."""
    if _lib is None:
        return None
    (G, gs), (Phi, dx, lap, h, ue) = _strided(G), (_f64(a) for a in (Phi, dx, lap, h, ue))
    if G.ndim != 4:
        return None
    ne, nq, na = G.shape[:3]
    slot = np.ascontiguousarray(slot, dtype=np.int32)
    if (G.shape[3] != 3 or Phi.shape != (ne, nq, na) or dx.shape != (ne, nq) or lap.shape != (ne, na, na)
            or h.size != ne or ue.shape != (ne, na, 3) or slot.size != ne * 9 * na * na):
        return None
    stab, fe, data = np.empty((ne, na, na)), np.empty((ne, na, 3)), np.zeros(ndata)
    p = lambda a: _ptr(a, ctypes.c_double)
    code = _lib.airflow_terms(p(G), _ptr(gs, ctypes.c_int64), p(Phi), p(dx), p(lap), p(h), p(ue), ne, nq, na, float(rho), float(nu),
                              _ptr(slot, ctypes.c_int32), p(data), ndata, p(stab), p(fe), THREADS)
    return (stab, fe, data) if code == 0 else None


def printed_step(u, dofs, G, R, C, scale, phase_stiff, strong, X, Z, ratio_min, layered_at, vm_peak):
    """One drop-test step's stress pass for a printed part; updates ratio_min, layered_at and
    vm_peak in place. False when the caller should use numpy instead."""
    if _lib is None:
        return False
    nel, nq = ratio_min.shape
    outs = (ratio_min, vm_peak)
    if (any(a.dtype != np.float64 or not a.flags.c_contiguous for a in outs) or layered_at.dtype != np.bool_
            or not layered_at.flags.c_contiguous or layered_at.shape != (nel, nq) or vm_peak.shape != (nel, nq)):
        return False
    u, G, R, C = _f64(u), _f64(G), _f64(R), _f64(C)
    scale, phase_stiff, strong = (_f64(np.broadcast_to(a, (nel, nq))) for a in (scale, phase_stiff, strong))
    dofs = np.ascontiguousarray(dofs, dtype=np.int64)
    if dofs.shape[0] != nel or G.shape[:2] != (nel, nq) or G.shape[2] * 3 != dofs.shape[1] or R.shape != (3, 3) or C.shape != (6, 6):
        return False
    code = _lib.printed_step(_ptr(u, ctypes.c_double), len(u), _ptr(dofs, ctypes.c_int64), nel, dofs.shape[1],
                             _ptr(G, ctypes.c_double), nq, _ptr(R, ctypes.c_double), _ptr(C, ctypes.c_double),
                             _ptr(scale, ctypes.c_double), _ptr(phase_stiff, ctypes.c_double), _ptr(strong, ctypes.c_double),
                             float(X), float(Z), _ptr(ratio_min, ctypes.c_double),
                             layered_at.view(np.uint8).ctypes.data_as(ctypes.POINTER(ctypes.c_uint8)),
                             _ptr(vm_peak, ctypes.c_double), THREADS)
    return code == 0
