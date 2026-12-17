"""linsolve.splu (direct PARDISO) against dense solves. Run with runtime/py/bin/python scripts/test_linsolve.py."""

from pathlib import Path
import gc
import sys
import unittest

import numpy as np
from scipy import sparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/lib"))
import linsolve


def laplacian_3d(k):
    """SPD stiffness-like matrix of a k^3 grid (7-point stencil) plus a small shift."""
    one = sparse.diags([-1.0, 2.0, -1.0], [-1, 0, 1], shape=(k, k))
    eye = sparse.identity(k)
    A = sparse.kron(sparse.kron(one, eye), eye) + sparse.kron(sparse.kron(eye, one), eye) + sparse.kron(sparse.kron(eye, eye), one)
    return (A + 1e-3 * sparse.identity(k**3)).tocsr()


@unittest.skipUnless(linsolve.backend() == "PARDISO", "MKL PARDISO not available")
class LinsolveTests(unittest.TestCase):
    def check(self, A, b, lu):
        x = lu.solve(b)
        self.assertLess(np.linalg.norm(A @ x - b), 1e-10 * np.linalg.norm(b))
        return x

    def test_symmetric_is_detected_and_solved(self):
        A = laplacian_3d(16)  # 4096 unknowns, above MIN_PARDISO
        b = np.random.default_rng(0).normal(size=A.shape[0])
        lu = linsolve.splu(A)
        self.assertTrue(lu.symmetric)
        self.check(A, b, lu)
        # Round-off asymmetry and an entry whose mirror is not stored still count as symmetric.
        B = A.tolil()
        B[0, 5] = 1e-17
        B = B.tocsr()
        B.data[3] *= 1 + 1e-16
        self.assertTrue(linsolve.splu(B).symmetric)
        # Several right-hand sides at once.
        X = lu.solve(np.stack([b, 2 * b], 1))
        self.assertEqual(X.shape, (A.shape[0], 2))
        self.assertLess(np.abs(X[:, 1] - 2 * X[:, 0]).max(), 1e-12 * np.abs(X).max())

    def test_unsymmetric_uses_general_factor(self):
        A = laplacian_3d(16).tolil()
        A[0, 1] = -0.5  # real asymmetry
        A = A.tocsr()
        lu = linsolve.splu(A)
        self.assertFalse(lu.symmetric)
        self.check(A, np.ones(A.shape[0]), lu)

    def test_saddle_point_falls_back(self):
        # Symmetric indefinite [[K, B^T], [B, 0]] (a flow or constraint system).
        K = laplacian_3d(15)
        B = sparse.random(300, K.shape[0], density=0.01, random_state=4, format="csr") + sparse.eye(300, K.shape[0])
        A = sparse.bmat([[K, B.T], [B, None]], format="csr")
        b = np.random.default_rng(1).normal(size=A.shape[0])
        self.check(A, b, linsolve.splu(A))

    def test_reused_ordering_gives_right_answers(self):
        A = laplacian_3d(16)
        rng = np.random.default_rng(2)
        for step in range(4):
            M = A.copy()
            M.data = M.data * (1 + 0.3 * rng.random(M.nnz))  # new values, same pattern
            M = ((M + M.T) * 0.5).tocsr()
            lu = linsolve.splu(M)
            if step >= 1:
                self.assertTrue(lu.reused)
            self.check(M, rng.normal(size=M.shape[0]), lu)
            del lu
            gc.collect()

    def test_singular_raises(self):
        # A pure Neumann Laplacian (no shift): constants are in its null space.
        A = (laplacian_3d(16) - 1e-3 * sparse.identity(16**3)).tolil()
        n = A.shape[0]
        A.setdiag(np.asarray(-(A.sum(axis=1) - A.diagonal()[:, None])).ravel())
        A = A.tocsr()
        b = np.random.default_rng(3).normal(size=n)  # not orthogonal to the null space
        with self.assertRaises(RuntimeError):
            linsolve.splu(A).solve(b)


if __name__ == "__main__":
    unittest.main(verbosity=2)
