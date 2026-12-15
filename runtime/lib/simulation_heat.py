"""Heat effects on printed plastics: softening at service temperature and print warping.

Warping uses the inherent-strain method: each deposited slab shrinks in the layer plane by
kappa * alpha * (T_set - T_env) as it cools, bonded to the slabs already printed and held by the bed.
After the last slab the bed lets go: the bed reactions are released against a 3-2-1 support,
which leaves the residual-stress distortion. Typical values for screening, not a process simulation.
"""

import json
from pathlib import Path

import numpy as np
from scipy import sparse
from linsolve import splu
import skfem as fe

# alpha: linear expansion 1/K. set: temperature where the polymer starts carrying stress while
# cooling (glass transition, or crystallization for semi-crystalline nylons), deg C.
# limit: highest service temperature for stressed parts (same as the creep table).
THERMAL = {
    "PLA": dict(alpha=68e-6, set=60, limit=50),
    "PETG": dict(alpha=68e-6, set=80, limit=65),
    "ABS": dict(alpha=90e-6, set=105, limit=85),
    "ASA": dict(alpha=95e-6, set=100, limit=85),
    "PC": dict(alpha=68e-6, set=147, limit=115),
    "PA12": dict(alpha=100e-6, set=145, limit=90),
    "TPU": dict(alpha=150e-6, set=60, limit=60),
    "TPU85": dict(alpha=160e-6, set=55, limit=55),
    "PLA_CF": dict(alpha=40e-6, set=60, limit=55),
    "PETG_CF": dict(alpha=40e-6, set=80, limit=70),
    "PA_CF": dict(alpha=30e-6, set=150, limit=120),
}
# Inherent-strain scale: part of the free thermal shrinkage that locks in as the bead cools on
# earlier layers. Typical calibrated values sit between 0.3 and 0.7. Measure a test print to calibrate.
KAPPA = 0.5


CALIBRATION = Path("simulation/calibration.json")


def load_calibration():
    return json.loads(CALIBRATION.read_text()) if CALIBRATION.exists() else {}


def calibrate_warp(study, measured_mm):
    """Fit the inherent-strain scale for a material from one measured test print.

    study: the PrintWarp study of the printed test part (same material, orientation, chamber).
    measured_mm: its measured bottom warp (lift of the bed face, e.g. feeler gauge under a corner
    on a flat surface). Warp is linear in kappa, so one solve fits it. Later PrintWarp studies of
    this material use the fitted value automatically. Returns the fit."""
    import simulation as sim
    from simulation import number

    measured = number(measured_mm, "measured warp mm", 1e-4, 50)
    key, _ = thermal_data(study["material"])
    probe = dict(study, warp=dict(study.get("warp") or {}, kappa=1.0))
    m = sim.Mesh(probe["part"], probe.get("mesh", "Balanced"))
    _, metrics = warp(m, probe, sim.material(probe))
    predicted = metrics["Bottom warp mm"]
    if predicted < 1e-6:
        raise ValueError("This part and orientation predict no bed lift, so it cannot calibrate warp. Print a long flat strip or plate.")
    kappa = measured / predicted
    if not 0.05 <= kappa <= 5:
        raise ValueError(f"The measurement implies kappa={kappa:.3g}, outside the plausible 0.05 to 5. Check the measurement and settings.")
    data = load_calibration()
    data[key] = dict(kappa=float(kappa), measuredMM=measured, part=study["part"], chamber=(study.get("warp") or {}).get("chamber", 23))
    CALIBRATION.parent.mkdir(exist_ok=True)
    CALIBRATION.write_text(json.dumps(data, indent=2))
    return data[key]


def thermal_data(material):
    key = str(material).upper() if isinstance(material, str) else None
    if key not in THERMAL:
        raise ValueError("Heat effects need a library FDM plastic (PLA, PETG, ABS, ASA, PC, PA12, TPU or CF grades).")
    return key, THERMAL[key]


def soften(material, temperature):
    """Stiffness and strength factors at a service temperature (short-term, relative to 23 °C).

    Smooth quadratic loss up to the service limit: about 30% stiffness and 40% strength at the limit,
    in line with typical DMA and hot tensile data for amorphous printing plastics."""
    from simulation import number

    key, data = thermal_data(material)
    T = number(temperature, "temperature °C", -40, 300)
    if T > data["limit"]:
        raise ValueError(f"{T:g} °C is above the typical service limit ({data['limit']} °C) for {key}. Choose a hotter plastic or use measured data.")
    x = max(T - 23, 0) / (data["limit"] - 23)
    return 1 - 0.3 * x**2, 1 - 0.4 * x**2


def warp(m, study, mat):
    """PrintWarp: layer-wise inherent strain on the bed, then release."""
    from simulation import number, scalar_field
    from printing import _direction, frame

    key, data = thermal_data(study["material"])
    w = dict(study.get("warp") or {})
    b = _direction(w.get("build", (study.get("print") or {}).get("build", "auto")), study["part"])
    chamber = number(w.get("chamber", 23), "chamber °C", -20, 120)
    calibration = (load_calibration().get(key) or {}) if "kappa" not in w else {}
    kappa = number(w.get("kappa", calibration.get("kappa", KAPPA)), "inherent strain scale", 0, 5)
    slabs = int(number(w.get("slabs", 12), "slabs", 1, 40))
    alpha = number(w.get("alpha", data["alpha"]), "expansion /K", 0, 1e-3)
    shrink = kappa * alpha * max(data["set"] - chamber, 0)

    mesh = fe.MeshTet(m.p.T, m.t.T)
    basis = fe.Basis(mesh, fe.ElementVector(fe.ElementTetP2()), intorder=2)
    if basis.N // 3 > 30000:
        raise ValueError("Mesh exceeds the local warp limit. Use a coarser mesh.")
    E, nu = mat["E"], mat["nu"]
    lam, mu = E * nu / ((1 + nu) * (1 - 2 * nu)), E / (2 * (1 + nu))
    xyz = basis.doflocs[:, ::3].T
    height = m.p @ b
    h0, h1 = height.min(), height.max()
    centre = m.p[m.t].mean(axis=1) @ b
    # Slab of each element: equal bands of height, the first touching the bed.
    edges = np.linspace(h0, h1, slabs + 1)
    born = np.clip(np.searchsorted(edges, centre, side="right") - 1, 0, slabs - 1)
    nqp = basis.X.shape[1]
    from fastasm import Kernel, isotropic

    kernel = Kernel(basis)
    Ciso = isotropic(lam, mu, basis.dx.shape)
    P = np.eye(3) - np.outer(b, b)
    eps_star = -shrink * P  # in-plane shrinkage, constant
    D_eps = (lam * np.trace(eps_star) * np.eye(3) + 2 * mu * eps_star)[:, :, None, None]
    P_eps = np.broadcast_to(D_eps[:, :, 0, 0], (*basis.dx.shape, 3, 3))

    # Bed: surface triangles facing down at the lowest height.
    tri = m.surface
    pts = m.p[tri]
    n = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
    area = np.linalg.norm(n, axis=1) / 2
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-30)[:, None]
    tol = max(1e-3 * (h1 - h0), 1e-6)
    on_bed = (abs(pts @ b - h0) < tol).all(axis=1) & (n @ b < -0.99)
    if not on_bed.any():
        raise ValueError("No flat face sits on the bed in this build direction. Choose another orientation.")
    corner_bed = np.unique(tri[on_bed])
    edge_map = {tuple(sorted(e)): i + len(m.p) for i, e in enumerate(mesh.edges.T)}
    mids = [edge_map[tuple(sorted((t[i], t[(i + 1) % 3])))] for t in tri[on_bed] for i in range(3)]
    bed_nodes = np.unique(np.r_[corner_bed, mids])
    bed_area = area[on_bed].sum()

    u = np.zeros(basis.N)
    strain = np.zeros((3, 3, len(m.t), nqp))
    holds = np.zeros((len(xyz), 3), bool)
    holds[bed_nodes] = True
    history = []
    for k in range(slabs):
        act = (born <= k).astype(float)
        new = (born == k).astype(float)
        if not new.any():
            continue
        K = kernel.matrix(Ciso, weight=act)
        f = kernel.vector(P_eps, weight=new)
        live = np.zeros(len(xyz), bool)
        live[np.unique(basis.element_dofs[::3, born <= k] // 3)] = True
        free = (np.repeat(live, 3) & ~holds.ravel())
        du = np.zeros(basis.N)
        Kf = K[free][:, free].tocsc()
        du[free] = splu(Kf).solve(f[free])
        u += du
        g = np.moveaxis(kernel.grad(du), (2, 3), (0, 1))
        strain += (g + g.swapaxes(0, 1)) / 2 * act[None, None, :, None]
        history.append(dict(slab=k + 1, height=float(edges[k + 1] - h0), top=float(np.abs(du.reshape(-1, 3)[:, :] @ b).max())))
    mech = strain - eps_star[:, :, None, None]
    sigma = lam * np.trace(mech)[None, None] * np.eye(3)[:, :, None, None] + 2 * mu * mech
    r = kernel.vector(np.moveaxis(sigma, (0, 1), (2, 3))).reshape(-1, 3)
    reaction = np.zeros_like(r)
    reaction[bed_nodes] = r[bed_nodes]
    # Total pull the bed must hold (integrable, mesh-converged within about 10%). Local corner peel
    # at a bonded edge is singular, so only this total is reported, as a comparison index.
    holddown = float(np.clip(reaction[bed_nodes] @ b, 0, None).sum())
    # Release: remove the bed reactions against a 3-2-1 support on the bed face.
    R = frame(b)
    local = (m.p[corner_bed] - m.p[corner_bed].mean(axis=0)) @ R
    i_a = np.argmin(local[:, 0] + local[:, 1])
    i_c = np.argmax(np.linalg.norm(local[:, :2] - local[i_a, :2], axis=1))
    line = local[i_c, :2] - local[i_a, :2]
    rel = local[:, :2] - local[i_a, :2]
    i_d = np.argmax(abs(line[0] * rel[:, 1] - line[1] * rel[:, 0]))
    a_, c_, d_ = corner_bed[[i_a, i_c, i_d]]
    K = kernel.matrix(Ciso)
    # Constrain in the build frame: express the constraint by penalty on local axes.
    pen = 1e3 * E * np.cbrt(bed_area)
    rows, cols, vals = [], [], []
    for node, axes in ((a_, (0, 1, 2)), (c_, (1, 2)), (d_, (2,))):
        for ax in axes:
            d = R[:, ax]
            for i in range(3):
                for j in range(3):
                    rows.append(3 * node + i); cols.append(3 * node + j); vals.append(pen * d[i] * d[j])
    Kr = (K + sparse.csr_matrix((vals, (rows, cols)), shape=K.shape)).tocsc()
    release = splu(Kr).solve(-reaction.ravel())
    total = (u + release).reshape(-1, 3)
    # Distortion relative to the best rigid fit (translation plus small rotation).
    X = xyz - xyz.mean(axis=0)
    # Rigid motion plus uniform in-plane shrink (slicers compensate that by scaling).
    G = np.zeros((len(X), 3, 7))
    G[:, :, :3] = np.eye(3)
    G[:, 0, 4], G[:, 0, 5] = X[:, 2], -X[:, 1]
    G[:, 1, 3], G[:, 1, 5] = -X[:, 2], X[:, 0]
    G[:, 2, 3], G[:, 2, 4] = X[:, 1], -X[:, 0]
    G[:, :, 6] = X @ P
    rigid, *_ = np.linalg.lstsq(G.reshape(-1, 7), total.ravel(), rcond=None)
    shape = total - (G @ rigid)
    # Bed-face flatness after release: lift above the best-fit plane of the bottom.
    zb = (total[corner_bed] @ b)
    A = np.column_stack([np.ones(len(local)), local[:, :2]])
    coef, *_ = np.linalg.lstsq(A, zb, rcond=None)
    dev = zb - A @ coef
    flat = float(dev.max() - dev.min())
    lift_at = m.p[corner_bed[np.argmax(dev)]]
    vm = np.sqrt(0.5 * ((sigma[0, 0] - sigma[1, 1]) ** 2 + (sigma[1, 1] - sigma[2, 2]) ** 2 + (sigma[2, 2] - sigma[0, 0]) ** 2)
                 + 3 * (sigma[0, 1] ** 2 + sigma[1, 2] ** 2 + sigma[0, 2] ** 2))
    node_vm = np.zeros(len(m.p))
    np.maximum.at(node_vm, m.t.ravel(), np.repeat(vm.max(axis=1), 4))
    if len(np.unique(born)) < min(slabs, 4):
        raise ValueError("Too few elements through the height to stack layers. Use a finer mesh.")
    motion = shape[m.boundary]
    m.interior = {"Distortion": np.linalg.norm(shape[: len(m.p)], axis=1)}
    m.checks.update(warp=dict(build=b.round(4).tolist(), shrinkPct=100 * shrink, kappa=kappa, chamber=chamber,
                              calibrated=bool(calibration), slabs=slabs, slabsUsed=int(len(np.unique(born))), scaleCompensationPct=float(-100 * rigid[6]), liftAt=lift_at.round(2).tolist(), bedAreaMM2=float(bed_area)),
                    warpHistory=history, peakAt=lift_at.tolist())
    metrics = {
        "Bottom warp mm": flat,
        "Peak distortion mm": float(np.linalg.norm(shape, axis=1).max()),
        "Residual stress MPa": float(np.percentile(vm, 99)),
        "Shrinkage %": 100 * shrink,
        "Bed hold-down N": holddown,
    }
    fields = [
        scalar_field("Warp distortion", "mm", np.linalg.norm(motion, axis=1), motion),
        scalar_field("Residual stress", "MPa", node_vm[m.boundary], motion),
    ]
    return fields, metrics
