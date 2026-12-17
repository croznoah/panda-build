"""Forced-air cooling: steady laminar airflow with conjugate heat transfer.

Two set-ups share one solver:
- duct: the part is the air volume (a fan duct, a vent channel). conditions name an inlet face
  (speed m/s or flow L/min), outlet faces (open, ambient pressure) and optional wall heating
  (heat W or temperature °C on faces). All other faces are no-slip, adiabatic walls.
- tunnel: air at a set speed flows around the parts (heatsinks, boards, printed enclosures with
  hot components) inside an automatic box. Heat goes in as power per body (W). The parts conduct
  with their material conductivity; the air carries the heat away.

Flow: incompressible Navier-Stokes, Taylor-Hood P2-P1, Newton with Reynolds continuation.
Heat: steady advection-diffusion, P1 with SUPG, solved on air and solids together (conjugate).
Laminar and forced only (still air: Thermal studies with natural-convection correlations).
No turbulence model or radiation. SI units internally.
"""

import numpy as np
import skfem as fe
from scipy import sparse
from skfem.helpers import ddot, div, dot, grad

from linsolve import splu

AIR = dict(density=1.184, viscosity=1.85e-5, conductivity=0.026, specificHeat=1007.0)


def _number(*args, **kwargs):
    from simulation import number

    return number(*args, **kwargs)


def _sub(p, t, keep):
    """Submesh of the kept tetrahedra: points, connectivity and the global ids of its points."""
    used = np.unique(t[keep])
    local = -np.ones(len(p), int)
    local[used] = np.arange(len(used))
    return p[used], local[t[keep]], used


# ---------------------------------------------------------------------------
# Navier-Stokes
# ---------------------------------------------------------------------------

def _flow_terms_numpy(kern, u, nu, rho, lap, h_el):
    """flow_terms with numpy: L (stabilised diffusion), inertia load and Newton tangent J at
    velocity u. native.airflow_terms computes the same per element."""
    G, Phi, dxq = kern.G, kern.Phi, kern.dx
    W = kern.values(u)  # (e, q, i)
    H = kern.grad(u)  # (e, q, i, l) = d W_i / d x_l
    mag = np.linalg.norm(W, axis=2) + 1e-30
    pe = mag * h_el * rho / (2 * nu)
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = 1 / np.tanh(np.minimum(pe, 50)) - 1 / np.maximum(pe, 1e-9)
    # Streamline-upwind diffusion along the flow only: cross-stream boundary layers keep
    # their physical diffusion.
    tau = np.where(pe > 1e-6, h_el / (2 * mag) * xi, 0.0)
    adv = np.einsum("eqal,eql->eqa", G, W, optimize=True)  # W . grad(phi_a)
    stab = nu * lap + rho * np.einsum("eqa,eqb,eq->eab", adv, adv, tau * dxq, optimize=True)
    conv = rho * np.einsum("eqa,eqb,eq->eab", Phi, adv, dxq, optimize=True)
    L = kern.scalar_blocks(stab)
    inertia = kern.load(rho * np.einsum("eqil,eql->eqi", H, W, optimize=True))
    Ke = np.einsum("eqa,eqij,eqb,eq->eaibj", Phi, H, Phi, rho * dxq, optimize=True)
    # Tangent of the streamline-upwind term rho tau (W.grad u)(W.grad v) in the advecting
    # velocity (tau held): without it Newton converges only linearly at moderate Peclet.
    wt = rho * tau * dxq
    conv_u = np.einsum("eql,eqil->eqi", W, H, optimize=True)  # (W.grad) u
    Ke += np.einsum("eqaj,eqb,eqi,eq->eaibj", G, Phi, conv_u, wt, optimize=True)
    Ke += np.einsum("eqa,eqb,eqij,eq->eaibj", adv, Phi, H, wt, optimize=True)
    J = kern.scalar_blocks(stab + conv) + kern.blocks(Ke)
    return L, inertia, J


def navier_stokes(p, t, fixed, values, air, report=None, force=None, x0=None, speed_hint=None):
    """Steady incompressible flow on a tetrahedral air mesh (metres).

    fixed / values: Dirichlet velocity DOFs (P2 vector numbering 3*node+component) and their values.
    Unconstrained boundary parts are open (zero traction). force: body force N/m³ at the quadrature
    points (nel, nq, 3) (buoyancy). x0: a previous solution to start from. speed_hint: the expected
    air speed when no boundary sets it (natural convection), for the Reynolds continuation.
    Returns P2 velocity (n,3), P1 pressure and the basis; report["x"] holds the full state."""
    mesh = fe.MeshTet(p.T, t.T)
    V = fe.Basis(mesh, fe.ElementVector(fe.ElementTetP2()), intorder=3)
    Q = fe.Basis(mesh, fe.ElementTetP1(), intorder=3)
    if V.N > 240000:
        raise ValueError("The air mesh is too large. Use Coarse or a smaller tunnel.")
    rho = air["density"]

    @fe.BilinearForm
    def continuity(u, q, w):
        return -div(u) * q

    from fastasm import Kernel

    kern = Kernel(V)
    G, Phi, dxq = kern.G, kern.Phi, kern.dx
    # Element stiffness of the vector Laplacian (scalar part).
    lap = np.einsum("eqal,eqbl,eq->eab", G, G, dxq, optimize=True)
    vol = np.abs(dxq.sum(axis=1))
    h_el = np.cbrt(6 * np.sqrt(2) * vol)[:, None] / 2  # quadratic elements: half the edge

    import native

    flat_h = np.ascontiguousarray(h_el.ravel())
    per_element = native.available and (np.ascontiguousarray(Phi), np.ascontiguousarray(dxq), np.ascontiguousarray(lap))

    def flow_terms(x, nu):
        """Linear part, inertia load and Newton tangent at velocity x[:n] (vectorized)."""
        if per_element:
            # The same terms per element in one Rust pass (native.airflow_terms); J keeps the
            # full block pattern (explicit zeros too), so every Newton step has the same pattern.
            slot, indices, indptr = kern.full_pattern()
            ue = x[:n][kern.dofs].reshape(len(kern.dofs), -1, 3)
            fast = native.airflow_terms(G, *per_element[:2], per_element[2], flat_h, ue, rho, nu, slot, len(indices))
            if fast is not None:
                stab, fe_, data = fast
                inertia = np.bincount(kern.dofs.ravel(), fe_.ravel(), minlength=kern.N)
                return kern.scalar_blocks(stab), inertia, sparse.csr_matrix((data, indices, indptr), shape=(kern.N, kern.N))
        return _flow_terms_numpy(kern, x[:n], nu, rho, lap, h_el)

    B = fe.asm(continuity, V, Q)
    n = V.N
    free = np.ones(n + Q.N, bool)
    free[fixed] = False
    x = np.zeros(n + Q.N)
    x[fixed] = values
    speed = max(np.abs(values).max() if len(values) else 0.0, speed_hint or 0.0, 1e-12)
    body_load = kern.load(force) if force is not None else None
    size = np.ptp(p, axis=0).max()
    target = air["viscosity"]
    # Reynolds continuation: start viscous and lower the viscosity toward air, halving each time;
    # a stage that fails is retried from the last converged flow with a smaller reduction.
    nus = [target]
    while rho * speed * size / nus[0] > 60:
        nus.insert(0, nus[0] * 2)
    BT = B.T.tocsr()
    layout = {}

    def system(w):
        """[[w, B^T], [B, 0]] restricted to the free DOFs. Its CSR layout depends only on w's
        pattern (fixed on the Rust path), so it is worked out once and later systems are one
        gather of the same values sparse.bmat()[free][:, free] would place."""
        if layout.get("indices") is not w.indices:
            marks = [sparse.csr_matrix((np.arange(start, start + m.nnz, dtype=np.float64) + 1, m.indices, m.indptr), shape=m.shape)
                     for start, m in ((0, w), (w.nnz, BT), (w.nnz + BT.nnz, B))]
            M = sparse.bmat([[marks[0], marks[1]], [marks[2], None]], format="csr")[free][:, free]
            layout.update(indices=w.indices, take=M.data.astype(np.int64) - 1, pattern=(M.indices, M.indptr, M.shape))
        indices, indptr, shape = layout["pattern"]
        values = np.concatenate([w.data, BT.data, B.data])[layout["take"]]
        return sparse.csr_matrix((values, indices.copy(), indptr.copy()), shape=shape)

    def residual(x, nu):
        L, inertia, J = flow_terms(x, nu)
        res = np.concatenate([L @ x[:n] + BT @ x[n:], B @ x[:n]])
        res[:n] += inertia
        if holder["load"] is not None:
            res[:n] -= holder["load"]
        return res, J

    lu = [None, 0]
    exact = [False]
    holder = dict(load=body_load)

    def solve(J, r):
        """Inexact Newton: GMRES preconditioned by the last factorization; refactor when it stalls."""
        from scipy.sparse.linalg import LinearOperator, gmres

        if lu[0] is not None:
            M = LinearOperator(J.shape, matvec=lu[0].solve)
            count = [0]
            y, info = gmres(J, r, M=M, rtol=1e-3, restart=30, maxiter=1, callback=lambda _: count.__setitem__(0, count[0] + 1),
                            callback_type="pr_norm")
            if info == 0 and count[0] <= 20:
                return y
        lu[0] = None  # free the old factors first: two at once would double peak memory
        lu[0] = splu(J)
        lu[1] += 1
        return lu[0].solve(r)

    def newton(x, nu, tol):
        nonlocal iterations
        res, w = residual(x, nu)
        scale = np.linalg.norm(kern.scalar_blocks(nu * lap) @ x[:n]) + (np.linalg.norm(holder["load"][free[:n]]) if holder["load"] is not None else 0) + 1e-30
        for it in range(20):
            norm = np.linalg.norm(res[free])
            if norm < tol * scale:
                return x
            J = system(w)
            dx = solve(J, -res[free])
            iterations += 1
            for step in (1.0, 0.5, 0.25, 0.1):
                trial = x.copy()
                trial[free] += step * dx
                res_t, w_t = residual(trial, nu)
                if np.linalg.norm(res_t[free]) < norm:
                    x, res, w = trial, res_t, w_t
                    break
            else:
                if exact[0]:
                    return None
                exact[0] = True  # the inexact direction failed: retry with an exact Newton step
                lu[0] = None
                continue
            exact[0] = False
        return x if np.linalg.norm(res[free]) < max(tol, 1e-6) * scale else None

    iterations, stage, last = 0, 0, None
    if x0 is not None:
        # Warm start (coupled iterations): try the target viscosity at once, else continue as usual.
        out = newton(x0.copy(), target, 1e-8)
        if out is not None:
            x, nus = out, []
    while nus:
        nu = nus[0]
        # Intermediate stages only seed the next one: a loose tolerance is enough there.
        out = newton(x.copy(), nu, 1e-8 if len(nus) == 1 else 1e-3)
        if out is None:
            if last is None and stage < 6:
                nus.insert(0, nu * 4)  # the first stage was too ambitious: start more viscous
                stage += 1
                continue
            if last is None or last / nu < 1.03 or stage > 40:
                raise ValueError("The airflow did not settle: steady laminar flow may not exist at this speed. Lower the speed, refine the mesh or simplify.")
            nus.insert(0, np.sqrt(nu * last))  # smaller step from the last converged viscosity
            stage += 1
            continue
        x, last = out, nu
        nus.pop(0)
    if report is not None:
        report.update(newton=report.get("newton", 0) + iterations, retries=report.get("retries", 0) + stage,
                      factorizations=report.get("factorizations", 0) + lu[1], x=x)
    u = x[:n].reshape(-1, 3)
    return u, x[n:], V


# ---------------------------------------------------------------------------
# Conjugate heat transfer
# ---------------------------------------------------------------------------

def energy(p, t, conductivity, rho_cp, velocity, source, fixed, fixed_values, flux=None):
    """Steady advection-diffusion on all tetrahedra (quadratic, SUPG). Temperatures relative to ambient.

    conductivity, rho_cp, source (W/m³): per element. velocity: (3, nel, nq) at the quadrature
    points of intorder=4, zero in solids (the P2 Taylor-Hood velocity, nearly divergence-free).
    Quadratic temperatures resolve thin thermal boundary layers. fixed: P2 dof indices, or a
    function of the dof locations returning a mask. flux: heat input W per P2 dof.
    Returns P2 dof values (vertices first)."""
    mesh = fe.MeshTet(p.T, t.T)
    basis = fe.Basis(mesh, fe.ElementTetP2(), intorder=4)
    if callable(fixed):
        fixed = np.flatnonzero(fixed(basis.doflocs))
        fixed_values = np.broadcast_to(fixed_values, fixed.shape)
    nq = basis.X.shape[1]
    u = velocity
    vol = np.abs(basis.dx.sum(axis=1))
    h = np.cbrt(6 * np.sqrt(2) * vol) / 2  # quadratic elements
    k = conductivity[:, None] * np.ones(nq)
    rc = rho_cp[:, None] * np.ones(nq)
    mag = np.linalg.norm(u, axis=0) + 1e-30
    peclet = rc * mag * h[:, None] / (2 * k)
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = 1 / np.tanh(np.minimum(peclet, 50)) - 1 / np.maximum(peclet, 1e-12)
    tau = np.where(peclet > 1e-8, h[:, None] / (2 * mag) * xi, 0.0)

    @fe.BilinearForm
    def operator(T, s, w):
        adv = w.rc * dot(w.u, grad(T))
        return w.k * dot(grad(T), grad(s)) + adv * s + w.tau * adv * dot(w.u, grad(s))

    @fe.LinearForm
    def load(s, w):
        return w.q * (s + w.tau * dot(w.u, grad(s)))

    K = fe.asm(operator, basis, k=k, rc=rc, u=u, tau=tau)
    f = fe.asm(load, basis, q=source[:, None] * np.ones(nq), u=u, tau=tau)
    if flux is not None:
        f = f + flux
    T = np.zeros(basis.N)
    T[fixed] = fixed_values
    free = np.ones(basis.N, bool)
    free[fixed] = False
    T[free] = splu(K[free][:, free].tocsc()).solve(f[free] - K[free][:, ~free] @ T[~free])
    energy.mesh = mesh
    return T


# ---------------------------------------------------------------------------
# Studies
# ---------------------------------------------------------------------------

def airflow(m, study):
    from simulation import scalar_field

    mode = study.get("setup", "tunnel" if study.get("tunnel") or not any(c["kind"] == "inlet" for c in study["conditions"]) else "duct")
    ambient = _number(study.get("ambient", 25), "ambient °C", -50, 200)
    if mode == "duct":
        fields, metrics = _duct(m, study)
    elif mode == "tunnel":
        fields, metrics = _tunnel(m, study)
    else:
        raise ValueError('setup must be "duct" or "tunnel".')
    for f in fields:
        if f["unit"] == "°C":
            f["values"] = [v + ambient for v in f["values"]]
    for key in list(metrics):
        if key == "Peak °C" or key.startswith("Mean surface temperature"):
            metrics[key] += ambient
    return fields, metrics


def _duct(m, study):
    from simulation import scalar_field

    if len(m.bodies) != 1:
        raise ValueError("A duct study needs the air volume as one solid.")
    p, t = m.p / 1000, m.t
    mesh = fe.MeshTet(p.T, t.T)
    edge = {tuple(e): len(m.p) + i for i, e in enumerate(mesh.edges.T)}

    def face_nodes(tag):
        tri = m.tri[tag]
        mids = [edge[tuple(sorted((a, b)))] for row in tri for a, b in zip(row, np.roll(row, 1))]
        return np.unique(np.concatenate([tri.ravel(), mids]))

    inlets = [c for c in study["conditions"] if c["kind"] == "inlet"]
    outlets = [c for c in study["conditions"] if c["kind"] == "outlet"]
    if len(inlets) != 1 or not outlets:
        raise ValueError("Give one inlet face (speed m/s or flow L/min) and at least one outlet face.")
    inlet = inlets[0]
    tri, cross = m.face(inlet)
    area = np.linalg.norm(cross, axis=1).sum() * 1e-6
    normal = cross.sum(axis=0) / np.linalg.norm(cross.sum(axis=0))
    if np.dot(normal, m.p.mean(axis=0) - m.p[tri].mean(axis=(0, 1))) < 0:
        normal = -normal  # into the air volume
    if "flow" in inlet:
        mean = _number(inlet["flow"], "inlet flow L/min", 1e-9) / 60000 / area
    else:
        mean = _number(inlet["value"], "inlet speed m/s", 1e-9, 100)
    open_faces = {c["face"] for c in outlets}
    wall_nodes = np.unique(np.concatenate([face_nodes(tag) for tag in m.tri if tag not in open_faces and tag != inlet["face"]]))
    in_nodes = np.setdiff1d(face_nodes(inlet["face"]), wall_nodes)
    fixed = np.concatenate([(3 * wall_nodes[:, None] + np.arange(3)).ravel(), (3 * in_nodes[:, None] + np.arange(3)).ravel()])
    # Plug inflow: the wall ring stays at zero, so scale the plug to deliver the requested flow
    # (edge-midpoint rule, exact for the quadratic velocity on each triangle).
    plug = np.zeros(len(m.p) + len(edge))
    plug[in_nodes] = 1.0
    mids = np.array([[edge[tuple(sorted((x, y)))] for x, y in zip(row, np.roll(row, 1))] for row in tri])
    carried = (plug[mids].mean(axis=1) * np.linalg.norm(cross, axis=1) * 1e-6).sum()
    mean = mean * area / max(carried, 1e-30)
    values = np.concatenate([np.zeros(3 * len(wall_nodes)), np.tile(normal * mean, len(in_nodes))])
    report = {}
    u, pressure, V = navier_stokes(p, t, fixed, values, AIR, report)
    fluxes = {}
    for tag in [inlet["face"], *open_faces]:
        tri = m.tri[tag]
        a, b, c = p[tri].transpose(1, 0, 2)
        nrm = np.cross(b - a, c - a) / 2
        if np.mean(np.einsum("ij,ij->i", nrm, a - p.mean(axis=0))) < 0:
            nrm = -nrm
        mids = np.array([[edge[tuple(sorted((x, y)))] for x, y in zip(row, np.roll(row, 1))] for row in tri])
        vel = u[mids].mean(axis=1)  # midpoint rule on edge midpoints: exact for quadratics
        fluxes[tag] = float(np.einsum("ij,ij->", vel, nrm))
    inflow = -fluxes.pop(inlet["face"])
    if inflow <= 0:
        raise ValueError("No flow enters through the inlet. Check the inlet face.")
    balance = abs(inflow - sum(fluxes.values())) / inflow
    speed = np.linalg.norm(u, axis=1)
    width = 2 * np.sqrt(area / np.pi)
    re = AIR["density"] * mean * width / AIR["viscosity"]
    vertex_u = u[: len(m.p)]
    drop = float(pressure[np.unique(m.tri[inlet["face"]])].mean() - np.mean([pressure[np.unique(m.tri[f])].mean() for f in open_faces]))
    m.checks.update(airflow=dict(setup="duct", reynolds=re, balance=balance, outletFlowLmin={int(k): v * 60000 for k, v in fluxes.items()}, **{k: v for k, v in report.items() if k != "x"}))
    metrics = {
        "Flow L/min": inflow * 60000,
        "Pressure drop Pa": drop,
        "Peak air speed m/s": float(speed.max()),
        "Reynolds": re,
    }
    for tag, q in fluxes.items():
        metrics[f"Outlet {tag} share %"] = 100 * q / inflow
    outlet_speed = {}
    for tag in open_faces:
        nodes = np.unique(m.tri[tag])
        outlet_speed[tag] = float(np.linalg.norm(vertex_u[nodes], axis=1).max())
    metrics["Peak outlet speed m/s"] = max(outlet_speed.values())
    fields = [scalar_field("Air speed", "m/s", speed[: len(m.p)][m.boundary]),
              scalar_field("Pressure", "Pa", pressure[m.boundary])]
    heats = [c for c in study["conditions"] if c["kind"] in ("heat", "temperature")]
    if heats:
        flux = np.zeros(len(m.p) + len(edge))
        inlet_dofs = face_nodes(inlet["face"])
        fixed_t, fixed_v = [inlet_dofs], [np.zeros(len(inlet_dofs))]
        power = 0.0
        for c in heats:
            tri, cross = m.face(c)
            if c["kind"] == "heat":
                w = _number(c["value"], "heat W", 0)
                a = np.linalg.norm(cross, axis=1)
                # Uniform flux on a quadratic triangle loads only its edge midpoints, a third each.
                mids = np.array([[edge[tuple(sorted((x, y)))] for x, y in zip(row, np.roll(row, 1))] for row in tri])
                np.add.at(flux, mids.ravel(), np.repeat(w * a / a.sum() / 3, 3))
                power += w
            else:
                nodes = face_nodes(c["face"])
                fixed_t.append(nodes)
                fixed_v.append(np.full(len(nodes), _number(c["value"], "wall temperature °C", -100, 500) - study.get("ambient", 25)))
        fixed_t, idx = np.unique(np.concatenate(fixed_t), return_index=True)
        uq = fe.Basis(V.mesh, V.elem, intorder=4).interpolate(u.ravel()).value
        T = energy(p, t, np.full(len(t), AIR["conductivity"]), np.full(len(t), AIR["density"] * AIR["specificHeat"]),
                   uq, np.zeros(len(t)), fixed_t, np.concatenate(fixed_v)[idx], flux)
        # Mixing-cup (flow-weighted) outlet temperature: integral of u.n T over the outlet faces.
        carried = 0.0
        for tag in open_faces:
            tri = m.tri[tag]
            a_, b_, c_ = p[tri].transpose(1, 0, 2)
            nrm = np.cross(b_ - a_, c_ - a_) / 2
            if np.mean(np.einsum("ij,ij->i", nrm, a_ - p.mean(axis=0))) < 0:
                nrm = -nrm
            for i, j in ((0, 1), (1, 2), (2, 0)):
                mid = np.array([edge[tuple(sorted((x, y)))] for x, y in zip(tri[:, i], tri[:, j])])
                carried += (np.einsum("ij,ij->i", u[mid], nrm) * T[mid]).sum() / 3
        out_rise = carried / sum(fluxes.values())
        metrics["Peak °C"] = float(T.max())
        metrics["Outlet air rise °C"] = float(out_rise)
        if power:
            metrics["Energy balance %"] = 100 * AIR["density"] * AIR["specificHeat"] * inflow * out_rise / power
        fields.insert(0, scalar_field("Temperature", "°C", T[m.boundary]))
    return fields, metrics


def _tunnel(m, study):
    """Air around the parts in a box: inlet upstream, open outlet downstream, slip side walls."""
    import gmsh
    from scipy.spatial import cKDTree
    from simulation import SIZES, direction, part_file, scalar_field, materials, material, study_parts

    tunnel = dict(study.get("tunnel") or {})
    if study.get("convection") == "natural" or tunnel.get("speed") == 0:
        raise ValueError('For still air (no fan) use a Thermal study with dict(kind="natural") on the cooled faces: '
                         'it applies natural-convection correlations per face.')
    axis = direction(tunnel.get("axis", "+X"))
    if np.count_nonzero(axis) != 1:
        raise ValueError("The tunnel axis must be +X, -X, +Y, -Y, +Z or -Z.")
    a = int(np.flatnonzero(axis)[0])
    speed = _number(tunnel.get("speed", 1.0), "air speed m/s", 1e-4, 50)
    lo, hi = m.p.min(axis=0), m.p.max(axis=0)
    span = hi - lo
    L = span.max()
    pad = np.full(3, 0.6 * L)
    up, down = 0.8 * L, 2.0 * L
    box_lo, box_hi = lo - pad, hi + pad
    if axis[a] > 0:
        box_lo[a], box_hi[a] = lo[a] - up, hi[a] + down
    else:
        box_lo[a], box_hi[a] = lo[a] - down, hi[a] + up
    level = study.get("mesh", "Balanced")
    near = L / SIZES[level] * 0.8
    far = L / 3
    parts = study_parts(study)
    parts = parts if isinstance(parts, list) else [parts]
    gmsh.initialize([], readConfigFiles=False, run=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ = gmsh.model.occ
        solids = []
        for name in parts:
            solids += [tag for dim, tag in occ.importShapes(str(part_file(name))) if dim == 3]
        box = occ.addBox(*box_lo, *(box_hi - box_lo))
        out, mapping = occ.fragment([(3, box)], [(3, s) for s in solids])
        occ.synchronize()
        body_vol = [g[0][1] for g in mapping[1:]]
        air_vols = [tag for dim, tag in mapping[0] if tag not in body_vol]
        surfaces = [tag for _, tag in gmsh.model.getBoundary([(3, v) for v in body_vol], oriented=False)]
        field = gmsh.model.mesh.field
        dist = field.add("Distance")
        field.setNumbers(dist, "SurfacesList", surfaces)
        thr = field.add("Threshold")
        for key, value in dict(InField=dist, SizeMin=near, SizeMax=far, DistMin=0.1 * L, DistMax=1.2 * L).items():
            field.setNumber(thr, key, value)
        field.setAsBackgroundMesh(thr)
        gmsh.option.setNumber("Mesh.MeshSizeExtendFromBoundary", 0)
        gmsh.option.setNumber("Mesh.MeshSizeFromPoints", 0)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 12)
        gmsh.option.setNumber("Mesh.MeshSizeMax", far)
        gmsh.model.mesh.generate(3)
        ids, xyz, _ = gmsh.model.mesh.getNodes()
        remap = np.empty(int(ids.max()) + 1, int)
        remap[ids] = np.arange(len(ids))
        P = xyz.reshape(-1, 3)
        tets, owner = [], []
        for vol in air_vols + body_vol:
            _, conn = gmsh.model.mesh.getElementsByType(4, vol)
            tets.append(remap[conn].reshape(-1, 4))
            owner.append(np.full(len(tets[-1]), -1 if vol in air_vols else body_vol.index(vol)))
        Tt, owner = np.vstack(tets), np.concatenate(owner)
    finally:
        gmsh.finalize()
    if len(Tt) > 400000:
        raise ValueError("The tunnel mesh is too large. Use Coarse.")
    # Air submesh and its boundary conditions.
    pa, ta, glob = _sub(P / 1000, Tt, owner < 0)
    mesh = fe.MeshTet(pa.T, ta.T)
    V = fe.Basis(mesh, fe.ElementVector(fe.ElementTetP2()), intorder=1)
    loc = V.doflocs[:, ::3].T * 1000
    tol = 1e-6 * L
    facets = mesh.boundary_facets()
    dofs_b = np.unique(V.get_dofs(facets).flatten())
    bnodes = np.unique(dofs_b // 3)
    xb = loc[bnodes]
    inlet_side = box_lo[a] if axis[a] > 0 else box_hi[a]
    outlet_side = box_hi[a] if axis[a] > 0 else box_lo[a]
    is_in = np.abs(xb[:, a] - inlet_side) < tol
    is_out = np.abs(xb[:, a] - outlet_side) < tol
    sides = [(np.abs(xb[:, d] - box_lo[d]) < tol) | (np.abs(xb[:, d] - box_hi[d]) < tol) for d in range(3)]
    is_box = is_in | is_out | sides[0] | sides[1] | sides[2]
    wall = bnodes[~is_box]
    inl = bnodes[is_in]
    fixed = [3 * wall[:, None] + np.arange(3), 3 * inl[:, None] + np.arange(3)]
    values = [np.zeros(3 * len(wall)), np.tile(axis * speed, len(inl))]
    for d in range(3):
        if d == a:
            continue
        s = bnodes[sides[d] & ~is_in & ~is_out]
        s = np.setdiff1d(s, np.concatenate([wall, inl]))
        fixed.append(3 * s + d)
        values.append(np.zeros(len(s)))
    fixed, keep = np.unique(np.concatenate([f.ravel() for f in fixed]), return_index=True)
    values = np.concatenate(values)[keep]
    report = {}
    u, pressure, V = navier_stokes(pa, ta, fixed, values, AIR, report)
    # Energy on air and solids together.
    cards = materials()
    mat = material(study)
    per_body = study.get("bodyMaterials") or {}
    k_body = []
    for i in range(len(body_vol)):
        card = cards.get(str(per_body.get(str(i), per_body.get(i, ""))).upper()) or mat
        if "conductivity" not in card:
            raise ValueError(f"No thermal conductivity for {card.get('name', 'the material')}: give conductivity in W/m K in a custom card.")
        k_body.append(card["conductivity"])
    k = np.where(owner < 0, AIR["conductivity"], np.array(k_body + [0])[owner])
    rc = np.where(owner < 0, AIR["density"] * AIR["specificHeat"], 0.0)

    def velocity_q(u):
        uq_air = fe.Basis(V.mesh, V.elem, intorder=4).interpolate(u.ravel()).value
        velocity = np.zeros((3, len(Tt), uq_air.shape[2]))
        velocity[:, owner < 0] = uq_air
        return velocity
    vols = np.abs(np.linalg.det(np.stack([P[Tt[:, i]] - P[Tt[:, 0]] for i in (1, 2, 3)], axis=1))) / 6e9
    source = np.zeros(len(Tt))
    total = 0.0
    for c in study["conditions"]:
        if c["kind"] != "heat":
            raise ValueError('Tunnel studies take dict(kind="heat", body=index, value=W) heat sources only.')
        i = int(c.get("body", 0))
        if not 0 <= i < len(body_vol):
            raise ValueError(f"Body {i} is not in the part: use 0 to {len(body_vol) - 1}.")
        w = _number(c["value"], "heat W", 0)
        source[owner == i] += w / vols[owner == i].sum()
        total += w
    if not total:
        raise ValueError("Add a heat source: dict(kind=\"heat\", body=0, value=W).")
    pt = P / 1000
    T = energy(pt, Tt, k, rc, velocity_q(u), source, lambda X: np.abs(X[a] * 1000 - inlet_side) < tol, 0.0)
    # Outflow energy balance through the outlet plane.
    out_mask = np.abs(loc[:, a] - outlet_side) < tol
    # Display: temperatures on the part surface from the nearest solid node.
    solid_nodes = np.unique(Tt[owner >= 0])
    _, near_idx = cKDTree(P[solid_nodes]).query(m.p[m.boundary])
    surface_T = T[solid_nodes][near_idx]
    # Heat transfer coefficient from the mean surface temperature.
    surface_area = sum(f["area"] for f in m.faces) * 1e-6
    hmean = total / max(surface_area * surface_T.mean(), 1e-12)
    # Heat carried out through the outlet plane: integral of rho cp (u.n) T with quadratic fields.
    full = energy.mesh
    edge_full = {tuple(e): len(P) + i for i, e in enumerate(np.sort(full.edges.T, axis=1))}
    air_edges = np.sort(glob[mesh.edges.T], axis=1)
    T_air = np.concatenate([T[glob], T[[edge_full[tuple(e)] for e in air_edges]]])
    out_faces = mesh.boundary_facets()
    fc = pa[mesh.facets[:, out_faces]].mean(axis=0) * 1000
    outlet = out_faces[np.abs(fc[:, a] - outlet_side) < tol]
    fbT = fe.FacetBasis(mesh, fe.ElementTetP2(), facets=outlet)
    fbU = fe.FacetBasis(mesh, V.elem, facets=outlet)

    @fe.Functional
    def outflow(w):
        return dot(w.u, w.n) * w.T

    carried = AIR["density"] * AIR["specificHeat"] * float(fe.asm(outflow, fbT, u=fbU.interpolate(u.ravel()).value, T=fbT.interpolate(T_air).value))
    re = AIR["density"] * speed * L / 1000 / AIR["viscosity"]
    m.checks.update(airflow=dict(setup="tunnel", reynolds=re, axis=axis.tolist(), box=[box_lo.tolist(), box_hi.tolist()],
                                 airNodes=int(len(pa)), energyBalance=carried / total, **{k: v for k, v in report.items() if k != "x"}))
    metrics = {
        "Peak °C": float(surface_T.max()),
        "Mean surface temperature °C": float(surface_T.mean()),
        "Heat W": total,
        "Air speed m/s": speed,
        "Mean h W/m²K": float(hmean),
        "Peak air speed m/s": float(np.linalg.norm(u, axis=1).max()),
        "Reynolds": re,
        "Energy balance %": 100 * carried / total,
    }
    # Hottest point of each body against its plastic's service limit.
    from simulation_heat import THERMAL

    ambient = _number(study.get("ambient", 25), "ambient °C", -50, 200)
    margins = []
    for i in range(len(body_vol)):
        key = str(per_body.get(str(i), per_body.get(i, study["material"] if isinstance(study["material"], str) else ""))).upper()
        if key in THERMAL:
            hot = float(T[np.unique(Tt[owner == i])].max()) + ambient
            margins.append((THERMAL[key]["limit"] - hot, key, THERMAL[key]["limit"], i))
    if margins:
        margin, key, limit, body = min(margins)
        metrics["Margin to service limit °C"] = margin
        m.checks["airflow"].update(limitC=limit, limitMaterial=key, limitBody=body)
    fields = [scalar_field("Temperature", "°C", surface_T)]
    return fields, metrics
