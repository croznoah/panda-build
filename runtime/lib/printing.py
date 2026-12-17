"""3D-printing engineering: print-aware material models, printability checks and
strength-aware print orientation. Units: mm, N, MPa, g.

    import printing
    printing.check("bracket")                         # overhangs, supports, thin walls, time, cost
    printing.orient("bracket", study=study)           # rank orientations by supports and layer stress
    study["print"] = dict(build="auto", infill=30, pattern="gyroid", walls=3)

The FDM model is an engineering estimate. Shell (walls and top/bottom skins) is
solid filament; the core is infill with Gibson-Ashby style scaling; layers are
weaker and slightly softer across the build direction. Calibrate with printed
coupons (study["print"]["calibration"]) before relying on a load rating.
"""
import json
from pathlib import Path

import numpy as np

# interlayer: tensile strength across layers / along layers. ez: modulus across / along.
# Typical published ranges for well-tuned FDM, not supplier guarantees.
FDM = {
    "PLA": dict(interlayer=0.60, ez=0.90, price=22, flow=12),
    "PETG": dict(interlayer=0.70, ez=0.90, price=24, flow=10),
    "ABS": dict(interlayer=0.55, ez=0.88, price=24, flow=11),
    "ASA": dict(interlayer=0.55, ez=0.88, price=28, flow=11),
    "PA12": dict(interlayer=0.60, ez=0.85, price=60, flow=8),
    "PC": dict(interlayer=0.50, ez=0.88, price=45, flow=8),
    "TPU": dict(interlayer=0.80, ez=0.95, price=35, flow=3),
    "PLA_CF": dict(interlayer=0.45, ez=0.70, price=40, flow=10),
    "PETG_CF": dict(interlayer=0.50, ez=0.70, price=42, flow=9),
    "PA_CF": dict(interlayer=0.45, ez=0.65, price=80, flow=8),
}
# Infill core stiffness and strength fractions of solid as a function of infill fraction r.
PATTERNS = {
    "grid": (lambda r: 0.5 * r, lambda r: 0.5 * r),
    "rectilinear": (lambda r: 0.5 * r, lambda r: 0.5 * r),
    "lines": (lambda r: 0.45 * r, lambda r: 0.45 * r),
    "triangles": (lambda r: 0.6 * r, lambda r: 0.55 * r),
    "cubic": (lambda r: 0.55 * r, lambda r: 0.5 * r),
    "honeycomb": (lambda r: 0.65 * r, lambda r: 0.6 * r),
    "gyroid": (lambda r: r**1.5, lambda r: 0.8 * r**1.5),
}
# Rigid rotations that put a model direction (build) up, as build123d Rot(X, Y, Z) degrees.
def _poses():
    out = {"+Z": ((0, 0, 1), (0, 0, 0)), "-Z": ((0, 0, -1), (180, 0, 0)),
           "+Y": ((0, 1, 0), (90, 0, 0)), "-Y": ((0, -1, 0), (-90, 0, 0)),
           "+X": ((1, 0, 0), (0, -90, 0)), "-X": ((-1, 0, 0), (0, 90, 0))}
    for t in (45, 135, -45, -135):
        r = np.radians(t)
        out[f"YZ{t:+d}"] = ((0, np.sin(r), np.cos(r)), (t, 0, 0))
        out[f"XZ{t:+d}"] = ((np.sin(r), 0, np.cos(r)), (0, -t, 0))
    return {k: (np.array(d, float), rot) for k, (d, rot) in out.items()}


POSES = _poses()


def _base_key(name):
    key = str(name).upper().replace("-", "_").replace(" ", "")
    return key if key in FDM else None


def build_direction(part):
    """Model-frame direction that points up on the bed, from panda.export(print_pose=...)."""
    path = Path("out/manifest.json")
    if path.exists():
        for item in json.loads(path.read_text()):
            if item.get("name") == part and item.get("print_matrix"):
                R = np.array(item["print_matrix"], float).reshape(4, 4)[:3, :3]
                return R.T @ [0, 0, 1]
    raise ValueError(f"No print pose recorded for {part}. Give build as an axis or vector.")


def _auto(value):
    return isinstance(value, str) and value.lower() == "auto"


def has_pose(part):
    try:
        build_direction(part)
        return True
    except ValueError:
        return False


def _direction(value, part):
    if _auto(value):
        # No print pose exported: the part prints as modelled (+Z up); callers flag it as assumed.
        b = build_direction(part) if has_pose(part) else np.array([0.0, 0.0, 1.0])
    elif isinstance(value, str):
        b = np.eye(3)["XYZ".index(value[-1].upper())] * (-1 if value.startswith("-") else 1)
    else:
        b = np.asarray(value, float)
    if b.shape != (3,) or not np.isfinite(b).all() or not np.linalg.norm(b):
        raise ValueError("Check the build direction.")
    return b / np.linalg.norm(b)


def frame(b):
    """Rotation whose third column is the build direction."""
    helper = np.eye(3)[np.argmin(abs(b))]
    e1 = np.cross(helper, b)
    e1 /= np.linalg.norm(e1)
    return np.column_stack([e1, np.cross(b, e1), b])


def _closest(points, tri):
    """Distance from points to triangles (paired rows), vectorized Ericson closest point."""
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    ab, ac, ap = b - a, c - a, points - a
    d1, d2 = (ab * ap).sum(-1), (ac * ap).sum(-1)
    bp = points - b
    d3, d4 = (ab * bp).sum(-1), (ac * bp).sum(-1)
    cp = points - c
    d5, d6 = (ab * cp).sum(-1), (ac * cp).sum(-1)
    va, vb, vc = d3 * d6 - d5 * d4, d5 * d2 - d1 * d6, d1 * d4 - d3 * d2
    denom = np.where(abs(va + vb + vc) > 1e-30, va + vb + vc, 1e-30)
    v, w = vb / denom, vc / denom
    q = a + ab * v[:, None] + ac * w[:, None]
    # Edge and vertex regions.
    def seg(p0, p1):
        d = p1 - p0
        t = np.clip(((points - p0) * d).sum(-1) / np.maximum((d * d).sum(-1), 1e-30), 0, 1)
        return p0 + d * t[:, None]
    outside = (va < 0) | (vb < 0) | (vc < 0)
    if outside.any():
        cands = np.stack([seg(a, b), seg(b, c), seg(c, a)])
        dist = np.linalg.norm(cands - points, axis=-1)
        q = np.where(outside[:, None], cands[dist.argmin(0), np.arange(len(points))], q)
    return np.linalg.norm(points - q, axis=-1)


def surface_distance(points, tris, k=12):
    """Approximate distance to a triangle soup using the k triangles with nearest centroids."""
    from scipy.spatial import cKDTree
    if not len(tris):
        return np.full(len(points), np.inf)
    import native
    k = min(k, len(tris))
    _, idx = cKDTree(tris.mean(axis=1)).query(points, k=k, workers=native.THREADS)
    idx = idx.reshape(len(points), k)
    # The same distances from Rust, without the (points * k, 3, 3) temporaries.
    fast = native.closest_min(points, tris, idx)
    if fast is not None:
        return fast
    rep = np.repeat(points, k, axis=0)
    return _closest(rep, tris[idx.ravel()]).reshape(-1, k).min(axis=1)


def settings(study):
    s = dict(study["print"])
    from simulation import number
    s["infill"] = number(s.get("infill", 20), "infill %", 0, 100) / 100
    s["walls"] = int(number(s.get("walls", 3), "wall count", 0, 50))
    s["layer"] = number(s.get("layer", 0.2), "layer height mm", 0.02, 1)
    s["nozzle"] = number(s.get("nozzle", 0.4), "nozzle mm", 0.1, 2)
    s["skins"] = int(number(s.get("skins", 4), "top/bottom layers", 0, 100))
    s["pattern"] = str(s.get("pattern", "gyroid")).lower()
    if s["pattern"] not in PATTERNS:
        raise ValueError("Infill pattern must be one of " + ", ".join(PATTERNS))
    return s


def printed_model(m, study, mat, points=None):
    """points: (3, elements, quadrature) global coordinates; element centroids if omitted."""
    """Per-element anisotropic stiffness, density and strengths for an FDM part."""
    import skfem as fe
    from skfem.helpers import ddot, sym_grad
    s = settings(study)
    key = _base_key(study["material"]) if isinstance(study["material"], str) else None
    cal = dict(study["print"].get("calibration") or {})
    if not key and not cal:
        raise ValueError("Use an FDM material key or supply calibration with interlayer and ez from coupons.")
    data = dict(FDM.get(key, {}), **{k: cal[k] for k in ("interlayer", "ez") if k in cal})
    E = float(cal["E"]) * mat.get("creepFactor", 1) if "E" in cal else mat["E"]
    X = float(cal["strength"]) * mat.get("ruptureFactor", 1) if "strength" in cal else mat["strength"]
    nu = mat["nu"]
    Z = X * data["interlayer"]
    build = study["print"].get("build", "auto")
    b = _direction(build, study["part"])
    if _auto(build) and not has_pose(study["part"]):
        study["print"] = dict(study["print"], buildAssumed=True)
    R = frame(b)
    # Shell versus infill at each integration point, blended over half an element.
    corners = m.p[m.t]
    vol = abs(np.einsum("ij,ij->i", np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]),
                        corners[:, 3] - corners[:, 0])) / 6
    h = (6 * np.sqrt(2) * vol) ** (1 / 3)
    pts = corners.mean(axis=1)[:, :, None] if points is None else np.asarray(points)
    shape = pts.shape[1:]
    flat_pts = pts.reshape(3, -1).T
    tris = m.p[np.concatenate(list(m.tri.values()))]
    normal = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-30)[:, None]
    flat = abs(normal @ b) > 0.7
    wall = s["walls"] * 1.125 * s["nozzle"]
    skin = s["skins"] * s["layer"]
    width = np.broadcast_to((h / 2)[:, None], shape).ravel()
    def solid_fraction(t, d):
        return np.clip((t + width / 2 - d) / width, 0, 1) if t > 0 else np.zeros_like(d)
    f = np.maximum(solid_fraction(wall, surface_distance(flat_pts, tris[~flat])),
                   solid_fraction(skin, surface_distance(flat_pts, tris[flat]))).reshape(shape)
    estiff, estrength = PATTERNS[s["pattern"]]
    r = s["infill"]
    stiff = f + (1 - f) * estiff(r)
    # Stress and strength by phase: wall/skin points carry solid filament stress from the strain.
    phase = f >= 0.5
    phase_stiff = np.where(phase, 1.0, estiff(r))
    strong = np.where(phase, 1.0, estrength(r))
    fill = (f + (1 - f) * r).mean(axis=1)
    if stiff.min() <= 0:
        raise ValueError("0% infill with no shell over part of the volume. Add walls or infill.")
    # Transversely isotropic compliance, axis 3 = build direction. Voigt order xx,yy,zz,xy,yz,xz.
    E3 = data["ez"] * E
    S = np.zeros((6, 6))
    S[0, 0] = S[1, 1] = 1 / E
    S[2, 2] = 1 / E3
    S[0, 1] = S[1, 0] = -nu / E
    S[0, 2] = S[2, 0] = S[1, 2] = S[2, 1] = -nu / E
    S[3, 3] = 2 * (1 + nu) / E
    S[4, 4] = S[5, 5] = 2 * (1 + nu) / E3
    C = np.linalg.inv(S)
    scale = stiff

    def local(e):
        el = np.einsum("ai,ab...,bj->ij...", R, e, R)
        strain = np.array([el[0, 0], el[1, 1], el[2, 2], 2 * el[0, 1], 2 * el[1, 2], 2 * el[0, 2]])
        x, y, z, xy, yz, xz = np.einsum("ij,j...->i...", C, strain) * scale
        return np.array([[x, xy, xz], [xy, y, yz], [xz, yz, z]])

    def stress(e):
        return np.einsum("ia,ab...,jb->ij...", R, local(e), R)

    def display(e):
        """Phase stress: solid filament in walls and skins, homogenized infill in the core."""
        return np.einsum("ia,ab...,jb->ij...", R, local(e) / scale * phase_stiff, R)

    @fe.BilinearForm
    def law(u, v, w):
        return ddot(stress(sym_grad(u)), sym_grad(v))

    def ratio(sig):
        """Interlayer-aware strength ratio at integration points (global stress in)."""
        sl = np.einsum("ai,ab...,bj->ij...", R, sig, R)
        x, y, z = sl[0, 0], sl[1, 1], sl[2, 2]
        # Compression across layers does not peel them apart, but it still loads the plastic itself:
        # it joins the von Mises term against the filament strength (tension across goes to "across").
        zc = np.minimum(z, 0)
        plane = (x * x + y * y + zc * zc - x * y - y * zc - x * zc + 3 * sl[0, 1] ** 2) / (X * strong) ** 2
        across = (np.maximum(z, 0) ** 2 + sl[1, 2] ** 2 + sl[0, 2] ** 2) / (Z * strong) ** 2
        return 1 / np.sqrt(np.maximum(plane + across, 1e-300)), across > plane

    m.checks["print"] = dict(build=b.round(6).tolist(), shellFraction=float((f.mean(axis=1) * vol).sum() / vol.sum()),
                             infill=r, pattern=s["pattern"], interlayerMPa=Z, alongMPa=X, ez=data["ez"],
                             calibrated=bool(cal), minElementMM=float(h.min()), wallMM=wall, skinMM=skin,
                             walls=s["walls"], skins=s["skins"], layer=s["layer"], nozzle=s["nozzle"],
                             source=study["print"].get("source", "assumed"), auto=bool(study["print"].get("auto")),
                             buildAssumed=bool(study["print"].get("buildAssumed")))
    prepared = {}

    def step(kernel, u, ratio_min, layered_at, vm_peak):
        """display + ratio + von Mises for a drop-test step in one Rust pass (native.printed_step).
        Updates the three arrays in place; False when numpy must do it instead."""
        import native
        if prepared.get("kernel") is not kernel:
            # Contiguous once per run, not per step (kernel.G is a strided view, 20 MB on a fine mesh).
            shape = ratio_min.shape
            prepared.update(kernel=kernel, dofs=np.ascontiguousarray(kernel.dofs, dtype=np.int64),
                            G=np.ascontiguousarray(kernel.G, dtype=np.float64),
                            arrays=[np.ascontiguousarray(np.broadcast_to(a, shape), dtype=np.float64)
                                    for a in (scale, phase_stiff, strong)])
        p = prepared
        return native.printed_step(u, p["dofs"], p["G"], R, C, *p["arrays"], X, Z, ratio_min, layered_at, vm_peak)

    return dict(law=law, stress=stress, display=display, fill=fill, ratio=ratio, strong=strong, step=step)


# ---------------------------------------------------------------------------
# Printability
# ---------------------------------------------------------------------------

_CACHE = {}


def _mesh(part):
    """Analysis tessellation from the STEP (coarse enough for fast ray queries)."""
    import trimesh
    from build123d import import_step
    from simulation import part_file, fingerprint
    key = (part, fingerprint(part))
    if key not in _CACHE:
        shape = import_step(str(part_file(part)))
        bb = shape.bounding_box()
        verts, faces = shape.tessellate(max(0.01, 0.002 * bb.diagonal), 0.35)
        mesh = trimesh.Trimesh([tuple(v) for v in verts], faces, process=True)
        if mesh.volume < 0:
            mesh.invert()
        _CACHE.clear()
        _CACHE[key] = dict(mesh=mesh)
    return _CACHE[key]


def _rays(origins, dirs, tris, chunk=400000):
    """First positive hit distance and triangle for each ray (Moller-Trumbore)."""
    import native
    fast = native.rays_first_hit(origins, dirs, tris)  # the same, through a bounding volume hierarchy
    if fast is not None:
        return fast
    v0, e1, e2 = tris[:, 0], tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]
    best = np.full(len(origins), np.inf)
    which = np.full(len(origins), -1)
    step = max(1, chunk // max(len(tris), 1))
    for i in range(0, len(origins), step):
        o, d = origins[i:i + step, None], dirs[i:i + step, None]
        p = np.cross(d, e2)
        det = (e1 * p).sum(-1)
        ok = abs(det) > 1e-12
        inv = np.where(ok, 1 / np.where(ok, det, 1), 0)
        tv = o - v0
        u = (tv * p).sum(-1) * inv
        q = np.cross(tv, e1)
        v = (d * q).sum(-1) * inv
        t = (e2 * q).sum(-1) * inv
        t = np.where(ok & (u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6), t, np.inf)
        which[i:i + step] = t.argmin(axis=1)
        best[i:i + step] = t.min(axis=1)
    which[~np.isfinite(best)] = -1
    return best, which


def _sample(tris, area, count, rng):
    pick = rng.choice(len(tris), size=count, p=area / area.sum())
    uv = rng.random((count, 2))
    uv = np.where(uv.sum(1, keepdims=True) > 1, 1 - uv, uv)
    t = tris[pick]
    return pick, t[:, 0] + uv[:, :1] * (t[:, 1] - t[:, 0]) + uv[:, 1:] * (t[:, 2] - t[:, 0])


def thickness(part, samples=1500):
    """Wall thickness at surface samples: inward ray to an opposing face. Orientation independent."""
    data = _mesh(part)
    if "thickness" not in data:
        mesh = data["mesh"]
        tris = mesh.vertices[mesh.faces]
        n = mesh.face_normals
        rng = np.random.default_rng(0)
        pick, pts = _sample(tris, mesh.area_faces, min(samples, 4 * len(tris)), rng)
        dist, hit = _rays(pts - n[pick] * 1e-4, -n[pick], tris)
        # Ignore grazing hits on neighbouring faces at concave edges.
        opposed = (hit >= 0) & ((n[np.maximum(hit, 0)] * n[pick]).sum(1) < -0.5)
        data["thickness"] = np.where(opposed, dist, np.inf)
    return data["thickness"]


def check(part, build="auto", *, material="PETG", infill=20, walls=3, layer=0.2, nozzle=0.4,
          overhang=45, min_wall=None, bed=(256, 256, 256), price_per_kg=None, samples=1500):
    """Printability report for one part in one build direction."""
    mesh = _mesh(part)["mesh"]
    b = _direction(build, part)
    R = frame(b)
    V = mesh.vertices @ R  # local coordinates, z up
    tris = V[mesh.faces]
    z0 = V[:, 2].min()
    n = mesh.face_normals @ R
    area = mesh.area_faces
    center = tris.mean(axis=1)
    on_bed = (n[:, 2] < -0.99) & (abs(center[:, 2] - z0) < layer / 2)
    limit = -np.sin(np.radians(90 - overhang))
    down = (n[:, 2] < limit) & ~on_bed
    # Support height: drop from sampled overhang points to the part below or the bed.
    support = 0.0
    if down.any():
        rng = np.random.default_rng(1)
        proj = area[down] * abs(n[down, 2])
        count = min(samples, 4 * int(down.sum()))
        idx, pts = _sample(tris[down], proj, count, rng)
        below, _ = _rays(pts - [0, 0, 1e-4], np.tile([0, 0, -1.0], (count, 1)), tris)
        support = float(proj.sum() * np.minimum(below, pts[:, 2] - z0).mean())
    thick = thickness(part, samples)
    finite = np.isfinite(thick)
    min_wall = min_wall or 2 * 1.125 * nozzle
    size = np.ptp(V, axis=0)
    key = _base_key(material) or "PETG"
    from standards import material as _material
    density = _material(material).density
    volume = abs(mesh.volume)
    shell = min(volume, mesh.area * walls * 1.125 * nozzle)
    used = shell + (volume - shell) * infill / 100 + support * 0.15
    grams = used / 1000 * density
    price = price_per_kg if price_per_kg is not None else FDM[key]["price"]
    hours = used / FDM[key]["flow"] / 3600 * 1.6 + size[2] / layer * 2 / 3600
    issues = []
    if (size > np.asarray(bed)).any():
        issues.append(f"Exceeds the {bed[0]}x{bed[1]}x{bed[2]} mm build volume.")
    if area[on_bed].sum() < 0.02 * area.sum() and area[on_bed].sum() < 100:
        issues.append("Small bed contact. Add a flat base, brim or choose another orientation.")
    thin = finite & (thick < min_wall)
    if thin.any():
        issues.append(f"{100 * thin.mean():.1f}% of the surface is thinner than {min_wall:.2f} mm.")
    if support > 0.15 * volume:
        issues.append("Heavy supports. Consider reorienting or adding chamfers.")
    return dict(part=part, build=b.round(6).tolist(), heightMM=float(size[2]), footprintMM=size[:2].round(2).tolist(),
                bedContactMM2=float(area[on_bed].sum()), overhangMM2=float(area[down].sum()),
                supportMM3=support, minWallMM=float(thick[finite].min()) if finite.any() else None,
                thinFraction=float(thin.mean()), grams=float(grams), hours=float(hours),
                cost=float(grams / 1000 * price), issues=issues)


def orient(part, study=None, *, candidates=None, weights=(1.0, 1.0, 0.3, 1.0), minimum_ratio=None, **check_args):
    """weights: supports, strength, height, bed contact."""
    """Rank build directions by supports, height, bed contact and (with a Static study) layer strength.
    One isotropic solve is re-evaluated for each direction, excluding elements at supports.
    With study["print"], strengthRatio includes walls and infill (stiffness from the given build).
    Confirm the chosen direction with a full print-aware study."""
    import simulation as sim
    names = candidates or list(POSES)
    strength = {}
    if study:
        # One solve (print-aware when study["print"] is given), re-checked for every layer direction.
        st = {k: v for k, v in study.items() if k not in ("verify", "adaptive")}
        m = sim.Mesh(study.get("parts", study["part"]), st.get("mesh", "Balanced"))
        mat = sim.material(st)
        m.printed = None
        sim.mechanics(m, st, mat)
        keep = ~m.near_fixture if (~m.near_fixture).any() else np.ones(m.near_fixture.shape, bool)
        sig = m.stress[:, :, keep]
        if m.printed:
            X, Z = m.checks["print"]["alongMPa"], m.checks["print"]["interlayerMPa"]
            strong = m.printed["strong"][keep]
        else:
            X = mat["strength"]
            key = _base_key(st["material"]) if isinstance(st["material"], str) else None
            Z = X * FDM.get(key, dict(interlayer=0.5))["interlayer"]
            strong = 1.0
        for name in names:
            R = frame(POSES[name][0])
            sl = np.einsum("ai,ab...,bj->ij...", R, sig, R)
            x, y, z = sl[0, 0], sl[1, 1], sl[2, 2]
            fi = ((x * x + y * y - x * y + 3 * sl[0, 1] ** 2) / (X * strong) ** 2
                  + (np.maximum(z, 0) ** 2 + sl[1, 2] ** 2 + sl[0, 2] ** 2) / (Z * strong) ** 2)
            strength[name] = float(1 / np.sqrt(fi.max()))
    rows = []
    for name in names:
        c = check(part, POSES[name][0], **check_args)
        c.update(name=name, rot=list(POSES[name][1]), strengthRatio=strength.get(name))
        rows.append(c)
    supp = max(max(r["supportMM3"] for r in rows), 1e-9)
    tall = max(r["heightMM"] for r in rows)
    best_strength = max(strength.values()) if strength else None
    bed = max(max(r["bedContactMM2"] for r in rows), 1e-9)
    for r in rows:
        score = (weights[0] * r["supportMM3"] / supp + weights[2] * r["heightMM"] / tall
                 + weights[3] * (1 - r["bedContactMM2"] / bed))
        if best_strength:
            score += weights[1] * (best_strength / r["strengthRatio"] - 1)
            if minimum_ratio and r["strengthRatio"] < minimum_ratio:
                score += 10  # fails the user's requirement: rank below every passing direction
                r["issues"] = [*r["issues"], f"Strength ratio {r['strengthRatio']:.2f} below {minimum_ratio}."]
        r["score"] = float(score)
    rows.sort(key=lambda r: r["score"])
    out = dict(part=part, ranked=rows, best=rows[0]["name"],
               print_pose=f"Rot({', '.join(f'{v:g}' for v in rows[0]['rot'])})")
    Path("simulation").mkdir(exist_ok=True)
    sim.atomic(Path("simulation/orientation.json"), json.dumps(out, allow_nan=False, default=float).encode())
    return out


def cost_model(material="PETG", *, price_per_kg=None, machine_per_hour=0.0, infill=None):
    """cost(params, mass_g) for design_search: filament at a price per kg plus optional machine time."""
    key = _base_key(material) or "PETG"
    price = FDM[key]["price"] if price_per_kg is None else price_per_kg

    def cost(params, mass_g):
        from standards import material as _material
        hours = mass_g / _material(material).density / FDM[key]["flow"] / 3.6 * 1.6
        return mass_g / 1000 * price + hours * machine_per_hour
    return cost


# ---------------------------------------------------------------------------
# Creep (sustained load) and creep rupture
# ---------------------------------------------------------------------------
# Findley power law E(t) = E / (1 + c * t_h**n), n ~ 0.2, c set so E(1000 h)/E matches typical
# room-temperature apparent-modulus data at moderate stress. Rupture strength falls with
# log time: S(t) = S * (1 - b * log10(1 + t_h)). limit: highest service temperature, deg C.
# Typical values for screening; measured creep data replaces them through calibration.
CREEP = {
    "PLA": dict(c=0.206, n=0.2, b=0.12, limit=50),
    "PETG": dict(c=0.206, n=0.2, b=0.10, limit=65),
    "ABS": dict(c=0.168, n=0.2, b=0.10, limit=85),
    "ASA": dict(c=0.168, n=0.2, b=0.10, limit=85),
    "PC": dict(c=0.084, n=0.2, b=0.08, limit=115),
    "PA12": dict(c=0.307, n=0.2, b=0.09, limit=90),
    "PA12_SLS": dict(c=0.307, n=0.2, b=0.09, limit=90),
    "TPU": dict(c=0.466, n=0.2, b=0.10, limit=60),
    "PLA_CF": dict(c=0.135, n=0.2, b=0.12, limit=55),
    "PETG_CF": dict(c=0.135, n=0.2, b=0.10, limit=70),
    "PA_CF": dict(c=0.168, n=0.2, b=0.09, limit=120),
    "RESIN": dict(c=0.25, n=0.2, b=0.12, limit=45),
    "RESIN_TOUGH": dict(c=0.30, n=0.2, b=0.11, limit=45),
}


def creep_factors(material, hours, temperature=23, calibration=None):
    """Return (stiffness factor, strength factor, curve(t)) for a sustained load."""
    from simulation import number
    key = str(material).upper() if isinstance(material, str) else None
    data = dict(CREEP.get(key, {}), **(calibration or {}))
    if not {"c", "n", "b", "limit"} <= set(data):
        raise ValueError("Creep needs a plastic with creep data (c, n, b, limit) or calibration from creep tests.")
    t = number(hours, "hours", 1e-3, 2e5)
    T = number(temperature, "temperature °C", -40, 300)
    if T > data["limit"]:
        raise ValueError(f"{T:g} °C is above the typical service limit ({data['limit']} °C) for this plastic. Use measured data.")
    # Creep accelerates hyperbolically as temperature approaches the service limit.
    c = data["c"] * (data["limit"] + 10 - 23) / (data["limit"] + 10 - max(T, 23))
    grow = lambda h: 1 + c * np.asarray(h, float) ** data["n"]
    # Time-temperature superposition: the same creep at 23 °C takes shift * t hours.
    shift = (c / data["c"]) ** (1 / data["n"])
    rupture = 1 - data["b"] * np.log10(1 + shift * t)
    if rupture < 0.3:
        raise ValueError("Beyond the extrapolation range of the creep-rupture line. Use measured data.")
    return 1 / float(grow(t)), float(rupture), grow


# ---------------------------------------------------------------------------
# Snap fits
# ---------------------------------------------------------------------------
# Allowable short-term strain for a one-time snap, % (Bayer/Covestro snap-fit guide style values).
SNAP_STRAIN = {"PLA": 1.5, "PETG": 3.0, "ABS": 2.5, "ASA": 2.5, "PC": 4.0, "PA12": 4.0, "PA12_SLS": 3.5,
               "TPU": 20.0, "PLA_CF": 1.0, "PETG_CF": 1.5, "PA_CF": 1.5, "RESIN": 1.5, "RESIN_TOUGH": 3.0}
FRICTION = {"PLA": 0.35, "PETG": 0.3, "ABS": 0.5, "ASA": 0.5, "PC": 0.5, "PA12": 0.3, "PA12_SLS": 0.3,
            "TPU": 0.8, "PLA_CF": 0.3, "PETG_CF": 0.3, "PA_CF": 0.25, "RESIN": 0.4, "RESIN_TOUGH": 0.4}


def snap_forces(deflection_force, lead_angle=30, return_angle=90, friction=0.4):
    """Push-on and pull-off forces from the force that deflects the arm by the undercut."""
    def mate(angle):
        t = np.tan(np.radians(angle))
        d = 1 - friction * t
        return None if d <= 1e-9 else float(deflection_force * (friction + t) / d)
    return mate(lead_angle), mate(return_angle)


def snap_allowable(material, layers="along", repeated=False):
    key = str(material).upper()
    if key not in SNAP_STRAIN:
        raise ValueError("No snap-fit strain limit for this material. Supply allowable in %.")
    allow = SNAP_STRAIN[key]
    if layers == "across":
        allow *= FDM.get(key, dict(interlayer=1))["interlayer"]
    return allow * (0.6 if repeated else 1)


def snap_fit(material, *, length, thickness, width, undercut, tip_thickness=None, lead_angle=30,
             return_angle=90, friction=None, layers="along", repeated=False, allowable=None):
    """Cantilever snap-fit hand check (rectangular arm, thickness tapering linearly to the tip).
    layers="across" when the arm bends across print layers (arm standing up in Z)."""
    from simulation import materials, number
    mat = materials()[str(material).upper()]
    L, h, b, y = (number(v, k, 1e-6) for v, k in ((length, "length"), (thickness, "thickness"), (width, "width"), (undercut, "undercut")))
    ratio = number(tip_thickness if tip_thickness is not None else h, "tip thickness", 1e-6, h) / h
    # Strain factor 1.5 for constant section, 1.09 when the tip is half the root (Bayer), interpolated.
    K = 1.5 - (1.5 - 1.09) * min(1, (1 - ratio) / 0.5)
    strain = K * h * y / L**2
    allow = (allowable if allowable is not None else snap_allowable(material, layers, repeated)) / 100
    # Deflection force P = (b h^2 / 6) * E * strain / L, using the root section.
    P = b * h**2 / 6 * mat["E"] * strain / L
    mu = FRICTION.get(str(material).upper(), 0.4) if friction is None else friction
    push, pull = snap_forces(P, lead_angle, return_angle, mu)
    notes = []
    if strain > allow:
        notes.append(f"Strain {100*strain:.2f}% exceeds the allowable {100*allow:.2f}%: lengthen the arm, thin it, taper it or reduce the undercut.")
    if pull is None:
        notes.append("Return face is self-locking: it will not release without deflecting the arm by hand.")
    if layers == "across":
        notes.append("The arm bends across layers. Print it lying flat so it bends along the layers.")
    return dict(strainPct=100 * strain, allowablePct=100 * allow, strainRatio=allow / strain,
                deflectionForceN=float(P), assemblyForceN=push, separationForceN=pull, friction=mu, notes=notes)
