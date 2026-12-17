"""The Rust kernels (runtime/lib/native.py) against the numpy code they replace.
Run with runtime/py/bin/python scripts/test_native.py after npm run build:native."""

from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/lib"))
import native
import printing


def numpy_closest_min(points, tris, idx):
    k = idx.shape[1]
    rep = np.repeat(points, k, axis=0)
    return printing._closest(rep, tris[idx.ravel()]).reshape(-1, k).min(axis=1)


@unittest.skipUnless(native.available, "native library not built (npm run build:native)")
class NativeTests(unittest.TestCase):
    def test_closest_min_is_bit_exact(self):
        rng = np.random.default_rng(3)
        for n, m, k in ((5000, 300, 12), (2000, 7, 7), (300, 1, 1)):
            tris = rng.normal(size=(m, 3, 3)) * rng.choice([1e-3, 1, 50], size=(m, 1, 1))
            # Degenerate triangles: a repeated corner, a sliver, a point.
            if m > 3:
                tris[0, 2] = tris[0, 1]
                tris[1, 2] = tris[1, 0] + (tris[1, 1] - tris[1, 0]) * 0.5
                tris[2, :] = tris[2, 0]
            points = rng.normal(size=(n, 3)) * 20
            points[:20] = tris[rng.integers(0, m, 20), rng.integers(0, 3, 20)]  # on vertices
            idx = rng.integers(0, m, size=(n, k))
            want = numpy_closest_min(points, tris, idx)
            got = native.closest_min(points, tris, idx)
            self.assertIsNotNone(got)
            self.assertTrue(np.array_equal(want.view(np.int64), got.view(np.int64)), f"n={n} m={m} k={k}")

    def test_closest_min_nan_and_bad_index(self):
        tris = np.array([[[0, 0, 0], [1, 0, 0], [0, 1, 0]], [[0, 0, np.nan], [1, 0, 0], [0, 1, 0]]], float)
        points = np.array([[0.2, 0.2, 1.0], [2.0, 2.0, 0.0]])
        idx = np.array([[0, 1], [0, 0]])
        want = numpy_closest_min(points, tris, idx)
        got = native.closest_min(points, tris, idx)
        self.assertTrue(np.array_equal(want, got, equal_nan=True))
        self.assertIsNone(native.closest_min(points, tris, np.array([[0, 2], [0, 0]])))

    def test_surface_distance_matches_numpy(self):
        rng = np.random.default_rng(5)
        tris = rng.normal(size=(800, 3, 3)) * 10
        points = rng.normal(size=(4000, 3)) * 12
        fast = printing.surface_distance(points, tris)
        lib, native._lib = native._lib, None
        try:
            slow = printing.surface_distance(points, tris)
        finally:
            native._lib = lib
        self.assertTrue(np.array_equal(fast, slow))

    def numpy_rays(self, origins, dirs, tris):
        lib, native._lib = native._lib, None
        try:
            return printing._rays(origins, dirs, tris)
        finally:
            native._lib = lib

    def test_rays_are_bit_exact(self):
        rng = np.random.default_rng(11)
        # A closed grid surface (shared edges and vertices, exact ties), plus random triangles.
        g = np.stack(np.meshgrid(np.arange(30.0), np.arange(30.0), indexing="ij"), -1)
        quads = np.stack([g[:-1, :-1], g[1:, :-1], g[1:, 1:], g[:-1, 1:]], 2).reshape(-1, 4, 2)
        flat = np.concatenate([quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]])
        floor = np.concatenate([flat, np.zeros((*flat.shape[:2], 1))], -1)
        roof = floor[:, ::-1] + [0, 0, 7.5]
        tris = np.concatenate([floor, roof, rng.normal(size=(400, 3, 3)) * 8 + 15])
        tris[-1] = np.nan
        n = 3000
        origins = rng.uniform(-2, 31, (n, 3)) * [1, 1, 0.3]
        origins[:300, :2] = rng.integers(0, 29, (300, 2))  # through grid vertices and edges
        origins[300:400, 0] = rng.integers(0, 29, 100) + 0.5
        dirs = rng.normal(size=(n, 3))
        dirs[:400] = [0, 0, 1]
        dirs[400:500] = [0, 0, -1]
        dirs[500:600, 2] = 0  # parallel to the floor
        dirs /= np.linalg.norm(dirs, axis=1)[:, None]
        want = self.numpy_rays(origins, dirs, tris)
        got = native.rays_first_hit(origins, dirs, tris)
        self.assertIsNotNone(got)
        self.assertTrue(np.array_equal(want[0], got[0]))
        self.assertTrue(np.array_equal(want[1], got[1]))
        self.assertGreater((got[1] >= 0).sum(), 1000)

    def test_rays_empty(self):
        got = native.rays_first_hit(np.zeros((3, 3)), np.ones((3, 3)), np.zeros((0, 3, 3)))
        self.assertTrue(np.array_equal(got[1], [-1, -1, -1]) and np.isinf(got[0]).all())

    def test_printed_step_matches_numpy(self):
        rng = np.random.default_rng(7)
        nel, nq, nloc, nodes = 400, 11, 10, 900
        dofs = (3 * rng.integers(0, nodes, size=(nel, nloc))[:, :, None] + np.arange(3)).reshape(nel, -1)
        G = rng.normal(size=(nel, nq, nloc, 3))
        u = rng.normal(size=3 * nodes) * 1e-2
        R = np.linalg.qr(rng.normal(size=(3, 3)))[0]
        S = np.diag(rng.uniform(1e-4, 1e-3, 6))
        C = np.linalg.inv(S + S.T) * 2
        scale = rng.uniform(0.2, 1, (nel, nq))
        phase = rng.random((nel, nq)) > 0.5
        phase_stiff = np.where(phase, 1.0, 0.4)
        strong = np.where(phase, 1.0, 0.6)
        X, Z = 50.0, 20.0

        # The numpy path, as simulation_drop and printing.printed_model compute it.
        ue = u[dofs].reshape(nel, -1, 3)
        H = np.einsum("eai,eqal->eqil", ue, G, optimize=True)
        e = np.moveaxis((H + H.swapaxes(-1, -2)) / 2, (-2, -1), (0, 1))
        el = np.einsum("ai,ab...,bj->ij...", R, e, R)
        strain = np.array([el[0, 0], el[1, 1], el[2, 2], 2 * el[0, 1], 2 * el[1, 2], 2 * el[0, 2]])
        x, y, z, xy, yz, xz = np.einsum("ij,j...->i...", C, strain) * scale
        loc = np.array([[x, xy, xz], [xy, y, yz], [xz, yz, z]])
        ph = np.einsum("ia,ab...,jb->ij...", R, loc / scale * phase_stiff, R)
        sl = np.einsum("ai,ab...,bj->ij...", R, ph, R)
        x, y, z = sl[0, 0], sl[1, 1], sl[2, 2]
        zc = np.minimum(z, 0)
        plane = (x * x + y * y + zc * zc - x * y - y * zc - x * zc + 3 * sl[0, 1] ** 2) / (X * strong) ** 2
        across = (np.maximum(z, 0) ** 2 + sl[1, 2] ** 2 + sl[0, 2] ** 2) / (Z * strong) ** 2
        ratio = 1 / np.sqrt(np.maximum(plane + across, 1e-300))
        sdev = ph - np.eye(3)[:, :, None, None] * np.trace(ph) / 3
        vm = np.sqrt(1.5 * (sdev * sdev).sum(axis=(0, 1)))

        start = rng.uniform(0.5, 3, (nel, nq))
        ratio_min, layered, vm_peak = start.copy(), np.zeros((nel, nq), bool), np.full((nel, nq), 0.5 * vm.mean())
        ok = native.printed_step(u, dofs, G, R, C, scale, phase_stiff, strong, X, Z, ratio_min, layered, vm_peak)
        self.assertTrue(ok)
        worse = ratio < start
        np.testing.assert_allclose(ratio_min, np.where(worse, ratio, start), rtol=1e-12)
        np.testing.assert_allclose(vm_peak, np.maximum(0.5 * vm.mean(), vm), rtol=1e-12)
        self.assertTrue(np.array_equal(layered, worse & (across > plane)))

    def kernel(self):
        import skfem as fe
        import fastasm

        mesh = fe.MeshTet.init_tensor(np.linspace(0, 3, 5), np.linspace(0, 1, 3), np.linspace(0, 2, 4))
        return fastasm.Kernel(fe.Basis(mesh, fe.ElementVector(fe.ElementTetP2())))

    def without_native(self, f, *args):
        lib, native._lib = native._lib, None
        try:
            return f(*args)
        finally:
            native._lib = lib

    def test_csr_pattern_is_exact(self):
        import fastasm

        k = self.kernel()
        rng = np.random.default_rng(5)
        rows, cols = k.rows, k.cols
        cases = [(rows, cols, k.N), (rng.integers(0, 50, 4000), rng.integers(0, 50, 4000), 60),
                 (np.array([3, 3, 3]), np.array([1, 1, 0]), 5)]
        for r, c, n in cases:
            want = self.without_native(fastasm.Kernel._pattern, r, c, n)
            got = native.csr_pattern(r, c, n)
            self.assertIsNotNone(got)
            for w, g in zip(want, got):
                self.assertTrue(np.array_equal(w, g))
        self.assertIsNone(native.csr_pattern(np.array([0, 7]), np.array([0, 1]), 5))  # out of range

    def test_assembly_matches_einsum(self):
        import fastasm

        k = self.kernel()
        rng = np.random.default_rng(6)
        nel, nq = k.G.shape[:2]
        C = rng.normal(size=(nel, nq, 3, 3, 3, 3))
        C = C + C.transpose(0, 1, 4, 5, 2, 3)  # major symmetry, as a real tangent
        weight = rng.uniform(0.1, 2, nel)
        some = np.flatnonzero(rng.random(nel) < 0.4)
        for elements, Cs, w in ((slice(None), C, None), (slice(None), C, weight), (some, C[some], None), (some, C[some], weight[some])):
            want = self.without_native(k.subset, Cs, elements, w)
            got = k.subset(Cs, elements, w)
            want.sum_duplicates(); got.sum_duplicates()
            diff = abs(want - got).max()
            self.assertLessEqual(diff, 1e-13 * abs(want).max())
            # Same stored pattern on the full assembly (explicit zeros included).
            if isinstance(elements, slice):
                self.assertTrue(np.array_equal(want.indptr, got.indptr) and np.array_equal(want.indices, got.indices))
        # Any layout: a C-contiguous G gives the same blocks as G's own (strided) layout.
        k2 = self.kernel()
        k2.G = np.ascontiguousarray(k2.G)
        k2.Gw = np.ascontiguousarray(k2.Gw)
        same = k2.subset(C, slice(None))
        self.assertEqual(abs(same - k.subset(C, slice(None))).max(), 0.0)

    def test_airflow_terms_match_numpy(self):
        import simulation_airflow as sa
        from scipy import sparse

        k = self.kernel()
        rng = np.random.default_rng(8)
        lap = np.einsum("eqal,eqbl,eq->eab", k.G, k.G, k.dx, optimize=True)
        h_el = np.cbrt(6 * np.sqrt(2) * np.abs(k.dx.sum(axis=1)))[:, None] / 2
        u = rng.normal(size=k.N) * 0.3
        u[: k.N // 4] = 0  # still air too (tau = 0 there)
        for nu in (1.0, 1.85e-5):
            L0, f0, J0 = sa._flow_terms_numpy(k, u, nu, 1.184, lap, h_el)
            slot, indices, indptr = k.full_pattern()
            stab, fe_, data = native.airflow_terms(k.G, k.Phi, k.dx, lap, h_el.ravel(), u[k.dofs].reshape(len(k.dofs), -1, 3),
                                                   1.184, nu, slot, len(indices))
            J1 = sparse.csr_matrix((data, indices, indptr), shape=J0.shape)
            L1 = k.scalar_blocks(stab)
            f1 = np.bincount(k.dofs.ravel(), fe_.ravel(), minlength=k.N)
            for want, got in ((J0, J1), (L0, L1)):
                self.assertLessEqual(abs(want - got).max(), 1e-12 * abs(want).max())
            self.assertLessEqual(np.abs(f0 - f1).max(), 1e-12 * np.abs(f0).max())


if __name__ == "__main__":
    unittest.main(verbosity=2)
