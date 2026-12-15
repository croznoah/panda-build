"""Thin-wall shell studies: flat facet triangles (CST membrane + DKT plate + drilling stiffness).

Geometry is a midsurface: a STEP of faces with a wall thickness, or a flat plate solid whose
midsurface is found automatically. Supports go on edges (curves), loads on faces or edges.
Stresses are reported on the top and bottom skins, where bending peaks.
"""

import tempfile
from pathlib import Path

import numpy as np
from scipy import sparse
from linsolve import splu

import gmsh
from simulation import AXES, SIZES, fingerprint, number, part_file, scalar_field


class ShellMesh:
    def __init__(self, part, resolution="Balanced", refine=None):
        self.revision = fingerprint(part)
        self.checks = {}
        source = part_file(part)
        self.midsurface = None
        from build123d import import_step

        solids = import_step(str(source)).solids()
        scratch = tempfile.TemporaryDirectory()
        if solids:
            t, source = solid_midsurface(solids, scratch.name)
            self.midsurface = dict(thickness=t)
        gmsh.initialize([], readConfigFiles=False, run=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("General.NumThreads", 1)
            model = gmsh.model
            model.occ.importShapes(str(source))
            model.occ.synchronize()
            if len(model.getEntities(2)) > 1:
                # Stitch faces that meet along shared edges (folds, T-joints) so they share nodes.
                model.occ.removeAllDuplicates()
                model.occ.synchronize()
            surfaces = model.getEntities(2)
            if not surfaces:
                raise ValueError("Shell studies need surfaces: export the midsurface faces, or use a flat plate solid.")
            bounds = np.array(model.getBoundingBox(-1, -1)).reshape(2, 3)
            size = (bounds[1] - bounds[0]).max() / (2 * SIZES[resolution])
            gmsh.option.setNumber("Mesh.MeshSizeMax", size)
            gmsh.option.setNumber("Mesh.MeshSizeMin", size / 4)
            gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 24)
            if refine:
                field = model.mesh.field
                dist = field.add("Distance")
                field.setNumbers(dist, "CurvesList", list(refine))
                limit = field.add("Threshold")
                for key, value in dict(InField=dist, SizeMin=size / 3, SizeMax=size, DistMin=size / 2, DistMax=size * 3).items():
                    field.setNumber(limit, key, value)
                field.setAsBackgroundMesh(limit)
            model.mesh.generate(2)
            ids, points, _ = model.mesh.getNodes()
            remap = np.empty(int(ids.max()) + 1, int)
            remap[ids] = np.arange(len(ids))
            self.p = points.reshape(-1, 3)
            self.tri, self.faces = {}, []
            for _, tag in surfaces:
                tri = remap[model.mesh.getElementsByType(2, tag)[1]].reshape(-1, 3)
                if not len(tri):
                    continue
                self.tri[tag] = tri
                a, b, c = self.p[tri[0]]
                n = np.cross(b - a, c - a)
                self.faces.append(dict(id=tag, body=1, type=model.getType(2, tag), center=list(model.occ.getCenterOfMass(2, tag)),
                                       normal=(n / np.linalg.norm(n)).round(5).tolist(), area=model.occ.getMass(2, tag)))
            self.edges, self.lines = [], {}
            for _, tag in model.getEntities(1):
                seg = model.mesh.getElementsByType(1, tag)[1]
                if not len(seg):
                    continue
                self.lines[tag] = np.unique(remap[seg])
                self.edges.append(dict(id=tag, center=list(model.occ.getCenterOfMass(1, tag)), length=model.occ.getMass(1, tag),
                                       faces=[int(s) for s in model.getAdjacencies(1, tag)[0]]))
        finally:
            gmsh.finalize()
            scratch.cleanup()
        self.t = np.vstack(list(self.tri.values()))
        self.surface = self.t
        self.tag = np.repeat(list(self.tri), [len(v) for v in self.tri.values()])
        used = np.unique(self.t)
        if len(used) != len(self.p):
            # Drop nodes that only sit on free curves or points.
            keep = np.zeros(len(self.p), int) - 1
            keep[used] = np.arange(len(used))
            self.p = self.p[used]
            self.t = keep[self.t]
            self.tri = {k: keep[v] for k, v in self.tri.items()}
            self.lines = {k: keep[v][keep[v] >= 0] for k, v in self.lines.items()}
            self.surface = self.t
        self.boundary, self.index = np.arange(len(self.p)), self.t.ravel()
        self.bodies = [dict(id=1, part=part, center=self.p.mean(axis=0).tolist(), volume=0.0)]
        self.checks["shell"] = dict(elements=len(self.t), midsurface=self.midsurface)

    def display(self):
        return dict(revision=self.revision, bodies=self.bodies, faces=self.faces, shell=True,
                    points=self.p.round(7).ravel().tolist(), triangles=self.index.tolist(), tags=self.tag.tolist())


def solid_midsurface(solids, folder):
    """Midsurface of a constant-thickness solid (shelled box, bent sheet, plate).

    Rays from each face find the wall thickness; faces with an opposite face one thickness away
    are skin, the rest are rims and ends. One connected side of the skin is sewn and offset inward
    by half the thickness, so bends and corners stay joined. Returns (thickness, STEP path)."""
    from build123d import Axis, Compound, export_step
    from build123d.topology import Shape
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    from OCP.BRepOffset import BRepOffset_Skin
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
    from OCP.GeomAbs import GeomAbs_Intersection

    if len(solids) != 1:
        raise ValueError("Automatic midsurfaces need one thin-walled solid. Export midsurface faces instead.")
    solid = solids[0]
    faces = solid.faces()
    depth = []
    for f in faces:
        c = f.center()
        n = f.normal_at(c)
        hits = [(p - c).length for p, _ in solid.find_intersection_points(Axis(c - n * 1e-4, -n))]
        hits = [h for h in hits if h > 1e-3]
        depth.append(min(hits) if hits else np.inf)
    depth, area = np.array(depth), np.array([f.area for f in faces])
    finite = np.isfinite(depth)
    if not finite.any():
        raise ValueError("Could not measure a wall thickness. Export midsurface faces for a shell study.")
    order = np.argsort(depth[finite])
    cumulative = np.cumsum(area[finite][order])
    t = float(depth[finite][order][np.searchsorted(cumulative, cumulative[-1] / 2)])  # area-weighted median
    skin = finite & (np.abs(depth - t) < 0.15 * t)
    other = ~skin & (area > 0.05 * area.sum())
    span = max(solid.bounding_box().size.X, solid.bounding_box().size.Y, solid.bounding_box().size.Z)
    if t > span / 8:
        raise ValueError(f"The walls are {t:.3g} mm thick: too thick for shells. Use a solid study.")
    if other.any():
        listed = ", ".join(f"{d:.3g}" for d in sorted(set(np.round(depth[other], 2))) if np.isfinite(d))
        raise ValueError(f"Wall thickness varies ({t:.3g} mm and {listed or 'open'} mm). Export the midsurface faces with a thickness per face.")
    edges = [{hash(e) for e in f.edges()} for f in faces]
    group = -np.ones(len(faces), int)
    sides = []
    for i in np.flatnonzero(skin):
        if group[i] >= 0:
            continue
        group[i] = len(sides)
        stack, members = [i], []
        while stack:
            a = stack.pop()
            members.append(a)
            for b in np.flatnonzero(skin & (group < 0)):
                if edges[a] & edges[b]:
                    group[b] = len(sides)
                    stack.append(b)
        sides.append(members)
    side = max(sides, key=lambda g: area[g].sum())
    sew = BRepBuilderAPI_Sewing(1e-6)
    for i in side:
        sew.Add(faces[i].wrapped)
    sew.Perform()
    offset = BRepOffsetAPI_MakeOffsetShape()
    # Solid faces point away from the material: a negative offset moves into the wall.
    offset.PerformByJoin(sew.SewedShape(), -t / 2, 1e-5, BRepOffset_Skin, False, False, GeomAbs_Intersection)
    if not offset.IsDone():
        raise ValueError("Could not offset the wall to its midsurface. Export midsurface faces for a shell study.")
    mid = Shape.cast(offset.Shape()).faces()
    path = Path(folder) / "midsurface.step"
    export_step(Compound(children=mid), str(path))
    return t, str(path)


def _frames(X):
    e1 = X[:, 1] - X[:, 0]
    e1 /= np.linalg.norm(e1, axis=1)[:, None]
    e3 = np.cross(X[:, 1] - X[:, 0], X[:, 2] - X[:, 0])
    area = np.linalg.norm(e3, axis=1) / 2
    e3 /= (2 * area)[:, None]
    e2 = np.cross(e3, e1)
    return np.stack([e1, e2, e3], axis=1), area  # R maps global to local


def _dkt_B(x, y, xi, eta):
    """Batoz DKT curvature matrix (ne, 3, 9) at (xi, eta). DOFs per node: w, theta_x, theta_y."""
    x12, x23, x31 = x[:, 0] - x[:, 1], x[:, 1] - x[:, 2], x[:, 2] - x[:, 0]
    y12, y23, y31 = y[:, 0] - y[:, 1], y[:, 1] - y[:, 2], y[:, 2] - y[:, 0]
    L = lambda a, b: a * a + b * b
    P = {4: -6 * x23 / L(x23, y23), 5: -6 * x31 / L(x31, y31), 6: -6 * x12 / L(x12, y12)}
    t = {4: -6 * y23 / L(x23, y23), 5: -6 * y31 / L(x31, y31), 6: -6 * y12 / L(x12, y12)}
    q = {4: 3 * x23 * y23 / L(x23, y23), 5: 3 * x31 * y31 / L(x31, y31), 6: 3 * x12 * y12 / L(x12, y12)}
    r = {4: 3 * y23**2 / L(x23, y23), 5: 3 * y31**2 / L(x31, y31), 6: 3 * y12**2 / L(x12, y12)}
    a, e = 1 - 2 * xi, 1 - 2 * eta
    Hx_xi = np.stack([P[6] * a + (P[5] - P[6]) * eta, q[6] * a - (q[5] + q[6]) * eta, -4 + 6 * (xi + eta) + r[6] * a - eta * (r[5] + r[6]),
                      -P[6] * a + eta * (P[4] + P[6]), q[6] * a - eta * (q[6] - q[4]), -2 + 6 * xi + r[6] * a + eta * (r[4] - r[6]),
                      -eta * (P[5] + P[4]), eta * (q[4] - q[5]), -eta * (r[5] - r[4])], -1)
    Hy_xi = np.stack([t[6] * a + eta * (t[5] - t[6]), 1 + r[6] * a - eta * (r[5] + r[6]), -q[6] * a + eta * (q[5] + q[6]),
                      -t[6] * a + eta * (t[4] + t[6]), -1 + r[6] * a + eta * (r[4] - r[6]), -q[6] * a - eta * (q[4] - q[6]),
                      -eta * (t[4] + t[5]), eta * (r[4] - r[5]), -eta * (q[4] - q[5])], -1)
    Hx_eta = np.stack([-P[5] * e - xi * (P[6] - P[5]), q[5] * e - xi * (q[5] + q[6]), -4 + 6 * (xi + eta) + r[5] * e - xi * (r[5] + r[6]),
                       xi * (P[4] + P[6]), xi * (q[4] - q[6]), -xi * (r[6] - r[4]),
                       P[5] * e - xi * (P[4] + P[5]), q[5] * e + xi * (q[4] - q[5]), -2 + 6 * eta + r[5] * e + xi * (r[4] - r[5])], -1)
    Hy_eta = np.stack([-t[5] * e - xi * (t[6] - t[5]), 1 + r[5] * e - xi * (r[5] + r[6]), -q[5] * e + xi * (q[5] + q[6]),
                       xi * (t[4] + t[6]), xi * (r[4] - r[6]), -xi * (q[4] - q[6]),
                       t[5] * e - xi * (t[4] + t[5]), -1 + r[5] * e + xi * (r[4] - r[5]), -q[5] * e - xi * (q[4] - q[5])], -1)
    A2 = (x31 * y12 - x12 * y31)[:, None]
    B = np.stack([y31[:, None] * Hx_xi + y12[:, None] * Hx_eta,
                  -x31[:, None] * Hy_xi - x12[:, None] * Hy_eta,
                  -x31[:, None] * Hx_xi - x12[:, None] * Hx_eta + y31[:, None] * Hy_xi + y12[:, None] * Hy_eta], 1)
    return B / A2[:, :, None]


def _cst_B(x, y, area):
    b = np.stack([y[:, 1] - y[:, 2], y[:, 2] - y[:, 0], y[:, 0] - y[:, 1]], 1)
    c = np.stack([x[:, 2] - x[:, 1], x[:, 0] - x[:, 2], x[:, 1] - x[:, 0]], 1)
    B = np.zeros((len(x), 3, 6))
    B[:, 0, 0::2], B[:, 1, 1::2], B[:, 2, 0::2], B[:, 2, 1::2] = b, c, c, b
    return B / (2 * area)[:, None, None]


def _allman(x, y, area, Dm):
    """Allman membrane with drilling rotations: LST stiffness with midside motion from corner rotations.

    Returns (ne, 9, 9) over per-node (u, v, theta_z) and the LST B at the centroid for stresses."""
    ne = len(x)
    b = np.stack([y[:, 1] - y[:, 2], y[:, 2] - y[:, 0], y[:, 0] - y[:, 1]], 1) / (2 * area)[:, None]
    c = np.stack([x[:, 2] - x[:, 1], x[:, 0] - x[:, 2], x[:, 1] - x[:, 0]], 1) / (2 * area)[:, None]
    edges = ((0, 1), (1, 2), (2, 0))

    def lst_B(L):
        dNx, dNy = np.zeros((ne, 6)), np.zeros((ne, 6))
        for i in range(3):
            dNx[:, i], dNy[:, i] = (4 * L[i] - 1) * b[:, i], (4 * L[i] - 1) * c[:, i]
        for k, (i, j) in enumerate(edges):
            dNx[:, 3 + k] = 4 * (L[i] * b[:, j] + L[j] * b[:, i])
            dNy[:, 3 + k] = 4 * (L[i] * c[:, j] + L[j] * c[:, i])
        B = np.zeros((ne, 3, 12))
        B[:, 0, 0::2], B[:, 1, 1::2], B[:, 2, 0::2], B[:, 2, 1::2] = dNx, dNy, dNy, dNx
        return B

    # Corner (u, v, theta) -> LST nodal (u, v) for 6 nodes.
    T = np.zeros((ne, 12, 9))
    for i in range(3):
        T[:, 2 * i, 3 * i] = T[:, 2 * i + 1, 3 * i + 1] = 1
    for k, (i, j) in enumerate(edges):
        r = 2 * (3 + k)
        for n in (i, j):
            T[:, r, 3 * n] = T[:, r + 1, 3 * n + 1] = 0.5
        dy, dx = y[:, j] - y[:, i], x[:, i] - x[:, j]
        T[:, r, 3 * j + 2], T[:, r, 3 * i + 2] = dy / 8, -dy / 8
        T[:, r + 1, 3 * j + 2], T[:, r + 1, 3 * i + 2] = dx / 8, -dx / 8
    K = np.zeros((ne, 12, 12))
    for L in ((0.5, 0.5, 0), (0, 0.5, 0.5), (0.5, 0, 0.5)):
        B = lst_B(L)
        K += np.einsum("eki,ekl,elj->eij", B, Dm, B) * (area / 3)[:, None, None]
    K = np.einsum("eki,ekl,elj->eij", T, K, T)
    # Uniform corner rotation is a zero-energy mode: weakly tie the mean rotation to the
    # element's rigid in-plane rotation (dv/dx - du/dy)/2.
    g = np.zeros((ne, 9))
    g[:, 2::3] = 1 / 3
    g[:, 0::3] = 0.5 * c
    g[:, 1::3] = -0.5 * b
    K += (1e-2 * Dm[:, 2, 2] * area)[:, None, None] * np.einsum("ei,ej->eij", g, g)
    return K, np.einsum("eij,ejk->eik", lst_B((1 / 3, 1 / 3, 1 / 3)), T)


def _thickness(m, study):
    t = study.get("thickness", (m.midsurface or {}).get("thickness"))
    if t is None:
        raise ValueError("Give the wall thickness in mm (thickness=1.2, or a dict of face id to thickness).")
    if isinstance(t, dict):
        values = {int(k): number(v, "thickness mm", 1e-3) for k, v in t.items()}
        if set(values) != set(m.tri):
            raise ValueError("Give one thickness for each shell face.")
        return np.array([values[int(tag)] for tag in m.tag], float)
    return np.full(len(m.t), number(t, "thickness mm", 1e-3))


GAUSS = ((0.5, 0.0), (0.5, 0.5), (0.0, 0.5))  # edge midpoints, weight 1/3 of the area each


# Unidirectional and woven plies (typical datasheet values, MPa). Xt/Xc along fibres, Yt/Yc across,
# S in-plane shear. Continuous-fibre printing (Markforged-style) sits near the onyx/CF values.
PLIES = {
    "CF_UD": dict(E1=135000, E2=10000, G12=5000, nu12=0.30, Xt=1500, Xc=1200, Yt=50, Yc=250, S=70, density=1.55),
    "GF_UD": dict(E1=39000, E2=8600, G12=3800, nu12=0.28, Xt=1080, Xc=620, Yt=39, Yc=128, S=89, density=2.0),
    "CF_WOVEN": dict(E1=70000, E2=70000, G12=5000, nu12=0.10, Xt=600, Xc=570, Yt=600, Yc=570, S=90, density=1.6),
    "CF_PRINTED": dict(E1=54000, E2=4000, G12=2000, nu12=0.30, Xt=700, Xc=320, Yt=25, Yc=90, S=40, density=1.4),
    "GF_PRINTED": dict(E1=21000, E2=3000, G12=1500, nu12=0.30, Xt=590, Xc=140, Yt=20, Yc=80, S=35, density=1.5),
    # Sandwich cores. G13/G23 transverse shear moduli, S13/S23 transverse shear strengths.
    "FOAM_PVC": dict(E1=95, E2=95, G12=27, nu12=0.32, Xt=2.5, Xc=1.4, Yt=2.5, Yc=1.4, S=1.15, G13=27, G23=27, S13=1.15, S23=1.15,
                     density=0.08, core=True),
    "HONEYCOMB": dict(E1=1, E2=1, G12=0.5, nu12=0.3, Xt=1, Xc=1, Yt=1, Yc=1, S=0.5, G13=40, G23=25, S13=1.2, S23=0.7,
                      density=0.048, core=True),
}
# Interlaminar shear strength (ILSS, MPa) per ply family: the delamination check. Printed continuous
# fibre bonds between layers far more weakly than autoclaved prepreg.
ILSS = {"CF_UD": 90, "GF_UD": 70, "CF_WOVEN": 60, "CF_PRINTED": 25, "GF_PRINTED": 20}


def _ply(spec, mat):
    """Ply card from a library key, a custom dict (E1, E2, G12, nu12, strengths) or an isotropic material."""
    from simulation import materials

    name = spec.get("material")
    card = spec.get("card")
    if card is None and isinstance(name, str) and name.upper() in PLIES:
        card = PLIES[name.upper()]
    if card is None:
        iso = materials().get(str(name).upper()) if name is not None else mat
        if iso is None:
            raise ValueError(f"Unknown ply material {name}. Use {', '.join(PLIES)}, a plastic, or card=dict(E1=..., E2=..., G12=..., nu12=...).")
        E, G, st, rho = iso["E"], iso["E"] / (2 * (1 + iso["nu"])), iso["strength"], iso["density"]
        infill = spec.get("infill")
        if infill is not None:
            # Printed infill as a core (gyroid-like, bending dominated, Gibson-Ashby): stiffness
            # scales with fill squared, strength with fill^1.5. An estimate: test for critical parts.
            f = number(infill, "core infill %", 1, 100) / 100
            E, G, st, rho = E * f**2, 0.375 * E * f**2, 0.3 * st * f**1.5, rho * f
        s_shear = st / np.sqrt(3)
        card = dict(E1=E, E2=E, G12=G, nu12=iso["nu"], Xt=st, Xc=st, Yt=st, Yc=st, S=s_shear, density=rho, G13=G, G23=G,
                    S13=s_shear, S23=s_shear, core=infill is not None,
                    # Between printed layers of one plastic: layer adhesion, about half the bulk shear strength.
                    ILSS=0.5 * s_shear if infill is None else s_shear)
    else:
        card = dict(card)
        key = str(name).upper() if isinstance(name, str) else ""
        card.setdefault("G13", card["G12"])
        card.setdefault("G23", card["G12"] * 0.8)
        card.setdefault("S13", card.get("S", 50))
        card.setdefault("S23", card.get("S", 50))
        card.setdefault("ILSS", ILSS.get(key, card.get("S13")))
        card.setdefault("core", False)
    if spec.get("ILSS") is not None:
        card["ILSS"] = number(spec["ILSS"], "interlaminar shear strength MPa", 1e-6)
    return card


def _Q(card):
    E1, E2, G12, nu12 = (number(card[k], k, 1e-9) for k in ("E1", "E2", "G12", "nu12"))
    nu21 = nu12 * E2 / E1
    d = 1 - nu12 * nu21
    return np.array([[E1 / d, nu12 * E2 / d, 0], [nu12 * E2 / d, E2 / d, 0], [0, 0, G12]])


def _rotate(Q, theta):
    """Q-bar for plies at angle theta (ne,) from the element x axis (engineering shear strain)."""
    c, s = np.cos(theta), np.sin(theta)
    T = np.zeros((len(theta), 3, 3))  # stress transformation to ply axes
    T[:, 0] = np.stack([c * c, s * s, 2 * s * c], 1)
    T[:, 1] = np.stack([s * s, c * c, -2 * s * c], 1)
    T[:, 2] = np.stack([-s * c, s * c, c * c - s * s], 1)
    Rm = np.diag([1, 1, 2.0])
    Te = Rm @ T @ np.linalg.inv(Rm)  # strain transformation (engineering shear)
    # sigma_global = T^-1 sigma_ply, sigma_ply = Q Te eps_global.
    return np.einsum("eik,kl,elj->eij", np.linalg.inv(T), Q, Te), Te


def laminate(study, R, mat):
    """Per-element ABD matrices of study["layup"]: plies from bottom (-z) to top (+z).

    Angles are degrees from the reference direction (layup["reference"], default X) projected onto
    each element; the element normal sets +z. Returns A, B, D (ne,3,3), plies and their z bounds."""
    layup = study["layup"]
    plies = layup.get("plies") if isinstance(layup, dict) else layup
    if not plies:
        raise ValueError("Give layup=dict(plies=[dict(material=..., angle=deg, thickness=mm), ...]).")
    if isinstance(layup, dict) and layup.get("symmetric"):
        plies = list(plies) + list(reversed(plies))
    from simulation import direction

    ref = direction((layup.get("reference", "X") if isinstance(layup, dict) else "X"))
    proj = ref[None] - (R[:, 2] @ ref)[:, None] * R[:, 2]
    weak = np.linalg.norm(proj, axis=1) < 0.2
    if weak.any():  # reference along the normal: fall back to Y, then Z
        alt = np.array([0, 1.0, 0]) if abs(ref[1]) < 0.9 else np.array([0, 0, 1.0])
        proj[weak] = alt - (R[weak, 2] @ alt)[:, None] * R[weak, 2]
    phi = np.arctan2(np.einsum("ei,ei->e", proj, R[:, 1]), np.einsum("ei,ei->e", proj, R[:, 0]))
    thick = np.array([number(p_["thickness"], "ply thickness mm", 1e-4) for p_ in plies])
    z = np.concatenate([[0], np.cumsum(thick)]) - thick.sum() / 2
    ne = len(R)
    A, B, D = np.zeros((ne, 3, 3)), np.zeros((ne, 3, 3)), np.zeros((ne, 3, 3))
    data = []
    for k, spec in enumerate(plies):
        card = _ply(spec, mat)
        Qb, Te = _rotate(_Q(card), phi + np.radians(float(spec.get("angle", 0))))
        A += Qb * (z[k + 1] - z[k])
        B += Qb * (z[k + 1] ** 2 - z[k] ** 2) / 2
        D += Qb * (z[k + 1] ** 3 - z[k] ** 3) / 3
        data.append(dict(card=card, Te=Te, Qb=Qb, theta=phi + np.radians(float(spec.get("angle", 0))), z=(z[k], z[k + 1]),
                         name=str(spec.get("material", "ply")), angle=float(spec.get("angle", 0))))
    density = sum(d["card"].get("density", mat["density"]) * t_ for d, t_ in zip(data, thick)) / thick.sum()
    return A, B, D, data, thick.sum(), density


def _tsai_wu(card, sig):
    """Tsai-Wu strength ratio (load multiplier to failure) for ply stresses sig (n,3) in ply axes."""
    Xt, Xc, Yt, Yc, S = (number(card[k], k, 1e-9) for k in ("Xt", "Xc", "Yt", "Yc", "S"))
    F1, F2 = 1 / Xt - 1 / Xc, 1 / Yt - 1 / Yc
    F11, F22, F66 = 1 / (Xt * Xc), 1 / (Yt * Yc), 1 / S**2
    F12 = -0.5 * np.sqrt(F11 * F22)
    s1, s2, s6 = sig.T
    a = F11 * s1**2 + F22 * s2**2 + F66 * s6**2 + 2 * F12 * s1 * s2
    b = F1 * s1 + F2 * s2
    return np.where(a > 1e-30, (-b + np.sqrt(b * b + 4 * a)) / (2 * np.maximum(a, 1e-30)), np.where(b > 0, 1 / np.maximum(b, 1e-30), np.inf))


def _transverse_shear(m, R, x, y, area, eps, kappa, Bc, Db, plies):
    """Transverse shear through the laminate: delamination and core shear.

    Shear forces Q = div M come from the bending moments averaged to the nodes (as a global tensor,
    so curved shells work) and differentiated over each element. Through the thickness, the shear
    follows the layered-beam (Jourawski) distribution along Q: tau(z) = |Q| S(z) / D_n, with
    S(z) the first moment of the ply moduli about the modulus-weighted neutral axis. Exact for a
    homogeneous plate (1.5 Q / h at mid-plane) and for sandwiches (about Q / d in the core).
    Returns shear per interface and the peak inside every core ply, plus the shear stiffness."""
    ne = len(R)
    M = np.einsum("eij,ej->ei", Bc, eps) + np.einsum("eij,ej->ei", Db, kappa)  # Mx, My, Mxy per width
    M2 = np.zeros((ne, 3, 3))
    M2[:, 0, 0], M2[:, 1, 1], M2[:, 0, 1], M2[:, 1, 0] = M[:, 0], M[:, 1], M[:, 2], M[:, 2]
    Mg = np.einsum("eki,ekl,elj->eij", R, M2, R)
    # Patch recovery: per node, a least-squares linear fit of the element moments over the elements
    # within two rings (exact for linearly varying moments, edges included); its slope is the
    # moment gradient. Element gradients average their corners.
    nn = len(m.p)
    inc = sparse.csr_matrix((np.ones(3 * ne), (m.t.ravel(), np.repeat(np.arange(ne), 3))), shape=(nn, ne))
    patch = ((inc @ inc.T) @ inc).astype(bool).astype(float)
    C = m.p[m.t].mean(axis=1)
    P = np.c_[np.ones(ne), C]  # (ne, 4)
    normal = np.einsum("ei,ej->eij", P, P).reshape(ne, 16)
    Nm = (patch @ normal).reshape(nn, 4, 4)
    # Shells are thin and flat locally: the slope along the normal is undetermined, so regularize.
    scale = np.ptp(m.p, axis=0).max()
    Nm[:, 1:, 1:] += 1e-9 * scale**2 * Nm[:, :1, :1] * np.eye(3)
    rhs = (patch @ np.einsum("ei,ejk->eijk", P, Mg).reshape(ne, 36)).reshape(nn, 4, 9)
    coef = np.linalg.solve(Nm, rhs)  # (nn, 4, 9): value and gradient of each Mg component
    grad = coef[:, 1:, :].reshape(nn, 3, 3, 3)  # (node, d/dX, i, j)
    Ge = grad[m.t].mean(axis=1)  # (ne, d/dX, i, j)
    # Q = div M as a global vector (frame independent), then in the element's in-plane axes.
    Qg = np.einsum("eiij->ej", Ge)
    Qx, Qy = np.einsum("ej,ej->e", R[:, 0], Qg), np.einsum("ej,ej->e", R[:, 1], Qg)
    Qmag = np.hypot(Qx, Qy)
    psi = np.arctan2(Qy, Qx)
    cs, sn = np.cos(psi), np.sin(psi)
    En, Gn, z = [], [], []
    for pl in plies:
        Q = pl["Qb"]
        En.append(cs**4 * Q[:, 0, 0] + 2 * cs**2 * sn**2 * (Q[:, 0, 1] + 2 * Q[:, 2, 2]) + sn**4 * Q[:, 1, 1]
                  + 4 * cs**3 * sn * Q[:, 0, 2] + 4 * cs * sn**3 * Q[:, 1, 2])
        a_ = psi - pl["theta"]
        Gn.append(np.cos(a_) ** 2 * pl["card"]["G13"] + np.sin(a_) ** 2 * pl["card"]["G23"])
        z.append(pl["z"])
    En, Gn = np.array(En), np.array(Gn)
    z = np.array(z)  # (plies, 2)
    z0 = (En * (z[:, 1:] ** 2 - z[:, :1] ** 2) / 2).sum(0) / (En * (z[:, 1:] - z[:, :1])).sum(0)
    D = (En * ((z[:, 1:] - z0) ** 3 - (z[:, :1] - z0) ** 3) / 3).sum(0)

    def first_moment(k, zz):
        """S at height zz inside ply k (zz may be an array per element)."""
        below = sum(En[j] * ((z[j, 1] - z0) ** 2 - (z[j, 0] - z0) ** 2) / 2 for j in range(k))
        return below + En[k] * ((zz - z0) ** 2 - (z[k, 0] - z0) ** 2) / 2

    interfaces = np.array([np.abs(Qmag * first_moment(k, z[k, 1]) / D) for k in range(len(plies) - 1)]).reshape(-1, ne)
    inside = []
    compliance = np.zeros(ne)
    for k in range(len(plies)):
        zz = np.clip(z0, z[k, 0], z[k, 1])  # the shear peaks at the neutral axis if it lies in the ply
        inside.append(np.maximum.reduce([np.abs(Qmag * first_moment(k, v) / D) for v in (z[k, 0] + 0 * z0, zz, z[k, 1] + 0 * z0)]))
        for g_ in (np.linspace(0, 1, 9)[:-1] + 1 / 16):
            v = z[k, 0] + g_ * (z[k, 1] - z[k, 0])
            compliance += first_moment(k, v) ** 2 / Gn[k] * (z[k, 1] - z[k, 0]) / 8
    shear_stiffness = D**2 / np.maximum(compliance, 1e-30)  # N/mm: Q = S gamma
    return dict(Q=Qmag, interfaces=interfaces, inside=np.array(inside), D=D, S=shear_stiffness)


def solve(m, study, mat):
    """Linear static shell. Returns fields and metrics like the solid studies."""
    E, nu = mat["E"], mat["nu"]
    t = _thickness(m, study) if study.get("layup") is None else None
    X = m.p[m.t]
    R, area = _frames(X)
    local = np.einsum("eij,ekj->eki", R, X - X[:, :1])
    x, y = local[..., 0], local[..., 1]
    plane = np.array([[1, nu, 0], [nu, 1, 0], [0, 0, (1 - nu) / 2]]) * E / (1 - nu**2)
    ne = len(m.t)
    layered = study.get("layup") is not None
    if layered:
        Dm, Bc, Db, plies, total, rho_lam = laminate(study, R, mat)
        t = np.full(ne, total)
        mat = dict(mat, density=rho_lam)
    else:
        Dm = plane[None] * t[:, None, None]
        Db = plane[None] * (t**3 / 12)[:, None, None]
    K = np.zeros((ne, 18, 18))
    mem = (np.arange(3)[:, None] * 6 + [0, 1, 5]).ravel()
    Km, Bm = _allman(x, y, area, Dm)
    K[np.ix_(np.arange(ne), mem, mem)] = Km
    plate = (np.arange(3)[:, None] * 6 + [2, 3, 4]).ravel()
    Kb = np.zeros((ne, 9, 9))
    for xi, eta in GAUSS:
        Bb = _dkt_B(x, y, xi, eta)
        Kb += np.einsum("eki,ekl,elj->eij", Bb, Db, Bb) * (area / 3)[:, None, None]
    K[np.ix_(np.arange(ne), plate, plate)] += Kb
    if layered and np.abs(Bc).max() > 1e-12 * np.abs(Dm).max():
        # Membrane-bending coupling of unsymmetric layups: N = A eps + B kappa, M = B eps + D kappa.
        Kc = np.zeros((ne, 9, 9))
        for xi, eta in GAUSS:
            Kc += np.einsum("eki,ekl,elj->eij", Bm, Bc, _dkt_B(x, y, xi, eta)) * (area / 3)[:, None, None]
        K[np.ix_(np.arange(ne), mem, plate)] += Kc
        K[np.ix_(np.arange(ne), plate, mem)] += Kc.transpose(0, 2, 1)
    T6 = np.zeros((ne, 18, 18))
    for i in range(6):
        T6[:, 3 * i:3 * i + 3, 3 * i:3 * i + 3] = R
    Kg = np.einsum("eki,ekl,elj->eij", T6, K, T6)
    dofs = (6 * m.t[:, :, None] + np.arange(6)).reshape(ne, 18)
    N = 6 * len(m.p)
    A = sparse.csr_matrix((Kg.ravel(), (np.repeat(dofs, 18, axis=1).ravel(), np.tile(dofs, (1, 18)).ravel())), shape=(N, N))

    F = np.zeros((len(m.p), 6))
    fixed = np.zeros((len(m.p), 6), bool)
    density = mat["density"] * 1e-9
    for bc in study["conditions"]:
        kind = bc["kind"]
        if kind in ("fixed", "support"):
            edge = bc.get("edge")
            if edge not in m.lines:
                raise ValueError(f"Shell supports go on edges. Edge {edge} is missing: pick it from inspect_shell.")
            nodes = m.lines[edge]
            if kind == "fixed":
                fixed[nodes] = True
            else:
                for axis in bc.get("axes", "XYZ"):
                    fixed[nodes, AXES.index(axis)] = True
        elif kind == "pressure":
            tag = bc.get("face")
            if tag not in m.tri:
                raise ValueError(f"Face {tag} is missing. Pick it again.")
            sel = m.tag == tag
            # Pressure pushes against the face normal (same as solids: positive presses on the face).
            np.add.at(F[:, :3], m.t[sel].ravel(), np.repeat(-number(bc["value"], "pressure MPa") * R[sel, 2] * (area[sel] / 3)[:, None], 3, axis=0))
        elif kind == "force":
            axis = np.eye(3)[AXES.index(bc["axis"][-1])] * (-1 if bc["axis"].startswith("-") else 1)
            total = number(bc["value"], "force N")
            if bc.get("edge") is not None:
                nodes = m.lines.get(bc["edge"])
                if nodes is None:
                    raise ValueError(f"Edge {bc['edge']} is missing.")
                F[nodes, :3] += total * axis / len(nodes)
            else:
                sel = m.tag == bc.get("face")
                if not sel.any():
                    raise ValueError(f"Face {bc.get('face')} is missing.")
                share = np.zeros(len(m.p))
                np.add.at(share, m.t[sel].ravel(), np.repeat(area[sel] / 3, 3))
                F[:, :3] += total * np.outer(share / share.sum(), axis)
        elif kind == "gravity":
            g = number(bc.get("value", 9810), "gravity mm/s²") * np.eye(3)[AXES.index(bc["axis"][-1])] * (-1 if bc["axis"].startswith("-") else 1)
            np.add.at(F[:, :3], m.t.ravel(), np.repeat((density * t * area / 3)[:, None] * g, 3, axis=0))
        else:
            raise ValueError(f"Shell studies support fixed, support, pressure, force and gravity, not {kind}.")
    if not fixed.any():
        raise ValueError("Pick a supported edge to prevent rigid motion.")
    if not np.abs(F).any():
        raise ValueError("Add a nonzero force, pressure or gravity.")
    free = ~fixed.ravel()
    Af = A[free][:, free].tocsc()
    u = np.zeros(N)
    try:
        u[free] = splu(Af).solve(F.ravel()[free])
    except RuntimeError:
        raise ValueError("The shell can still move freely. Add supports.")
    if not np.isfinite(u).all() or np.linalg.norm(Af @ u[free] - F.ravel()[free]) > 1e-6 * np.linalg.norm(F):
        raise ValueError("The shell can still move freely. Add supports.")
    U = u.reshape(-1, 6)
    # Skin stresses at the element centroid.
    d = np.einsum("eij,ej->ei", T6, u[dofs])
    eps = np.einsum("eij,ej->ei", Bm, d[:, mem])
    kappa = np.einsum("eij,ej->ei", _dkt_B(x, y, np.full(ne, 1 / 3), np.full(ne, 1 / 3)), d[:, plate])
    vm = lambda s: np.sqrt(s[:, 0] ** 2 - s[:, 0] * s[:, 1] + s[:, 1] ** 2 + 3 * s[:, 2] ** 2)
    if layered:
        # Ply stresses at the top and bottom of every ply, in fibre axes; Tsai-Wu strength ratios.
        ratio = np.full(ne, np.inf)
        critical = np.zeros(ne, int)
        skin = np.zeros(ne)
        Q_all = [_Q(pl["card"]) for pl in plies]
        for k, pl in enumerate(plies):
            for zz in pl["z"]:
                strain = np.einsum("eij,ej->ei", pl["Te"], eps + zz * kappa)
                sig = strain @ Q_all[k].T
                r_k = _tsai_wu(pl["card"], sig)
                worse = r_k < ratio
                ratio[worse], critical[worse] = r_k[worse], k
                skin = np.maximum(skin, vm(sig))
        membrane = None
        shear = _transverse_shear(m, R, x, y, area, eps, kappa, Bc, Db, plies)
        # Delamination: interface shear against the weaker neighbour (a core bond: the core).
        inter_ratio = np.full(ne, np.inf)
        inter_at = np.zeros(ne, int)
        for k in range(len(plies) - 1):
            a_, b_ = plies[k]["card"], plies[k + 1]["card"]
            limit = min(a_["S13"] if a_["core"] else a_["ILSS"], b_["S13"] if b_["core"] else b_["ILSS"])
            r_k = limit / np.maximum(shear["interfaces"][k], 1e-30)
            worse = r_k < inter_ratio
            inter_ratio[worse], inter_at[worse] = r_k[worse], k
        core_ratio = np.full(ne, np.inf)
        for k, pl in enumerate(plies):
            if pl["card"]["core"]:
                core_ratio = np.minimum(core_ratio, min(pl["card"]["S13"], pl["card"]["S23"]) / np.maximum(shear["inside"][k], 1e-30))
    else:
        membrane = np.einsum("eij,ej->ei", plane[None].repeat(ne, 0), eps)
        bending = np.einsum("eij,ej->ei", plane[None].repeat(ne, 0), kappa) * (t / 2)[:, None]
        top, bottom = vm(membrane + bending), vm(membrane - bending)
        skin = np.maximum(top, bottom)
    node = np.zeros(len(m.p))
    weight = np.zeros(len(m.p))
    np.add.at(node, m.t.ravel(), np.repeat(skin * area, 3))
    np.add.at(weight, m.t.ravel(), np.repeat(area, 3))
    node /= np.maximum(weight, 1e-30)
    motion = U[:, :3]
    peak = float(skin.max())
    m.checks.update(peakAt=X[skin.argmax()].mean(axis=0).tolist(), shell=dict(m.checks["shell"], thickness=[float(t.min()), float(t.max())]))
    if membrane is not None:
        m.checks["shell"]["membraneShare"] = float(np.percentile(vm(membrane) / np.maximum(skin, 1e-30), 50))
    metrics = {
        "Peak stress MPa": peak,
        "Displacement mm": float(np.linalg.norm(motion, axis=1).max()),
        "Min strength ratio": float(mat["strength"] / max(peak, 1e-30)),
        "Mass g": float((density * t * area).sum() * 1e6),
    }
    fields = [
        scalar_field("Stress", "MPa", node, motion),
        scalar_field("Displacement", "mm", np.linalg.norm(motion, axis=1), motion),
        scalar_field("Safety factor", "×", mat["strength"] / np.maximum(node, peak * 1e-10), motion, True),
    ]
    if layered:
        # The ply failure criterion replaces the isotropic strength ratio.
        worst = int(np.argmin(ratio))
        low = np.full(len(m.p), np.inf)
        np.minimum.at(low, m.t.ravel(), np.repeat(ratio, 3))
        metrics["Min strength ratio"] = float(ratio[worst])
        pl = plies[critical[worst]]
        metrics["Critical ply"] = float(critical[worst] + 1)
        m.checks["layup"] = dict(plies=[dict(material=p_["name"], angle=p_["angle"], z=[float(v) for v in p_["z"]]) for p_ in plies],
                                 criticalPly=int(critical[worst]) + 1, criticalMaterial=pl["name"], criticalAngle=pl["angle"], criterion="Tsai-Wu")
        # Through-thickness checks.
        metrics["Peak interlaminar shear MPa"] = float(shear["interfaces"].max()) if len(plies) > 1 else 0.0
        if np.isfinite(inter_ratio).any():
            metrics["Delamination ratio"] = float(inter_ratio.min())
            m.checks["layup"]["delamination"] = dict(interface=int(inter_at[np.argmin(inter_ratio)]) + 1, ratio=float(inter_ratio.min()))
        if np.isfinite(core_ratio).any():
            metrics["Core shear ratio"] = float(core_ratio.min())
        through = np.minimum(inter_ratio, core_ratio)
        if through.min() < ratio[worst]:
            metrics["Min strength ratio"] = float(through.min())
            m.checks["layup"]["governs"] = "core shear" if core_ratio.min() <= inter_ratio.min() else "delamination"
            np.minimum.at(low, m.t.ravel(), np.repeat(through, 3))
        else:
            m.checks["layup"]["governs"] = "ply failure"
        # Shear deflection the thin-shell (Kirchhoff) solution leaves out: for a span L about
        # 3 D / (S L^2) of the bending deflection (cantilever). Large for soft cores.
        from scipy.spatial import cKDTree

        anchored = np.flatnonzero(fixed.any(axis=1))
        span = float(cKDTree(m.p[anchored]).query(m.p)[0].max()) if len(anchored) else 0.0
        loaded = shear["Q"] > 0.05 * shear["Q"].max()
        extra = 3 * float(np.average(shear["D"][loaded] / shear["S"][loaded], weights=area[loaded])) / max(span, 1e-9) ** 2
        m.checks["layup"]["shearDeflection"] = dict(span=span, ratio=extra)
        if extra > 0.02:
            metrics["Shear deflection share %"] = 100 * extra / (1 + extra)
            metrics["Displacement with core shear mm"] = metrics["Displacement mm"] * (1 + extra)
        fields[2] = scalar_field("Safety factor", "×", low, motion, True)
    return fields, metrics


def inspect_shell(part):
    m = ShellMesh(part, "Coarse")
    return dict(part=part, revision=m.revision, faces=m.faces, edges=m.edges, midsurface=m.midsurface)
