"""General surface-to-surface contact: curved faces, several pairs, sliding, friction,
interference (press fits) and displacement-driven insertion (snap fits).

Each pair has source faces (integration points: edge midpoints for quadratic elements)
and target faces (triangles). Loads or the enforced displacement are applied in steps.
At the start of every step each source point is projected onto the deformed target
surface, so parts can slide across faces between steps. Within a step the projection
is fixed and Newton iterations resolve penalty normal contact and Coulomb friction.
"""
import numpy as np
from scipy import sparse
from linsolve import splu
from scipy.spatial import cKDTree

from simulation import number, scalar_field



def _faces(m, ids):
    ids = ids if isinstance(ids, (list, tuple)) else [ids]
    for i in ids:
        if i not in m.tri:
            raise ValueError(f"Face {i} is missing. Pick it again.")
    return np.vstack([m.tri[i] for i in ids])


def _outward(m, tri):
    """+1/-1 so that cross(b-a, c-a) points out of the solid, from the tetrahedron behind each triangle."""
    n = len(m.p) + 1
    t = m.t
    combos = [(0, 1, 2, 3), (0, 1, 3, 2), (0, 2, 3, 1), (1, 2, 3, 0)]
    keys, opposite = [], []
    for a, b, c, d in combos:
        f = np.sort(t[:, [a, b, c]], axis=1)
        keys.append((f[:, 0] * n + f[:, 1]) * n + f[:, 2])
        opposite.append(t[:, d])
    keys, opposite = np.concatenate(keys), np.concatenate(opposite)
    order = np.argsort(keys)
    keys, opposite = keys[order], opposite[order]
    s = np.sort(tri, axis=1)
    k = (s[:, 0] * n + s[:, 1]) * n + s[:, 2]
    at = np.clip(np.searchsorted(keys, k), 0, len(keys) - 1)
    if not (keys[at] == k).all():
        raise ValueError("Contact faces must be on the solid boundary.")
    p = m.p[tri]
    normal = np.cross(p[:, 1] - p[:, 0], p[:, 2] - p[:, 0])
    inward = m.p[opposite[at]] - p.mean(axis=1)
    return np.where((normal * inward).sum(1) > 0, -1.0, 1.0)


def _closest(points, tri):
    """Closest point on paired triangles and its barycentric coordinates."""
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    e1, e2 = b - a, c - a
    # Unconstrained projection, then clamp to the triangle by checking edges.
    G = np.stack([np.stack([(e1 * e1).sum(1), (e1 * e2).sum(1)], 1), np.stack([(e1 * e2).sum(1), (e2 * e2).sum(1)], 1)], 1)
    r = np.stack([((points - a) * e1).sum(1), ((points - a) * e2).sum(1)], 1)
    vw = np.linalg.solve(G + 1e-30 * np.eye(2), r[..., None])[..., 0]
    L = np.column_stack([1 - vw.sum(1), vw])
    inside = (L >= 0).all(1)
    best = np.where(inside[:, None], L, 0)
    dist = np.where(inside, np.linalg.norm(points - (L[:, :, None] * tri).sum(1), axis=1), np.inf)
    for i, j in ((0, 1), (1, 2), (2, 0)):
        d = tri[:, j] - tri[:, i]
        s = np.clip(((points - tri[:, i]) * d).sum(1) / np.maximum((d * d).sum(1), 1e-30), 0, 1)
        q = tri[:, i] + d * s[:, None]
        dd = np.linalg.norm(points - q, axis=1)
        better = dd < dist
        Le = np.zeros_like(L)
        Le[:, i], Le[:, j] = 1 - s, s
        best = np.where(better[:, None], Le, best)
        dist = np.where(better, dd, dist)
    return best


def cad_gaps(parts, source_ids, target_ids, points, sign):
    """Signed gap between the true CAD surfaces at each source point (mm), positive when open.
    Faceted triangles misplace curved surfaces by their chord sag, which can exceed a press-fit interference."""
    import gmsh
    from simulation import part_file
    gmsh.initialize([], readConfigFiles=False, run=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        for name in parts:
            gmsh.model.occ.importShapes(str(part_file(name)))
        gmsh.model.occ.synchronize()
        flat = points.ravel().tolist()

        def nearest(ids):
            best = np.full(len(points), np.inf)
            where = np.zeros_like(points)
            normal = np.zeros_like(points)
            for tag in ids:
                xyz, uv = gmsh.model.getClosestPoint(2, tag, flat)
                xyz = np.reshape(xyz, (-1, 3))
                d = np.linalg.norm(xyz - points, axis=1)
                n = np.reshape(gmsh.model.getNormal(tag, uv), (-1, 3))
                better = d < best
                best, where[better], normal[better] = np.where(better, d, best), xyz[better], n[better]
            return where, normal

        on_source, _ = nearest(source_ids)
        on_target, n = nearest(target_ids)
    finally:
        gmsh.finalize()
    # Orient CAD normals like the outward facet normals of the target.
    n *= np.where((n * sign).sum(1) < 0, -1.0, 1.0)[:, None]
    return ((on_source - on_target) * n).sum(1)


class Pair:
    def __init__(self, m, spec, edges, E):
        self.source_tri = _faces(m, spec["face"])
        self.target_tri = _faces(m, spec["other"])
        self.sign = _outward(m, self.target_tri)
        a, b, c = m.p[self.source_tri].transpose(1, 0, 2)
        area = np.linalg.norm(np.cross(b - a, c - a), axis=1) / 2
        if edges:
            src = np.array([[edges[tuple(sorted((i, j)))] for i, j in zip(t, np.roll(t, -1))] for t in self.source_tri])
            self.target_mid = np.array([[edges[tuple(sorted((i, j)))] for i, j in zip(t, np.roll(t, -1))] for t in self.target_tri])
        else:
            src, self.target_mid = self.source_tri, None
        self.points, inv = np.unique(src, return_inverse=True)
        self.inverse = inv.reshape(src.shape)
        self.weights = np.bincount(inv.ravel(), np.repeat(area / 3, 3))
        h = np.sqrt(np.mean(area) * 2)
        self.k = number(spec.get("penalty", 10 * E / max(h, 1e-6)), "contact penalty N/mm³", 1e-10)
        self.mu = number(spec.get("friction", 0), "friction", 0, 2)
        # Softer regularized stick keeps Newton stable through stick/slip changes.
        self.kt = 0.1 * self.k
        self.offset = 0.0
        self.ids = (spec["face"] if isinstance(spec["face"], (list, tuple)) else [spec["face"]],
                    spec["other"] if isinstance(spec["other"], (list, tuple)) else [spec["other"]])
        self.slip = np.zeros(len(self.points))

    def linearize(self, x, n_dofs):
        """Project source points onto the deformed target. x: current node positions."""
        corners = x[self.target_tri]
        normal = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]) * self.sign[:, None]
        normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-30)[:, None]
        p = x[self.points]
        k = min(8, len(corners))
        _, near = cKDTree(corners.mean(1)).query(p, k=k)
        near = near.reshape(len(p), k)
        rep = np.repeat(p, k, axis=0)
        L = _closest(rep, corners[near.ravel()])
        q = (L[:, :, None] * corners[near.ravel()]).sum(1)
        d = np.linalg.norm(rep - q, axis=1).reshape(-1, k)
        pick = d.argmin(1)
        j = near[np.arange(len(p)), pick]
        L = L.reshape(len(p), k, 3)[np.arange(len(p)), pick]
        n = normal[j]
        self.hit, self.bary = j, L
        delta = p - (L[:, :, None] * corners[j]).sum(1)
        gap = (delta * n).sum(1)
        dist = np.linalg.norm(delta, axis=1)
        # Beside an edge or corner, the face normal is not the contact direction: treat as open
        # unless the point is clearly behind the face.
        edge = (L.min(1) < 1e-9) & (gap < 0) & (-gap < 0.7 * dist)
        gap = np.where(edge, dist, gap)
        self.gap0 = gap + self.offset
        self.normal = n
        rows, cols, vals = [], [], []
        for i, (tj, l) in enumerate(zip(j, L)):
            idx = self.target_tri[tj]
            shape = l
            if self.target_mid is not None:
                idx = np.r_[idx, self.target_mid[tj]]
                shape = np.r_[l * (2 * l - 1), 4 * l * np.roll(l, -1)]
            rows.extend([i] * (len(idx) + 1))
            cols.extend([self.points[i], *idx])
            vals.extend([1.0, *(-shape)])
        D = sparse.csr_matrix((vals, (rows, cols)), shape=(len(p), n_dofs // 3))
        self.B = sparse.kron(D, sparse.eye(3), format="csr")

    def forces(self, du):
        """Contact force vector (on all DOFs) and tangent blocks for an increment du."""
        rel = (self.B @ du).reshape(-1, 3)
        n = self.normal
        gap = self.gap0 + (rel * n).sum(1)
        pen = np.maximum(-gap, 0)
        slip = rel - (rel * n).sum(1)[:, None] * n
        length = np.maximum(np.linalg.norm(slip, axis=1), 1e-18)
        direction = slip / length[:, None]
        w, k, kt = self.weights, self.k, self.kt
        limit = self.mu * pen * k / kt  # slip length at which stick force reaches mu * p
        shear = np.minimum(length, limit)
        f = w[:, None] * (k * pen[:, None] * n - kt * shear[:, None] * direction)
        blocks = np.zeros((len(pen), 3, 3))
        nn = n[:, :, None] * n[:, None, :]
        active = gap <= 0
        P = np.eye(3) - nn
        stick = (length <= limit) | (length < 1e-12)
        dd = direction[:, :, None] * direction[:, None, :]
        tangent = k * nn
        if self.mu:
            tangent = tangent + np.where(stick[:, None, None], kt * P, -self.mu * k * direction[:, :, None] * n[:, None, :]
                                         + (kt * limit / length)[:, None, None] * (P - dd))
        blocks = np.where(active[:, None, None], w[:, None, None] * tangent, 0)
        self.state = dict(pressure=k * pen, slip=length, stick=stick & active, active=active)
        return self.B.T @ f.ravel(), blocks



def linear_solve(J, b, modes):
    """Direct LU for small systems, AMG-preconditioned GMRES above that (SuperLU fill grows fast in 3D)."""
    from linsolve import PyPardisoSolver

    if J.shape[0] < 6000 or modes is None or (PyPardisoSolver is not None and J.shape[0] < 400000):
        return splu(J.tocsc()).solve(b)
    from pyamg import smoothed_aggregation_solver
    from scipy.sparse.linalg import gmres
    J = J.tocsr()
    ml = smoothed_aggregation_solver(J, B=modes, symmetry="nonsymmetric")
    x, info = gmres(J, b, M=ml.aspreconditioner(), rtol=1e-10, restart=60, maxiter=40)
    if info:
        x = splu(J.tocsc()).solve(b)
    return x


def solve(m, study, T, K, F, lifted, xyz, edges, E, enforced_faces, corner_strain, modes=None, body=None):
    """Step the load or enforced displacement. Returns the governing state and curves."""
    pairs = [Pair(m, spec, edges, E) for spec in study["contacts"]]
    from simulation import study_parts
    parts = study_parts(study)
    parts = parts if isinstance(parts, list) else [parts]
    for p in pairs:
        # Replace faceted reference gaps with exact CAD gaps (curved press fits, ring snaps).
        p.linearize(xyz, K.shape[0])
        if study.get("exactGaps", study["type"] != "Insertion"):
            p.offset = cad_gaps(parts, *p.ids, xyz[p.points], p.normal) - p.gap0
    steps = int(number(study.get("steps", 12 if study["type"] == "Insertion" else 4), "steps", 1, 200))
    u = np.zeros(K.shape[0])
    A = (T.T @ K @ T).tocsc()
    # Factor the stiffness once; contact enters each Newton step as a small low-rank update.
    lu = None
    from linsolve import PyPardisoSolver

    # With PARDISO a full refactor of the contact Jacobian is cheaper than many-RHS low-rank updates.
    if body is None and PyPardisoSolver is None and A.shape[0] <= 300000 and not study.get("refactor"):
        try:
            lu = splu(A)
            # A body held only by contact makes A singular: the factor-once path is then unusable.
            probe = np.random.default_rng(0).standard_normal(A.shape[0])
            x = lu.solve(probe)
            if not np.all(np.isfinite(x)) or np.linalg.norm(A @ x - probe) > 1e-6 * np.linalg.norm(probe):
                lu = None
        except RuntimeError:
            lu = None
    band = 0.3 * np.sqrt(2 * np.mean(np.concatenate([p.weights for p in pairs])) * 3)
    history, states = [], []
    # Adaptive stepping: a step that fails (snap release, onset of yield) is halved and retried.
    pending, done, s, cuts = list(np.arange(1, steps + 1) / steps), 0.0, 0, 0
    while pending:
        scale = pending[0]
        lift = lifted * scale
        rhs = T.T @ (F.ravel() * scale - K @ lift)
        for p in pairs:
            p.linearize(xyz + u.reshape(-1, 3), K.shape[0])
        q = T.T @ (u - lift)  # free DOFs are identity columns of T
        travel = np.abs((lifted * (scale - done)).reshape(-1, 3)).max() if lifted.any() else 0

        def residual(q):
            du = T @ q + lift - u
            total, blocks = np.zeros(K.shape[0]), []
            for p in pairs:
                f, b = p.forces(du)
                total += f
                blocks.append(b)
            if body is not None:
                return T.T @ (body.evaluate(T @ q + lift) - F.ravel() * scale - total), total, blocks
            return A @ q - rhs - T.T @ total, total, blocks

        for attempt in range(3):
            # Candidate points: close enough to touch during this step.
            pick = [np.flatnonzero(p.gap0 < band + 2 * travel * (attempt + 1)) for p in pairs]
            V = sparse.vstack([p.B[(3 * i[:, None] + np.arange(3)).ravel()] @ T for p, i in zip(pairs, pick)]).tocsr() if any(len(i) for i in pick) else None
            if lu is not None and V is not None:
                W = lu.solve(V.T.toarray())
                S = V @ W
            converged = False
            for _ in range(60):
                r, fc, blocks = residual(q)
                if np.linalg.norm(r) <= 1e-8 * max(np.linalg.norm(rhs), np.linalg.norm(T.T @ fc), 1e-12):
                    converged = True
                    break
                try:
                    if lu is not None:
                        y = lu.solve(-r)
                        if V is not None:
                            from scipy.linalg import block_diag
                            D = block_diag(*[blk for b, i in zip(blocks, pick) for blk in b[i]])
                            dq = y - W @ np.linalg.solve(np.eye(len(D)) + D @ S, D @ (V @ y))
                        else:
                            dq = y
                    else:
                        J = A.copy() if body is None else (T.T @ body.matrix() @ T).tocsc()
                        for p, b in zip(pairs, blocks):
                            n = len(b)
                            Bt = p.B @ T
                            J = J + Bt.T @ sparse.bsr_matrix((b, np.arange(n), np.arange(n + 1)), shape=(3 * n, 3 * n)).tocsr() @ Bt
                        dq = linear_solve(J, -r, modes)
                except (RuntimeError, np.linalg.LinAlgError):
                    raise ValueError("Contact cannot hold the parts. A part separates or slides freely: add restraints or friction.")
                norm = np.linalg.norm(r)
                for a in 0.5 ** np.arange(20):
                    if np.linalg.norm(residual(q + a * dq)[0]) < norm:
                        q = q + a * dq
                        break
                else:
                    break
            # Points outside the candidate set must not have closed.
            outside = any(p.state["active"][np.setdiff1d(np.arange(len(p.gap0)), i)].any() for p, i in zip(pairs, pick))
            if converged and not outside:
                break
        else:
            if cuts >= 24 or scale - done < 1e-3 / steps:
                raise ValueError(f"Contact step {s + 1} of {steps} did not converge. Use more steps or check the contact pairs.")
            pending.insert(0, (done + scale) / 2)
            cuts += 1
            continue
        pending.pop(0)
        done, s = scale, s + 1
        r, fc, _ = residual(q)
        u = T @ q + lift
        internal = K @ u if body is None else body.evaluate(u)
        reaction = (internal - F.ravel() * scale - fc).reshape(-1, 3)
        if body is not None:
            body.commit()
        held = [float(reaction[nodes, i].sum() * (-1 if a.startswith("-") else 1)) for nodes, i, a in enforced_faces]
        # Contact zones on both parts, in reference coordinates (element centers are reference too).
        touching = np.vstack([np.vstack([xyz[p.points[p.state["active"]]],
                                         (p.bary[p.state["active"], :, None] * xyz[p.target_tri[p.hit[p.state["active"]]]]).sum(1)])
                              for p in pairs] + [np.zeros((0, 3))])
        strain = corner_strain(u, touching)
        travel = max((abs(lift.reshape(-1, 3)[nodes, i]).max() for nodes, i, _ in enforced_faces), default=scale)
        row = dict(step=s, scale=scale, travel=float(travel), force=held[0] if held else None, strain=float(strain),
                   contactForce=float(sum((p.weights * p.state["pressure"]).sum() for p in pairs)),
                   penetration=float(max((p.state["pressure"] / p.k).max(initial=0) for p in pairs)),
                   stick=float(np.mean(np.concatenate([p.state["stick"][p.state["active"]] for p in pairs]) if any(p.state["active"].any() for p in pairs) else [0])))
        if body is not None:
            row["plasticStrain"] = 100 * float(body.accumulated.max())
        history.append(row)
        states.append((q.copy(), fc.copy(), scale, [dict(p.state) for p in pairs], body.snapshot() if body is not None else None))
    # Governing state: largest strain (snap arm at full deflection), else the final step.
    worst = int(np.argmax([h["strain"] for h in history])) if study["type"] == "Insertion" else len(history) - 1
    q, fc, scale, pstates, plastic_state = states[worst]
    if body is not None:
        m.checks["plasticState"] = plastic_state
        m.checks["finalPlastic"] = states[-1][4]["accumulated"]
    values = np.zeros(len(m.p))
    for p, st in zip(pairs, pstates):
        pressure = st["pressure"][p.inverse].mean(axis=1)
        np.maximum.at(values, p.source_tri.ravel(), np.repeat(pressure, 3))
    m.checks["contactHistory"] = history
    m.checks["contactCutbacks"] = cuts
    m.checks["governingStep"] = worst + 1
    return q, fc, scale, scalar_field("Contact pressure", "MPa", values[m.boundary])


# ---------------------------------------------------------------------------
# Hand checks
# ---------------------------------------------------------------------------

def press_fit(material, *, shaft_d, hub_od, interference, length, friction=None, shaft_material=None):
    """Lame thick-cylinder press fit of a solid shaft in a hub. interference is on diameter, mm."""
    from simulation import materials
    from printing import FRICTION
    mats = materials()
    hub = mats[str(material).upper()]
    shaft = mats[str(shaft_material or material).upper()]
    d, D, delta = (number(v, k, 1e-9) for v, k in ((shaft_d, "shaft diameter"), (hub_od, "hub outside diameter"), (interference, "interference")))
    if D <= d:
        raise ValueError("Hub outside diameter must exceed the shaft diameter.")
    hub_term = (D**2 + d**2) / (D**2 - d**2) + hub["nu"]
    shaft_term = 1 - shaft["nu"]
    p = delta / (d * (hub_term / hub["E"] + shaft_term / shaft["E"]))
    hoop = p * (D**2 + d**2) / (D**2 - d**2)
    mu = FRICTION.get(str(material).upper(), 0.3) if friction is None else friction
    push = mu * p * np.pi * d * number(length, "length", 1e-9)
    return dict(pressureMPa=float(p), hubHoopMPa=float(hoop), hubRatio=float(hub["strength"] / hoop),
                pushForceN=float(push), torqueNmm=float(push * d / 2), friction=mu)


def ring_snap(material, *, diameter, wall, undercut, length=None, support="end", lead_angle=30, return_angle=45, friction=None):
    """Annular snap: a ring band of a tube expands over a lip.

    diameter: inner diameter at the lip; wall: tube wall; undercut: diametral interference;
    length: axial band the lip bears on (default 2 x wall); support: "end" (band at the open end
    of a tube, as on caps and lids), "middle" (tube continues both sides) or "free" (a lone ring).
    The tube next to the band adds stiffness over about 0.71/beta per side, beta the shell decay
    constant. Checked against 3D quadratic FE within 10% for d/t from 3 to 15."""
    from simulation import materials
    from printing import FRICTION, snap_allowable, snap_forces

    mat = materials()[str(material).upper()]
    d, t, y = (number(v, k, 1e-9) for v, k in ((diameter, "ring diameter"), (wall, "wall"), (undercut, "undercut")))
    sides = {"free": 0, "end": 1, "middle": 2}.get(support)
    if sides is None:
        raise ValueError('support must be "end", "middle" or "free".')
    strain = y / d  # hoop strain at the bore
    allow = snap_allowable(material) / 100
    L = number(length if length is not None else 2 * t, "band length", 1e-9)
    ri, rm, nu = d / 2, d / 2 + t / 2, mat.get("nu", 0.35)
    beta = (3 * (1 - nu**2) / (rm * t) ** 2) ** 0.25
    effective = L + sides * 0.707 / beta
    radial = mat["E"] * t * (y / 2) / rm**2 * 2 * np.pi * ri * effective
    mu = FRICTION.get(str(material).upper(), 0.4) if friction is None else friction
    push, pull = snap_forces(radial, lead_angle, return_angle, mu)
    note = "Shell-on-foundation ring estimate, checked against FE within 10%."
    if d / t < 3:
        note = "Thick hub (diameter under 3 x wall): run the FE insertion study."
    return dict(strainPct=100 * strain, allowablePct=100 * allow, strainRatio=allow / strain, effectiveLengthMM=float(effective),
                radialForceN=float(radial), assemblyForceN=push, separationForceN=pull, note=note)
