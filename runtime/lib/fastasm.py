"""Vectorized assembly for vector-valued (3 DOF per node) finite elements.

scikit-fem evaluates a form once per pair of local shape functions (900 Python calls for a
quadratic tetrahedron). Here every element matrix comes from one einsum over a material tangent
tensor at the quadrature points, then one sparse COO build. Same numbers, far less overhead.
Global DOF numbering matches skfem's ElementVector: 3 * scalar_dof + component.
"""

import numpy as np
from scipy import sparse
import skfem as fe


class Kernel:
    def __init__(self, basis):
        """basis: an skfem vector Basis (ElementVector of a scalar Lagrange element)."""
        scalar = fe.Basis(basis.mesh, basis.elem.elem, quadrature=basis.quadrature)
        # G[e, q, a, l]: gradient of scalar shape a along l.
        # (Its memory keeps the component axis l outermost: numpy's einsums run several times
        # faster on that layout than on a C-contiguous copy. The Rust kernels take strides.)
        self.G = np.stack([np.moveaxis(phi[0].grad, 0, -1) for phi in scalar.basis], axis=2)
        self.dx = scalar.dx
        nodes = scalar.element_dofs.T  # (nel, nloc)
        self.dofs = (3 * nodes[:, :, None] + np.arange(3)).reshape(len(nodes), -1)
        self.N = basis.N
        n = self.dofs.shape[1]
        self.rows = np.repeat(self.dofs, n, axis=1).ravel()
        self.cols = np.tile(self.dofs, (1, n)).ravel()
        self.Gw = self.G * self.dx[:, :, None, None]
        # Phi[e, q, a]: scalar shape values.
        self.Phi = np.stack([phi[0].value for phi in scalar.basis], axis=2)

    def values(self, u):
        """Vector field values at quadrature points, W[e, q, i]."""
        ue = u[self.dofs].reshape(len(self.dofs), -1, 3)
        return np.einsum("eai,eqa->eqi", ue, self.Phi, optimize=True)

    @staticmethod
    def _pattern(rows, cols, size):
        """CSR pattern and the CSR slot of every element entry, so assembly is one bincount."""
        import native

        fast = native.csr_pattern(rows, cols, size)  # the same arrays, without sorting all the keys
        if fast is not None:
            return fast
        key = rows.astype(np.int64) * size + cols
        unique, slot = np.unique(key, return_inverse=True)
        indptr = np.searchsorted(unique // size, np.arange(size + 1))
        return slot, (unique % size).astype(np.int32), indptr.astype(np.int64)

    def full_pattern(self):
        """(slot, indices, indptr): the CSR pattern of all element blocks, made once."""
        if not hasattr(self, "_full"):
            self._full = self._pattern(self.rows, self.cols, self.N)
        return self._full

    def blocks(self, Ke):
        """Assemble element blocks Ke[e, a, i, b, j] (cached sparsity pattern)."""
        slot, indices, indptr = self.full_pattern()
        data = np.bincount(slot, Ke.ravel(), minlength=len(indices))
        return sparse.csr_matrix((data, indices, indptr), shape=(self.N, self.N))

    def scalar_blocks(self, Ks):
        """Assemble Ks[e, a, b] times the 3x3 identity (component-wise operators)."""
        if not hasattr(self, "_scalar"):
            nodes = self.dofs[:, ::3] // 3
            nl = nodes.shape[1]
            self._scalar = self._pattern(np.repeat(nodes, nl, axis=1).ravel(), np.tile(nodes, (1, nl)).ravel(), self.N // 3)
        slot, indices, indptr = self._scalar
        data = np.bincount(slot, Ks.ravel(), minlength=len(indices))
        S = sparse.csr_matrix((data, indices, indptr), shape=(self.N // 3, self.N // 3))
        return sparse.kron(S, sparse.identity(3), format="csr")

    def load(self, f):
        """Assemble the vector integral of f[e, q, i] times the shape functions."""
        fe_ = np.einsum("eqa,eqi,eq->eai", self.Phi, f, self.dx, optimize=True)
        return np.bincount(self.dofs.ravel(), fe_.ravel(), minlength=self.N)

    def matrix(self, C, weight=None):
        """Assemble K from the tangent C[e, q, i, l, j, k] = d(stress_il)/d(grad u_jk).

        weight (nel,) optionally scales each element (element activation, SIMP density)."""
        return self.subset(C, slice(None), weight)

    def subset(self, C, elements, weight=None):
        """Assemble only the given elements (index array or slice); C covers just those elements."""
        import native

        n = self.dofs.shape[1]
        if isinstance(elements, slice) and elements == slice(None):
            # All elements: Rust sums the blocks straight into the cached CSR pattern.
            slot, indices, indptr = self.full_pattern()
            data = native.assemble_blocks(self.Gw, self.G, C, None, weight, slot, len(indices))
            if data is not None:
                return sparse.csr_matrix((data, indices, indptr), shape=(self.N, self.N))
        else:
            listed = np.arange(len(self.G))[elements]
            Ke = native.assemble_blocks(self.Gw, self.G, C, listed, weight)
            if Ke is not None:
                rows = self.rows.reshape(-1, n * n)[elements].ravel()
                cols = self.cols.reshape(-1, n * n)[elements].ravel()
                return sparse.coo_matrix((Ke.reshape(-1), (rows, cols)), shape=(self.N, self.N)).tocsr()
        G = self.G[elements]
        Gw = self.Gw[elements] if weight is None else self.Gw[elements] * weight[:, None, None, None]
        Ke = np.einsum("eqal,eqiljk,eqbk->eaibj", Gw, C, G, optimize=True)
        n = self.dofs.shape[1]
        rows = self.rows.reshape(-1, n * n)[elements].ravel()
        cols = self.cols.reshape(-1, n * n)[elements].ravel()
        return sparse.coo_matrix((Ke.reshape(len(Ke), n * n).ravel(), (rows, cols)), shape=(self.N, self.N)).tocsr()

    def vector(self, P, weight=None):
        """Assemble f_a,i = integral of P[i, l] dN_a/dx_l from P[e, q, i, l]."""
        Gw = self.Gw if weight is None else self.Gw * weight[:, None, None, None]
        fe_ = np.einsum("eqal,eqil->eai", Gw, P, optimize=True)
        return np.bincount(self.dofs.ravel(), fe_.ravel(), minlength=self.N)

    def grad(self, u):
        """Displacement gradient H[e, q, i, l] = du_i/dx_l."""
        ue = u[self.dofs].reshape(len(self.dofs), -1, 3)  # (e, a, i)
        return np.einsum("eai,eqal->eqil", ue, self.G, optimize=True)


def isotropic(lam, mu, shape):
    """Linear elastic tangent broadcast to (nel, nqp). lam, mu: scalars or arrays broadcastable to shape."""
    I = np.eye(3)
    vol = np.einsum("il,jk->iljk", I, I)
    dev = np.einsum("ij,lk->iljk", I, I) + np.einsum("ik,lj->iljk", I, I)
    lam = np.broadcast_to(np.asarray(lam, float), shape)[..., None, None, None, None]
    mu = np.broadcast_to(np.asarray(mu, float), shape)[..., None, None, None, None]
    return lam * vol + mu * dev


def tangent(stress, shape):
    """Tangent of a stress law that is linear in small strain: stress(e) with e[i, j, nel, nqp]."""
    C = np.zeros((*shape, 3, 3, 3, 3))
    for j in range(3):
        for k in range(j, 3):
            e = np.zeros((3, 3, *shape))
            e[j, k] = e[k, j] = 0.5 if j != k else 1.0
            sig = np.moveaxis(np.asarray(stress(e)), (0, 1), (-2, -1))  # (nel, nqp, i, l)
            C[..., j, k] = sig
            C[..., k, j] = sig
    return C
