"""Specialized Python studies for the simulation skill. All use mm, N and seconds."""

import numpy as np
from scipy.integrate import solve_ivp
from linsolve import splu
from scipy.spatial import cKDTree
import skfem as fe
from skfem.helpers import ddot, sym_grad
from skfem.models.elasticity import linear_stress
from simulation import direction, number, scalar_field
import sim_progress


def hinge(m, study, mat):
    """One rigid solid rotating about a specified fixed axis; inertia integrated over tetrahedra."""
    pivot = np.asarray(study["pivot"], float)
    if pivot.shape != (3,) or not np.isfinite(pivot).all():
        raise ValueError("Enter a finite XYZ pivot in mm.")
    axis = direction(study["axis"])
    torque = number(study.get("torque", 0), "torque")
    seconds = number(study["seconds"], "duration", 0.001, 120)
    rate = number(study.get("speed", 0), "angular velocity")
    gravity = direction(study["gravity"]) * 9806.65 if study.get("gravity") else np.zeros(3)
    r = m.p - pivot
    r -= (r @ axis)[:, None] * axis
    vertices = m.p[m.t]
    mass = abs(np.linalg.det(vertices[:, 1:] - vertices[:, :1])) / 6 * mat["density"] * 1e-9
    center = np.average(r[m.t].mean(axis=1), axis=0, weights=mass)
    inertia = mass @ ((r[m.t] ** 2).sum(axis=(1, 2)) + (r[m.t].sum(axis=1) ** 2).sum(axis=1)) / 20

    spring = number(study.get("torsion", 0), "torsional stiffness", 0)
    drag = number(study.get("drag", 0), "viscous damping", 0)

    def rhs(t, y):
        angle, speed = y
        arm = np.cos(angle) * center + np.sin(angle) * np.cross(axis, center)
        return speed, (
            torque - spring * angle - drag * speed + axis @ np.cross(arm, mass.sum() * gravity)
        ) / inertia

    solution = solve_ivp(rhs, (0, seconds), (0, rate), t_eval=np.linspace(0, seconds, 361), rtol=1e-8, atol=1e-10)
    if not solution.success:
        raise ValueError(solution.message)
    angles, speeds = solution.y
    peak = abs(speeds).max()
    field = scalar_field("Peak speed", "mm/s", np.linalg.norm(r[m.boundary], axis=1) * peak)
    field["motion"] = dict(angles=angles.tolist(), pivot=pivot.tolist(), axis=axis.tolist(), seconds=seconds)
    return [field], {
        "Peak rad/s": peak,
        "Final angle °": np.degrees(angles[-1]),
        "Duration s": seconds,
        "Mass g": mass.sum() * 1e6,
    }


def drop(m, study, basis, T, A, M):
    """Undamped linear free response after an idealized arrest, average-acceleration Newmark."""
    height = number(study["height"], "drop height", 0.001)
    speed = np.sqrt(2 * 9806.65 * height)
    velocity = direction(study["axis"]) * speed
    dt = number(study["dt"], "time step", 1e-10, 0.1)
    steps = int(number(study["steps"], "step count", 10, 600))
    if any(bc["kind"] != "fixed" for bc in study["conditions"]):
        raise ValueError("Use only fully arrested contact faces for the drop estimate.")
    v = T.T @ np.tile(velocity, basis.N // 3)
    q = np.zeros_like(v)
    a = np.zeros_like(v)
    solve = splu((M + (dt * dt / 4) * A).tocsc())
    envelope = np.zeros(len(m.p))
    peak_step = 0
    peak_vector = None
    for step in range(1, steps + 1):
        sim_progress.step((step - 1) / steps, f"Time step {step} of {steps}")
        pred = q + dt * v + (dt * dt / 4) * a
        new_a = solve.solve(-(A @ pred))
        q = pred + (dt * dt / 4) * new_a
        v += (dt / 2) * (a + new_a)
        a = new_a
        full = (T @ q).reshape(-1, 3)[: len(m.p)]
        dist = np.linalg.norm(full, axis=1)
        if dist.max() > envelope.max():
            peak_vector, peak_step = full[m.boundary], step
        envelope = np.maximum(envelope, dist)
    return [scalar_field("Displacement envelope", "mm", envelope[m.boundary], peak_vector)], {
        "Impact speed m/s": speed / 1000,
        "Peak travel mm": envelope.max(),
        "Peak time ms": dt * peak_step * 1000,
        "Window ms": dt * steps * 1000,
        "Step µs": dt * 1e6,
    }


def optimize(m, study, basis, T, F, lam, mu):
    """Volume-constrained compliance minimization using SIMP and a sensitivity filter."""
    if study.get("order") != 1 or len(m.t) > 6000:
        raise ValueError("Use order=1 and a coarse mesh below 6,000 elements for topology.")
    if any(c["kind"] == "gravity" for c in study["conditions"]):
        raise ValueError("Use fixed external loads for topology optimization.")
    target = number(study["fraction"], "retained fraction", 0.15, 0.95)
    iterations = int(number(study.get("iterations", 20), "iterations", 2, 60))
    C = linear_stress(lam, mu)
    volume = basis.dx.sum(axis=1)
    rhs = T.T @ F.ravel()
    if not np.linalg.norm(rhs):
        raise ValueError("Apply a load to unconstrained nodes.")
    centroids = m.p[m.t].mean(axis=1)
    tree = cKDTree(centroids)
    radius = number(study.get("filterRadius", 2 * np.median(np.cbrt(volume))), "filter radius mm", 1e-8)
    keep = np.zeros(len(volume), bool)
    for face in study.get("preserve", []):
        tri, _ = m.face({"face": face})
        keep |= np.isin(m.t, tri).any(axis=1)
    reserved = volume[keep].sum() / volume.sum()
    if reserved + 0.02 * (1 - reserved) >= target:
        raise ValueError("Preserved interfaces leave too little design space for this target.")
    filt = tree.sparse_distance_matrix(tree, radius, output_type="coo_matrix").tocsr()
    filt.data = radius - filt.data
    weights = filt @ np.ones_like(volume)
    rho = np.full(len(volume), (target - reserved) / (1 - reserved))
    rho[keep] = 1.0
    law = lambda x: 0.001 + 0.999 * x**3

    from fastasm import Kernel, isotropic

    kernel = Kernel(basis)
    Ciso = isotropic(lam, mu, basis.dx.shape)
    for i in range(iterations + 1):
        K = kernel.matrix(Ciso, weight=law(rho))
        q = splu((T.T @ K @ T).tocsc()).solve(rhs)
        if i == 0:
            initial = float(rhs @ q)
        if i == iterations:
            break
        strain = sym_grad(basis.interpolate(T @ q))
        energy = (ddot(C(strain), strain) * basis.dx).sum(axis=1)
        sensitivity = (filt @ (rho**3 * 2.997 * energy / volume)) / (weights * rho)
        lo, hi = 0.0, max(1.0, float(sensitivity.max()) * 1e5)
        for _ in range(64):
            mid = (lo + hi) / 2
            test = np.clip(
                rho * np.sqrt(np.maximum(sensitivity, 0) / mid),
                np.maximum(0.02, rho - 0.15),
                np.minimum(1, rho + 0.15),
            )
            test[keep] = 1
            if volume @ test > target * volume.sum():
                lo = mid
            else:
                hi = mid
        rho = test
    mean = np.bincount(m.t.ravel(), np.repeat(volume * rho, 4)) / np.bincount(m.t.ravel(), np.repeat(volume, 4))
    return [scalar_field("Material density", "%", 100 * mean[m.boundary])], {
        "Preserved %": 100 * reserved,
        "Retained %": 100 * np.average(rho, weights=volume),
        "Iterations": iterations,
        "Start N mm": initial,
        "Final N mm": float(rhs @ q),
    }


def impact(m, study, mat):
    """Small-strain, frictionless plane impact. Implicit average-acceleration Newmark."""
    from scipy import sparse
    from skfem.models.elasticity import linear_elasticity, lame_parameters
    from skfem.helpers import dot
    from simulation_physics import contact

    if len(study["conditions"]) != 1 or study["conditions"][0]["kind"] != "impact":
        raise ValueError("Select a single flat leading impact face.")
    bc = study["conditions"][0]
    axis = direction(study["axis"])
    tri, areas = m.face(bc)
    front = m.p @ axis
    if np.max(front) - np.min(front[tri]) > 1e-6:
        raise ValueError("The impact face must lead the part and be perpendicular to the drop direction.")
    if study.get("order", 2) != 2:
        raise ValueError("Impact requires quadratic elements.")
    dt = number(study["dt"], "time step s", 1e-10, 0.1)
    steps = int(number(study["steps"], "step count", 10, 600))
    speed = np.sqrt(2 * 9806.65 * number(study["height"], "height mm", 1e-6))
    k = number(study["stiffness"], "contact stiffness N/mm", 1e-9)
    mesh = fe.MeshTet(m.p.T, m.t.T)
    basis = fe.Basis(mesh, fe.ElementVector(fe.ElementTetP2()), intorder=4)
    if basis.N > 18000:
        raise ValueError("Use Coarse or simplify geometry for impact.")
    edge = {tuple(e): len(m.p) + i for i, e in enumerate(mesh.edges.T)}
    nodes = np.array([[edge[tuple(sorted((a, b)))] for a, b in zip(t, np.roll(t, 1))] for t in tri])
    idx, inv = np.unique(nodes, return_inverse=True)
    area = np.linalg.norm(areas, axis=1)
    weights = np.bincount(inv.ravel(), np.repeat(area / area.sum() / 3, 3))
    D = sparse.csr_matrix(
        (np.tile(axis, len(idx)), (np.repeat(np.arange(len(idx)), 3), (3 * idx[:, None] + np.arange(3)).ravel())),
        shape=(len(idx), basis.N),
    )

    @fe.BilinearForm
    def inertia(a, b, w):
        return dot(a, b)

    M = fe.asm(inertia, basis) * mat["density"] * 1e-9
    K = fe.asm(linear_elasticity(*lame_parameters(mat["E"], mat["nu"])), basis)
    T = sparse.eye(basis.N, format="csr")
    A = K + (4 / dt**2) * M
    v = np.tile(axis * speed, basis.N // 3)
    q = np.zeros_like(v)
    a = np.zeros_like(v)
    history = []
    peak = penetration = 0.0
    cache = {}
    best = None
    for i in range(steps):
        sim_progress.step(i / steps, f"Time step {i + 1} of {steps}")
        pred = q + dt * v + dt**2 * a / 4
        q, _ = contact(m, [(D, k * weights, 0.0)], T, A, (4 / dt**2) * (M @ pred), cache)
        acc = 4 / dt**2 * (q - pred)
        v += dt * (a + acc) / 2
        a = acc
        force = m.checks["contactForce"]
        history.append([dt * (i + 1), force])
        penetration = max(penetration, m.checks["penetration"])
        if force > peak:
            peak = force
            best = q.reshape(-1, 3)[m.boundary]
    if best is None:
        raise ValueError("Impact was not resolved. Reduce the time step.")
    m.checks.update(impact=history, contactForce=peak, penetration=penetration)
    return [scalar_field("Travel at peak force", "mm", np.linalg.norm(best, axis=1), best)], {
        "Peak contact N": peak,
        "Penetration mm": penetration,
        "Impact speed m/s": speed / 1000,
        "Impulse N s": float(np.trapezoid([0] + [h[1] for h in history], dx=dt)),
        "Window ms": steps * dt * 1000,
        "Final force N": force,
    }
