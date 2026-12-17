"""Panda's simulation API. Coordinates in mm, forces in N, stress in MPa.

inspect_part(name) lists selectable CAD faces. run(study) publishes the results.
report() exports the current run. Custom Python studies can use Mesh and publish directly.
"""

import hashlib
import json
import os
from pathlib import Path
from uuid import uuid4
import sys
import tempfile
import time

os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"
_numpy_was_loaded = "numpy" in sys.modules  # by the script, or by the warm Python (warm.py)
import gmsh
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import eigsh
from linsolve import splu
import skfem as fe
from skfem.helpers import dot
from skfem.models.elasticity import linear_elasticity, lame_parameters
from standards import MATERIALS
import sim_progress
import sim_reference


def _one_blas_thread():
    """What OPENBLAS_NUM_THREADS=1 does, for an OpenBLAS that loaded before it was set."""
    import ctypes
    import scipy

    for package in (np, scipy):
        here = Path(package.__file__).parent
        for lib in [*here.parent.glob(f"{package.__name__}.libs/*openblas*"), *here.glob(".dylibs/*openblas*")]:
            try:
                loaded = ctypes.CDLL(str(lib))
            except OSError:
                continue
            for name in ("scipy_openblas_set_num_threads64_", "scipy_openblas_set_num_threads"):
                if hasattr(loaded, name):
                    getattr(loaded, name)(1)


if _numpy_was_loaded:
    _one_blas_thread()

ROOT = Path("simulation")
AXES = "XYZ"
SIZES = {"Coarse": 9, "Balanced": 15, "Fine": 23}


PROPERTIES = {
    "AL6061": dict(
        conductivity=167,
        specificHeat=896,
        expansion=23.6e-6,
        ultimate=310,
        source="https://asia.matweb.com/search/SpecificMaterialPrint.asp?bassnum=ma6061t6",
    ),
    "SS304": dict(
        conductivity=16.2,
        specificHeat=500,
        expansion=17.2e-6,
        source="https://www.azom.com/article.aspx?articleid=965",
    ),
}


# Typical thermal conductivity W/m K of the bulk plastic (printed parts with gaps conduct less).
CONDUCTIVITY = {"PLA": 0.13, "PETG": 0.21, "ABS": 0.17, "ASA": 0.17, "PA12": 0.24, "PC": 0.20, "TPU": 0.20, "TPU85": 0.20,
                "PLA_CF": 0.20, "PETG_CF": 0.25, "PA_CF": 0.30, "RESIN": 0.20, "RESIN_TOUGH": 0.20, "PA12_SLS": 0.22, "PMMA": 0.19,
                "AL7075": 130.0, "STEEL1018": 51.9}


def materials():
    return {
        key: dict(
            name=m.name,
            E=m.E,
            strength=m.strength,
            density=m.density,
            nu=0.33 if key.startswith("AL") else 0.30 if "steel" in m.name.lower() else 0.45 if key.startswith("TPU") else 0.35,
            printed="FDM" in m.process,
            note=m.note,
            **({"conductivity": CONDUCTIVITY[key]} if key in CONDUCTIVITY else {}),
            **PROPERTIES.get(key, {}),
        )
        for key, m in MATERIALS.items()
    }


def number(value, label, minimum=-np.inf, maximum=np.inf):
    x = float(value)
    if not np.isfinite(x) or not minimum <= x <= maximum:
        raise ValueError(f"Check {label} and its units.")
    return x


def direction(axis):
    if isinstance(axis, str) and axis.lstrip("+-") in list(AXES):
        return np.eye(3)[AXES.index(axis[-1])] * (-1 if axis.startswith("-") else 1)
    a = np.asarray(axis, float)
    if a.shape != (3,) or not np.isfinite(a).all() or not np.linalg.norm(a):
        raise ValueError("Choose a nonzero XYZ direction.")
    return a / np.linalg.norm(a)


def part_file(part):
    if not part or Path(part).name != part:
        raise ValueError("Choose a part from the current model.")
    path = Path("out/step") / f"{part}.step"
    if not path.is_file():
        raise ValueError("Build the model with STEP export before simulating.")
    return path


def study_parts(study):
    parts = study.get("parts", study["part"])
    if "parts" in study and (not isinstance(parts, list) or not parts or parts[0] != study["part"]):
        raise ValueError("The first assembly member must be the primary part.")
    return parts


def fingerprint(part):
    if isinstance(part, list):
        if len(part) < 2 or len(set(part)) != len(part):
            raise ValueError("Choose distinct assembly members.")
        return hashlib.sha256(json.dumps([(name, fingerprint(name)) for name in part]).encode()).hexdigest()
    # STEP headers include the export timestamp. Only the geometry matters.
    data = part_file(part).read_bytes().split(b"DATA;", 1)[-1]
    return hashlib.sha256(data).hexdigest()


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


PRINT_KEYS = ("infill", "pattern", "walls", "skins", "layer", "nozzle")
PRINT_SOURCES = ("user", "notes", "assumed")
PRINT_TYPES = ("Static", "Modal", "Drop")


def print_profile():
    """The project's saved print settings (simulation/print.json) or None."""
    return read("print.json")


def save_print_profile(*, infill, pattern="gyroid", walls=3, skins=4, layer=0.2, nozzle=0.4, source="assumed"):
    """Save the slicer settings every print-aware study of this project uses.

    source: "user" (the user gave them), "notes" (from notes.md or the project) or "assumed".
    """
    from printing import settings

    if source not in PRINT_SOURCES:
        raise ValueError("source must be one of " + ", ".join(PRINT_SOURCES))
    profile = dict(infill=infill, pattern=pattern, walls=walls, skins=skins, layer=layer, nozzle=nozzle)
    checked = settings(dict(print=profile))
    profile = dict(profile, infill=round(checked["infill"] * 100, 3), pattern=checked["pattern"],
                   walls=checked["walls"], skins=checked["skins"], source=source)
    atomic(ROOT / "print.json", json.dumps(profile, indent=2).encode())
    return profile


def _printed_material(study):
    key = study.get("material")
    card = materials().get(key) if isinstance(key, str) else None
    return bool(card and card["printed"])


def with_print_profile(study):
    """Apply the saved print settings so every study of the project uses the same slicer settings.

    print=False keeps a solid isotropic material. A print dict is completed from the profile and,
    when no profile exists yet, saved as the profile. Without print, FDM materials in Static,
    Modal and free Drop studies get the profile automatically (auto=True).
    """
    setting = study.get("print")
    if setting is False or setting is None and "print" in study:
        return study
    profile = print_profile()
    if isinstance(setting, dict):
        if profile is None:
            # Saved only when the agent states where the settings came from (not for search variants).
            if setting.get("source") in PRINT_SOURCES:
                save_print_profile(**{k: setting[k] for k in PRINT_KEYS if k in setting}, source=setting["source"])
            return dict(study, print=dict(setting, source=setting.get("source", "assumed")))
        filled = {k: profile[k] for k in PRINT_KEYS if k in profile}
        filled.update(setting)
        differs = [k for k in PRINT_KEYS if k in setting and k in profile and setting[k] != profile[k]]
        filled["source"] = setting.get("source") or ("variant" if differs else profile.get("source", "assumed"))
        return dict(study, print=filled)
    if profile is None or not _printed_material(study) or study["type"] not in PRINT_TYPES:
        return study
    if study["type"] == "Drop" and (study.get("conditions") or study.get("yieldMPa") is not None):
        return study
    if study.get("orthotropic") or study.get("bodyMaterials") or isinstance(study.get("part"), list):
        return study
    applied = dict({k: profile[k] for k in PRINT_KEYS if k in profile}, build="auto", source=profile.get("source", "assumed"), auto=True)
    try:
        from printing import build_direction

        build_direction(study["part"])
    except Exception:
        # No print pose exported: assume it prints as modelled and flag the orientation as assumed.
        applied.update(build="+Z", buildAssumed=True)
    return dict(study, print=applied)


def save_setup(study):
    if study.get("revision") != fingerprint(study_parts(study)):
        raise ValueError("Geometry changed. Re-select the faces for this study.")
    atomic(ROOT / "study.json", json.dumps(study, allow_nan=False, indent=2).encode())


class Mesh:
    """Generate the CAD surface and volume together to retain face IDs."""

    def __init__(self, part, resolution="Balanced", volume=True, refine=None, separate=False, scale=1):
        self.revision = fingerprint(part)
        # A scale model (e.g. a 1:12 STEP of a real bench) is solved at full size: scale=12.
        zoom = float(scale)
        if not (1e-3 <= zoom <= 1e3):
            raise ValueError("Scale must be between 0.001 and 1000.")
        gmsh.initialize([], readConfigFiles=False, run=False)
        try:
            gmsh.option.setNumber("General.Terminal", 0)
            gmsh.option.setNumber("General.NumThreads", 1)
            model = gmsh.model
            owners = {}
            for name in part if isinstance(part, list) else [part]:
                for dim, tag in model.occ.importShapes(str(part_file(name))):
                    if dim == 3:
                        owners[tag] = name
            model.occ.synchronize()
            solids = model.getEntities(3)
            self.checks = {}
            names = [owners[tag] for _, tag in solids]
            if not solids:
                raise ValueError("Select a STEP solid.")
            if len(solids) > 1 and not separate:
                # Imprint common faces once so adjacent volumes share displacement DOFs.
                _, mapping = model.occ.fragment(solids[:1], solids[1:])
                model.occ.synchronize()
                if any(len(group) != 1 for group in mapping) or len(set(g[0] for g in mapping)) != len(solids):
                    raise ValueError("Bonded solids must touch without overlapping.")
                solids = [group[0] for group in mapping]
                connected = {solids[0]}
                faces = {s: set(model.getBoundary([s], oriented=False)) for s in solids}
                for _ in solids:
                    connected.update(s for s in solids if any(faces[s] & faces[t] for t in connected))
                if len(connected) != len(solids):
                    raise ValueError("Bonded assemblies require shared faces. Check gaps and part placement.")
            self.bodies = [
                dict(id=s[1], part=name, center=[c * zoom for c in model.occ.getCenterOfMass(*s)], volume=model.occ.getMass(*s) * zoom**3)
                for s, name in zip(solids, names)
            ]
            bounds = np.array(model.getBoundingBox(-1, -1)).reshape(2, 3)
            size = (bounds[1] - bounds[0]).max() / SIZES[resolution]
            for key, value in [
                ("MeshSizeMax", size),
                ("MeshSizeMin", size / (3 if volume else 12)),
                ("MeshSizeFromCurvature", 16 if volume else 48),
                ("MeshSizeExtendFromBoundary", 0),
            ]:
                gmsh.option.setNumber("Mesh." + key, value)
            if refine:
                tags = {tag for _, tag in model.getEntities(2)}
                if not set(refine).issubset(tags):
                    raise ValueError("Check local refinement face IDs.")
                field = model.mesh.field
                dist = field.add("Distance")
                field.setNumbers(dist, "FacesList", refine)
                field.setNumber(dist, "Sampling", 40)
                limit = field.add("Threshold")
                for key, value in dict(
                    InField=dist, SizeMin=size / 2.5, SizeMax=size, DistMin=size / 3, DistMax=size * 2
                ).items():
                    field.setNumber(limit, key, value)
                field.setAsBackgroundMesh(limit)
            model.mesh.generate(3 if volume else 2)
            ids, points, _ = model.mesh.getNodes()
            self.p = points.reshape(-1, 3) * zoom
            if zoom != 1:
                self.checks["scale"] = zoom
            remap = np.empty(int(ids.max()) + 1, dtype=int)
            remap[ids] = np.arange(len(ids))
            if volume:
                tets = [model.mesh.getElementsByType(4, tag) for _, tag in solids]
                self.t = remap[np.concatenate([v for _, v in tets])].reshape(-1, 4)
                self.body = np.repeat([tag for _, tag in solids], [len(i) for i, _ in tets])
                if not len(self.t) or len(self.t) > 48000:
                    raise ValueError(
                        "Volume mesh unavailable or too large. Try Coarse or simplify small features."
                    )
                self.quality = model.mesh.getElementQualities(np.concatenate([i for i, _ in tets]), "minSICN")
                if self.quality.min() <= 0:
                    raise ValueError("Inverted or degenerate tetrahedra. Refine or simplify the model.")
                self.checks.update(minQuality=self.quality.min(), poor=int(sum(self.quality < 0.1)))
            self.faces, self.tri = [], {}
            for _, tag in model.getEntities(2):
                if len(model.getAdjacencies(2, tag)[0]) != 1:
                    continue  # interior bonded interface
                tri = remap[model.mesh.getElementsByType(2, tag)[1]].reshape(-1, 3)
                if not len(tri):
                    continue
                self.tri[tag] = tri
                a, b, c = self.p[tri[0]]
                normal = np.cross(b - a, c - a)
                normal /= np.linalg.norm(normal)
                self.faces.append(
                    dict(
                        id=tag,body=int(model.getAdjacencies(2,tag)[0][0]),
                        type=model.getType(2, tag),
                        center=[c * zoom for c in model.occ.getCenterOfMass(2, tag)],
                        normal=normal.round(5).tolist(),
                        area=model.occ.getMass(2, tag) * zoom**2,
                    )
                )
        finally:
            gmsh.finalize()
        self.surface = np.vstack(list(self.tri.values()))
        self.boundary, self.index = np.unique(self.surface.flatten(), return_inverse=True)

    def display(self):
        return dict(
            revision=self.revision,
            bodies=self.bodies,
            faces=self.faces,
            points=self.p[self.boundary].round(7).flatten().tolist(),
            triangles=self.index.tolist(),
            tags=[i for i, tri in self.tri.items() for _ in tri],
        )

    def face(self, condition):
        tag = condition.get("face")
        if tag not in self.tri:
            raise ValueError(f"Face {tag} is missing. Pick it again.")
        tri = self.tri[tag]
        a, b, c = self.p[tri].transpose(1, 0, 2)
        return tri, np.cross(b - a, c - a) / 2


def calibrate_warp(study, measured_mm):
    """Fit print-warp shrinkage for a material from one measured test print (see simulation_heat)."""
    from simulation_heat import calibrate_warp as fit

    return fit(study, measured_mm)


def inspect_shell(part):
    """Faces and edges of a midsurface (or flat plate) for Shell studies. Supports go on edges."""
    from simulation_shell import inspect_shell as inspect

    return inspect(part)


def inspect_part(part, separate=False, scale=1):
    m = Mesh(part, "Coarse", False, separate=separate, scale=scale)
    return dict(part=part, revision=m.revision, bodies=m.bodies, faces=m.faces)


def _attached_mass(bc, m, nodes, weights, xyz, ndof, grams):
    """A rigid mass (a phone, motor, battery) carried by one face.

    The face moves the mass like a distributing (RBE3-style) link: the mass follows the
    least-squares rigid motion of the face nodes, so its offset centre and inertia load the
    part through forces and moments without stiffening the face. Returns (D, M6, grams):
    D maps nodal displacements to the 6 rigid motions at the mass centre (tonne, mm units).
    """
    grams = number(grams, "mass g", 1e-6)
    idx, inverse = np.unique(nodes, return_inverse=True)
    w = np.bincount(inverse.ravel(), np.repeat(weights / (3 * weights.sum()), 3))
    if len(idx) * 3 > 6000:
        raise ValueError("Attach the mass to a smaller face.")
    x = xyz[idx]
    c = w @ x
    r = x - c
    # Least-squares rigid fit of the patch: [t, theta] = (G^T W G)^-1 G^T W u.
    G = np.zeros((3 * len(idx), 6))
    for k in range(3):
        G[k::3, k] = 1
    G[0::3, 4], G[0::3, 5] = r[:, 2], -r[:, 1]
    G[1::3, 3], G[1::3, 5] = -r[:, 2], r[:, 0]
    G[2::3, 3], G[2::3, 4] = r[:, 1], -r[:, 0]
    Wd = np.repeat(w, 3)
    normal = G.T @ (Wd[:, None] * G)
    if np.linalg.cond(normal) > 1e12:
        raise ValueError("A mass needs a face with some area, not a line of nodes.")
    fit = np.linalg.solve(normal, G.T * Wd)  # 6 x patch dofs
    centre = np.asarray(bc.get("center", c), float)
    if centre.shape != (3,):
        raise ValueError("center is [x, y, z] in mm.")
    d = centre - c
    # Rigid motion at the mass centre: u_m = t + theta x d.
    H = np.eye(6)
    H[0:3, 3:6] = -np.array([[0, -d[2], d[1]], [d[2], 0, -d[0]], [-d[1], d[0], 0]])
    tonnes = grams * 1e-6
    inertia = np.zeros((3, 3))
    if bc.get("inertia") is not None:
        I = np.asarray(bc["inertia"], float) * 1e-6  # g mm^2 -> tonne mm^2
        inertia = np.diag(I) if I.shape == (3,) else I.reshape(3, 3)
    M6 = H.T @ np.block([[tonnes * np.eye(3), np.zeros((3, 3))], [np.zeros((3, 3)), inertia]]) @ H
    cols = (3 * idx[:, None] + np.arange(3)).ravel()
    D = np.zeros((6, ndof))
    D[:, cols] = fit
    # Store D at the mass centre (H applied), so gravity acts at the centre of mass.
    return sparse.csr_matrix(D), M6, float(grams)


def material(study):
    key = study["material"]
    m = materials().get(key) if isinstance(key, str) else key
    if not m:
        raise ValueError("Choose a material.")
    props = {k: number(m[k], k, 1e-10) for k in ("density", "E", "strength")}
    props.update(name=m["name"], nu=number(m["nu"], "Poisson ratio", -0.99, 0.499))
    if study.get("across") and m.get("printed"):
        props["strength"] *= 0.5
    for k in ("conductivity", "specificHeat", "expansion", "ultimate"):
        if k in m:
            props[k] = number(m[k], k, -0.01 if k == "expansion" else 1e-10)
    if m.get("source"):
        props["source"] = str(m["source"])
    return props


def scalar_field(name, unit, values, vector=None, reverse=False):
    values = np.asarray(values)
    if not np.isfinite(values).all():
        raise ValueError(f"{name} is not finite. Check supports and material.")
    field = dict(name=name, unit=unit, values=values.tolist(), reverse=reverse)
    if vector is not None:
        field["vector"] = np.asarray(vector).flatten().tolist()
    return field


def thermal(m, study):
    from simulation_physics import heat_solution

    u, metrics = heat_solution(m, study)
    return [scalar_field("Temperature", "°C", u[m.boundary])], metrics


# Working strain limits (%) for flexible prints: repeated flexing, well below elongation at break.
STRAIN_LIMITS = {"TPU": 50.0, "TPU85": 80.0, "TPE": 80.0}
# Large-stretch stiffening of printed TPU/TPE as a Yeoh c3 term, as a fraction of the shear modulus:
# the tangent stiffness is about 1.1x at 100% uniaxial strain, 2.3x at 200% and 6x at 300%.
STIFFENING = {"TPU": 0.005, "TPU85": 0.005, "TPE": 0.005}


def hyperelastic(study, mat, mu):
    """Yeoh (c2, c3) in MPa: explicit study["hyperelastic"] values, else typical values for elastomers."""
    given = study.get("hyperelastic")
    if given is not None:
        if given == "neoHookean":
            return 0.0, 0.0
        return number(given.get("c2", 0), "Yeoh c2 MPa", -mu, 1e4), number(given.get("c3", 0), "Yeoh c3 MPa", 0, 1e4)
    key = study["material"].upper() if isinstance(study["material"], str) else str(mat.get("name", "")).upper()
    return 0.0, STIFFENING.get(key, 0.0) * mu


def mechanics(m, study, mat):
    """Quadratic tetrahedra for elasticity. Linear elements for large or iterative studies."""
    mode = study["type"]
    from simulation_physics import fatigue, heat_solution, nonlinear, orthotropic
    creep = None
    if study.get("creep"):
        if mode != "Static" or study.get("bodyMaterials") or study.get("contact") or not isinstance(study["material"], str):
            raise ValueError("Creep applies to a single-material Static study with a library plastic.")
        from printing import creep_factors

        c = study["creep"]
        hot = c.get("temperature", study.get("temperature", 23))
        stiff_f, rupture_f, grow = creep_factors(study["material"], c["hours"], hot, c.get("calibration"))
        creep = dict(hours=float(c["hours"]), temperature=float(hot), stiffness=stiff_f, rupture=rupture_f, grow=grow)
        mat = dict(mat, E=mat["E"] * stiff_f, strength=mat["strength"] * rupture_f, creepFactor=stiff_f, ruptureFactor=rupture_f)

    if study.get("temperature") is not None:
        # Short-term softening at service temperature (creep adds the long-term part).
        if not isinstance(study["material"], str):
            raise ValueError("Temperature softening needs a library plastic.")
        from simulation_heat import soften

        e_f, s_f = soften(study["material"], study["temperature"])
        mat = dict(mat, E=mat["E"] * e_f, strength=mat["strength"] * s_f)
        m.checks["temperature"] = dict(celsius=float(study["temperature"]), stiffness=e_f, strength=s_f)
    quadratic = study.get("order", 2) == 2
    mesh = fe.MeshTet(m.p.T, m.t.T)
    count = len(m.p) + (mesh.edges.shape[1] if quadratic else 0)
    m.checks["solveNodes"] = count
    linear_static = mode == "Static" and not study.get("contact") and not any(c["kind"] == "stop" for c in study["conditions"])
    # Large linear static models switch to AMG-preconditioned CG automatically.
    from linsolve import DIRECT_LIMIT, ITERATIVE_ABOVE, backend

    iterative = study.get("iterative", linear_static and count > ITERATIVE_ABOVE)
    if iterative and not linear_static:
        raise ValueError("Iterative solving requires a linear static case without contact.")
    m.checks["solver"] = "AMG-CG" if iterative else "direct " + backend()
    if count > (150000 if iterative else DIRECT_LIMIT):
        raise ValueError("Mesh exceeds the local solve limit. Choose a coarser mesh or linear elements.")
    element = fe.ElementTetP2() if quadratic else fe.ElementTetP1()
    # Printed parts vary stiffness inside elements (walls versus infill): integrate more finely.
    basis = fe.Basis(mesh, fe.ElementVector(element), intorder=4 if study.get("print") else 2)
    xyz = basis.doflocs[:, ::3].T
    edge_map = {tuple(sorted(edge)): i + len(m.p) for i, edge in enumerate(mesh.edges.T)} if quadratic else {}
    volume = basis.dx.sum(axis=1)
    F = np.zeros_like(xyz)
    fixed = np.zeros_like(xyz, dtype=bool)
    pins = {}
    density = mat["density"] * 1e-9  # tonne/mm³ for N, mm, seconds
    spring = sparse.csr_matrix((basis.N, basis.N))
    stops = []
    links = []
    if study.get("bodyMaterials"):
        if mode not in ("Static", "Modal") or study.get("orthotropic"):
            raise ValueError("Per-body materials require isotropic Static or Modal.")
        cards = {int(k): material(dict(study, material=v)) for k, v in study["bodyMaterials"].items()}
        if set(cards) != set(m.body):
            raise ValueError("Provide one material for each inspected body.")
        density = np.array([cards[tag]["density"] * 1e-9 for tag in m.body])
    printed = None
    if study.get("print") and study["print"].get("auto") and len(m.bodies) > 1:
        study.pop("print")  # the saved profile only applies to single printed bodies
    if study.get("print"):
        drop_ok = mode == "Drop" and not study["conditions"] and study.get("yieldMPa") is None
        if (mode not in ("Static", "Modal") and not drop_ok) or study.get("orthotropic") or study.get("bodyMaterials") or len(m.bodies) > 1:
            raise ValueError("Print-aware materials need a single-body Static, Modal or free Drop study (no yieldMPa). Pass print=False for a solid estimate.")
        from printing import printed_model

        printed = printed_model(m, study, mat, np.asarray(basis.global_coordinates()))
        m.printed = printed
        density = mat["density"] * 1e-9 * printed["fill"]
    mass_g = (density * volume).sum() * 1e6
    if study.get("orthotropic") and mode not in ("Static", "Modal"):
        raise ValueError("Use orthotropic properties for Static or Modal.")
    enforced = np.zeros_like(xyz)
    enforced_faces = []
    attached = []  # rigid masses tied to faces: (D, M6, grams)
    for bc in study["conditions"]:
        kind = bc["kind"]
        if kind == "displacement" and mode not in ("Static", "Creep", "Insertion", "Nonlinear"):
            raise ValueError("Enforced displacement is available in Static studies.")
        if mode == "Modal" and kind not in ("fixed", "support", "pin", "mass"):
            raise ValueError("Use supports (and attached masses) only for frequency analysis.")
        if kind == "gravity":
            g = direction(bc["axis"]) * 9806.65
            # Consistent body force: integral of each quadratic vertex and edge shape function.
            weights = np.array([-0.05] * 4 + [0.2] * 6) if quadratic else np.full(4, 0.25)
            np.add.at(
                F, basis.element_dofs[::3].T // 3, (volume * density)[:, None, None] * weights[None, :, None] * g
            )
            continue
        tri, area = m.face(bc)
        nodes = tri
        if quadratic:
            nodes = np.array([[edge_map[tuple(sorted((a, b)))] for a, b in zip(t, np.roll(t, 1))] for t in tri])
        all_nodes = np.unique(np.vstack((tri, nodes)))
        if kind == "displacement":
            # Move one face a set distance along a global axis, e.g. a snap hook by its undercut.
            if not (isinstance(bc["axis"], str) and bc["axis"].lstrip("+-") in AXES):
                raise ValueError("Enforced displacement needs a signed global axis such as -Z.")
            i = AXES.index(bc["axis"][-1])
            fixed[all_nodes, i] = True
            enforced[all_nodes, i] = number(bc["value"], "displacement mm", 0) * (-1 if bc["axis"].startswith("-") else 1)
            enforced_faces.append((all_nodes, i, bc["axis"]))
            continue
        if kind in ("fixed", "support"):
            axes = "XYZ" if kind == "fixed" else bc["axes"]
            if not axes or any(axis not in AXES for axis in axes):
                raise ValueError("Select at least one constrained axis.")
            fixed[np.ix_(all_nodes, [AXES.index(axis) for axis in axes])] = True
            continue
        if kind == "pin":
            face = next(f for f in m.faces if f["id"] == bc["face"])
            if face["type"] != "Cylinder":
                raise ValueError("A pin needs a cylindrical face.")
            axis = direction(bc["axis"])
            radial = xyz[all_nodes] - face["center"]
            radial -= (radial @ axis)[:, None] * axis
            radii = np.linalg.norm(radial, axis=1)
            if radii.min() < 0.93 * radii.max() or radii.min() <= 0:
                raise ValueError("Choose the axis of a complete cylindrical bore for the pin.")
            for node, r in zip(all_nodes, radial):
                pins[node] = r / np.linalg.norm(r)
            continue
        mag = number(bc["value"], kind)
        weights = np.linalg.norm(area, axis=1)
        if kind == "mass":
            attached.append(_attached_mass(bc, m, nodes, weights, xyz, basis.N, mag))
            continue
        if kind == "connector":
            # Scalar extension of two area-averaged patches along a reference axis.
            if mode != "Static" or mag <= 0 or bc["other"] == bc["face"]:
                raise ValueError("An axial connector needs two different faces and positive stiffness in Static.")
            axis = direction(bc["axis"])
            dist = np.zeros(len(xyz))
            np.add.at(dist, nodes, -weights[:, None] / (3 * weights.sum()))
            tri2, area2 = m.face({"face": bc["other"]})
            nodes2 = tri2
            if quadratic:
                nodes2 = np.array(
                    [[edge_map[tuple(sorted((a, b)))] for a, b in zip(t, np.roll(t, 1))] for t in tri2]
                )
            weights2 = np.linalg.norm(area2, axis=1)
            np.add.at(dist, nodes2, weights2[:, None] / (3 * weights2.sum()))
            if dist @ xyz @ axis <= 0:
                raise ValueError("Orient the connector from the first face towards the second.")
            D = sparse.csr_matrix((dist[:, None] * axis).ravel())
            if D.nnz > 1500:
                raise ValueError("Use smaller connector patches.")
            preload = number(bc.get("preload", 0), "connector preload N", 0)
            spring += mag * (D.T @ D)
            F -= preload * dist[:, None] * axis
            links.append((D, mag, preload))
        elif kind in ("spring", "stop"):
            if mode != "Static" or mag <= 0:
                raise ValueError("Positive spring stiffness in N/mm requires Static.")
            indices, counts = np.unique(nodes, return_inverse=True)
            shares = np.bincount(counts.ravel(), np.repeat(weights / (3 * weights.sum()), 3))
            axis = direction(bc["axis"])
            D = sparse.csr_matrix(
                (
                    np.tile(axis, len(indices)),
                    (np.repeat(np.arange(len(indices)), 3), (3 * indices[:, None] + np.arange(3)).ravel()),
                ),
                shape=(len(indices), basis.N),
            )
            if kind == "spring":
                spring += D.T @ sparse.diags(mag * shares) @ D
            else:
                stops.append((D, mag * shares, number(bc.get("gap", 0), "gap mm", 0)))
        elif kind == "pressure":
            np.add.at(F, nodes, -mag * area[:, None, :] / 3)
        elif kind in ("force", "torque"):
            distribution = np.zeros(len(xyz))
            np.add.at(distribution, nodes, (weights / (3 * weights.sum()))[:, None])
            total = mag * direction(bc["axis"])
            if kind == "force":
                F += distribution[:, None] * total
            else:
                # A force couple with zero net force and the requested resultant moment.
                r = xyz - distribution @ xyz
                moment = r.T @ (distribution[:, None] * r)
                spin = np.linalg.solve(np.trace(moment) * np.eye(3) - moment, total)
                F += distribution[:, None] * np.cross(spin, r)
        else:
            raise ValueError(f"Unsupported load {kind}")
    if not fixed.any() and not pins and not (mode == "Drop" and not study["conditions"]):
        raise ValueError("Pick a fixture to prevent rigid motion.")
    if attached:
        if mode in ("Drop", "Impact", "Plastic", "Nonlinear", "Buckling", "Thermoelastic", "Fatigue") or study.get("contacts") or study.get("contact"):
            raise ValueError("Attached masses work in Static, Modal, Harmonic, TimeHistory and RandomVibration. Model the mass as a solid otherwise.")
        gravity = [direction(bc["axis"]) * 9806.65 for bc in study["conditions"] if bc["kind"] == "gravity"]
        for D, M6, grams in attached:
            for g in gravity:
                F += (D.T @ (M6 @ np.r_[g, 0, 0, 0])).reshape(-1, 3)
        if mode == "Static" and not gravity:
            raise ValueError("An attached mass in Static only acts through gravity. Add a gravity condition.")
        m.checks["attachedMass"] = [dict(grams=bc["value"], face=bc["face"], center=bc.get("center")) for bc in study["conditions"] if bc["kind"] == "mass"]
    if mode == "Thermoelastic":
        temp, heat_metrics = heat_solution(m, dict(study, conditions=study["thermal"]))
        delta = temp - number(study["reference"], "stress-free °C", -273.15)
        alpha = number(study.get("expansion", mat.get("expansion", 0)), "expansion /K", -0.01, 0.01)
        if not alpha:
            raise ValueError("Provide the thermal expansion coefficient.")
        strain = alpha * fe.Basis(mesh, fe.ElementTetP1(), quadrature=basis.quadrature).interpolate(delta)
        pressure = strain * mat["E"] / (1 - 2 * mat["nu"])

        @fe.LinearForm
        def expansion(v, w):
            return pressure * np.trace(v.grad)

        F += fe.asm(expansion, basis).reshape(-1, 3)
    if mode not in ("Modal", "Drop") and not np.linalg.norm(F) and not np.abs(enforced).any() and not study.get("contacts"):
        raise ValueError("Add a nonzero force, pressure, torque or gravity.")
    # Eliminate one radial component per pin node. Columns of T span allowed motions.
    dependent = {}
    for i, normal in pins.items():
        if fixed[i].all():
            continue
        if fixed[i].any():
            raise ValueError("Pin and directional supports overlap.")
        axis = int(np.argmax(abs(normal)))
        fixed[i, axis] = True
        dependent[3 * i + axis] = [(3 * i + j, -normal[j] / normal[axis]) for j in range(3) if j != axis]
    free = np.flatnonzero(~fixed.ravel())
    if len(free) < 8:
        raise ValueError("Too few free degrees of freedom. Reduce the fixtures.")
    rows, cols, coefficients = free.tolist(), list(range(len(free))), [1.0] * len(free)
    for dof, terms in dependent.items():
        for j, coefficient in terms:
            rows.append(dof)
            cols.append(np.searchsorted(free, j))
            coefficients.append(coefficient)
    T = sparse.csr_matrix((coefficients, (rows, cols)), shape=(basis.N, len(free)))
    # Check six rigid translations/rotations before solving a nearly singular system.
    r = (xyz - xyz.mean(axis=0)) / np.ptp(xyz, axis=0).max()
    rigid = np.column_stack(
        [np.tile(v, len(xyz)) for v in np.eye(3)] + [np.cross(v, r).ravel() for v in np.eye(3)]
    )
    free_drop = mode == "Drop" and not study["conditions"]
    if not free_drop and np.linalg.matrix_rank(rigid - T @ rigid[free], tol=1e-7) < 6:
        raise ValueError("Fixtures still allow rigid motion. Restrain the remaining translations or rotations.")
    lam, mu = lame_parameters(mat["E"], mat["nu"])
    # Elements touching restrained nodes: idealized supports put singular peaks there.
    # Same physical radius on every mesh level, so convergence away from supports is comparable.
    from scipy.spatial import cKDTree

    held = xyz[fixed.any(axis=1)]
    points = np.asarray(basis.global_coordinates())
    radius = np.ptp(m.p, axis=0).max() / SIZES["Fine"]
    m.near_fixture = (cKDTree(held).query(points.reshape(3, -1).T)[0] <= radius).reshape(points.shape[1:]) if len(held) else np.zeros(points.shape[1:], bool)
    if mode == "Insertion" and not study.get("contacts"):
        raise ValueError("Insertion needs contacts=[dict(face=..., other=...)] and an enforced displacement.")
    if study.get("contacts"):
        if mode not in ("Static", "Insertion") or stops or study.get("contact") or study.get("bonded") or study.get("iterative"):
            raise ValueError("General contact runs in Static or Insertion studies without stops, bonding or the iterative solver.")
        for body in m.bodies:
            verts = np.unique(m.t[m.body == body["id"]])
            dofs = (3 * verts[:, None] + np.arange(3)).ravel()
            held = any(c.get("friction", 0) > 0 and any(f["body"] == body["id"] for f in m.faces if f["id"] in np.atleast_1d(c[k]))
                       for c in study["contacts"] for k in ("face", "other"))
            if np.linalg.matrix_rank((rigid - T @ rigid[free])[dofs], tol=1e-7) < 6 and not held:
                raise ValueError(f"Body {body['id']} ({body['part']}) can still move freely. Restrain it, or for the moving part fix its other axes with support next to the enforced displacement.")
    if study.get("contact"):
        if mode!="Static" or stops or len(m.bodies)!=2 or study.get("bonded"):
            raise ValueError("Use a single contact pair between two separately restrained solids in Static.")
        seated=False
        friction=number(study["contact"].get("friction",0),"friction",0,2)
        for body in m.bodies:
            verts=np.unique(m.t[m.body==body["id"]])
            dofs=(3*verts[:,None]+np.arange(3)).ravel()
            if np.linalg.matrix_rank((rigid-T@rigid[free])[dofs],tol=1e-7)<6:
                # One body may rest on the other and be held only by normal contact and friction.
                if seated or not friction:
                    raise ValueError("Restrain each body, or seat one body on the other with friction above zero.")
                seated=True
        study=dict(study,contact=dict(study["contact"],seated=seated))
    if mode == "Topology":
        from simulation_extras import optimize

        return optimize(m, study, basis, T, F, lam, mu)
    from fastasm import Kernel, isotropic, tangent

    kernel = Kernel(basis)
    qshape = basis.dx.shape
    if study.get("bodyMaterials"):
        E, nu = [np.array([cards[tag][key] for tag in m.body])[:, None] for key in ("E", "nu")]
        lam, mu = lame_parameters(E, nu)
    if study.get("orthotropic"):
        _, directional_stress = orthotropic(study["orthotropic"])
    if printed:
        directional_stress = printed["stress"]
    # Vectorized assembly: one einsum over the material tangent at every quadrature point.
    C = tangent(directional_stress, qshape) if (study.get("orthotropic") or printed) else isotropic(lam, mu, qshape)
    sim_progress.step(None, f"Building stiffness, {basis.N:,} unknowns")
    K = kernel.matrix(C)
    A = (T.T @ (K + spring) @ T).tocsc()
    if mode in ("Modal", "Drop", "Harmonic", "TimeHistory", "RandomVibration"):

        @fe.BilinearForm
        def inertia(u, v, w):
            return dot(u, v) * np.asarray(density).reshape(-1, 1)

        mass_basis = fe.Basis(mesh, basis.elem, intorder=4)
        M_full = fe.asm(inertia, mass_basis)
        for D, M6, _ in attached:
            M_full = M_full + sparse.csr_matrix(D.T @ M6 @ D)
        M = T.T @ M_full @ T
        if free_drop:
            from simulation_drop import drop_test

            if study.get("orthotropic") or study.get("bodyMaterials") or spring.nnz:
                raise ValueError("Drop tests use one isotropic or printed material without connectors.")
            return drop_test(m, study, basis, K, M, mat, kernel, lam, mu, printed=printed)
        if mode == "Drop":
            from simulation_extras import drop

            return drop(m, study, basis, T, A, M)
        sim_progress.step(None, "Finding natural frequencies")
        factor = splu(A)
        inv = sparse.linalg.LinearOperator(A.shape, matvec=factor.solve)
        modes = int(
            number(study.get("modes", 8 if mode == "Harmonic" else 4), "mode count", 1, min(32, len(free) - 1))
        )
        eig, vec = eigsh(A, k=modes, M=M, sigma=0, OPinv=inv)
        if eig.min() <= 0:
            raise ValueError("Unstable modal solution. Check the supports.")
        if mode in ("TimeHistory","RandomVibration"):
            from simulation_systems import dynamic
            return dynamic(m,study,T,F,eig,vec)
        if mode == "Harmonic":
            from simulation_physics import sweep

            return sweep(m, study, T, F, eig, vec)
        fields, metrics = [], {}
        for i, val in enumerate(eig):
            frequency = np.sqrt(val) / (2 * np.pi)
            metrics[f"Mode {i + 1} Hz"] = frequency
            u = (T @ vec[:, i]).reshape(-1, 3)[m.boundary]
            u /= np.linalg.norm(u, axis=1).max()
            fields.append(scalar_field(f"Mode {i + 1}", "relative", np.linalg.norm(u, axis=1), u))
        return fields, metrics
    lifted = enforced.ravel()
    rhs = T.T @ (F.ravel() - (K + spring) @ lifted)
    if np.abs(enforced).any() and mode not in ("Static", "Creep", "Insertion", "Nonlinear"):
        raise ValueError("Enforced displacement is available in Static studies.")
    if np.linalg.norm(rhs) < 1e-10 * np.linalg.norm(F):
        raise ValueError("The fixtures restrain the entire load. Choose a different face or direction.")
    if mode == "Plastic":
        from simulation_physics import plastic

        u, stress, iterations, residual, accumulated = plastic(basis, T, F, lam, mu, study)
        m.checks.update(iterations=iterations, residual=residual)
    elif mode == "Nonlinear":
        stiffening = hyperelastic(study, mat, mu)
        u, stress, iterations, residual, curve = nonlinear(basis, T, F, lam, mu, study.get("increments", 8 if enforced_faces else 4),
                                                           lifted, enforced_faces, stiffening)
        m.checks.update(iterations=iterations, residual=residual, loadCurve=curve, stiffening=dict(c2=stiffening[0], c3=stiffening[1]))
    else:
        if study.get("contact"):
            from simulation_systems import interface
            q,reaction,pressure_field=interface(m,study["contact"],T,A,rhs,xyz,edge_map)
        elif study.get("contacts"):
            from simulation_contact import solve as solve_contacts

            corners = fe.Basis(mesh, basis.elem, quadrature=(np.array([[0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1.0]]), np.full(4, 1 / 24)))

            centers = m.p[m.t].mean(axis=1)
            reach = 2 * np.cbrt(volume.mean() * 6 * np.sqrt(2))

            def corner_strain(u, touching):
                """Peak principal strain away from the local contact zone (the arm, not the indentation)."""
                g = corners.interpolate(u).grad
                e = (g + g.swapaxes(0, 1)) / 2
                peak = np.linalg.eigvalsh(np.moveaxis(e, (0, 1), (-2, -1)))[..., -1].max(axis=1)
                away = ~m.near_fixture.any(axis=1)
                if len(touching):
                    from scipy.spatial import cKDTree
                    away &= cKDTree(touching).query(centers)[0] > reach
                if not away.any():
                    away[:] = True
                return 100 * peak[away].max()

            body = None
            if study.get("yieldMPa") is not None:
                from simulation_physics import J2Body

                if printed or study.get("orthotropic") or study.get("bodyMaterials"):
                    raise ValueError("Yielding with contact uses one isotropic material. Remove print, orthotropic or per-body settings.")
                body = J2Body(basis, lam, mu, number(study["yieldMPa"], "initial yield stress MPa", 1e-8),
                              number(study.get("hardening", 0), "hardening modulus MPa", 0), spring if spring.nnz else None)
            q, contact_force, scale, pressure_field = solve_contacts(
                m, study, T, K + spring, F, lifted, xyz, edge_map, mat["E"], enforced_faces, corner_strain, rigid[free], body)
            # Continue with the governing step: its loads, its enforced displacement.
            F, lifted = F * scale, lifted * scale
            rhs = T.T @ (F.ravel() - (K + spring) @ lifted)
            reaction = -contact_force
        elif iterative:
            from simulation_systems import iterative as solve_iterative
            from linsolve import DIRECT_LIMIT
            try:
                q=solve_iterative(A,rhs,rigid[free],m)
            except ValueError:
                # Slender or badly conditioned parts can stall AMG-CG: fall back to a direct solve when it fits.
                if count > DIRECT_LIMIT or study.get("iterative"):
                    raise
                sim_progress.step(None, f"Iterative solve stalled: direct solve of {A.shape[0]:,} equations")
                q = splu(A).solve(rhs)
                m.checks["solver"] = "direct " + backend() + " (AMG-CG stalled)"
            reaction=np.zeros(basis.N)
        elif stops:
            from simulation_physics import contact

            q, reaction = contact(m, stops, T, A, rhs)
        else:
            sim_progress.step(None, f"Solving {A.shape[0]:,} equations")
            factor = splu(A)
            q = factor.solve(rhs)
            reaction = np.zeros(basis.N)
        plastic_contact = m.checks.get("plasticState") is not None
        if plastic_contact:
            residual = 0.0  # equilibrium checked by the contact Newton solve
        else:
            residual = np.linalg.norm(A @ q - rhs + T.T @ reaction) / max(np.linalg.norm(rhs), np.linalg.norm(T.T @ reaction), 1e-300)
        if residual > 1e-6:
            raise ValueError("Unbalanced solution. Refine the mesh and check fixtures.")
        u = T @ q + lifted
        if links:
            m.checks["connectors"] = [float(k * (d @ u)[0] + pre) for d, k, pre in links]
        if plastic_contact:
            internal = body.kernel.vector(np.moveaxis(m.checks["plasticState"]["stress"], (0, 1), (2, 3)))
            internal = (internal + (spring @ u if spring.nnz else 0)).reshape(-1, 3)
        else:
            internal = (K @ u).reshape(-1, 3)
        reactions = internal - F
        if enforced_faces:
            # Force needed to hold each enforced face at its displacement, along its axis.
            m.checks["enforcedReaction"] = [float(reactions[nodes, i].sum() * (-1 if a.startswith("-") else 1))
                                            for nodes, i, a in enforced_faces]
        m.checks.update(
            residual=residual,
            reaction=reactions.sum(axis=0).tolist(),
            moment=np.cross(xyz, reactions).sum(axis=0).tolist(),
            forceError=float(np.linalg.norm(internal.sum(axis=0))),
            energy=float(u @ ((K + spring) @ u) / 2),
        )
        grad = basis.interpolate(u).grad
        if printed:
            stress = printed["display"]((grad + grad.swapaxes(0, 1)) / 2)
        elif study.get("orthotropic"):
            stress = directional_stress((grad + grad.swapaxes(0, 1)) / 2)
        elif plastic_contact:
            stress = m.checks["plasticState"]["stress"]
            accumulated = m.checks["plasticState"]["accumulated"]
        else:
            stress = mu * (grad + grad.swapaxes(0, 1)) + lam * np.eye(3)[:, :, None, None] * np.trace(grad)
        if mode == "Thermoelastic":
            stress -= np.eye(3)[:, :, None, None] * pressure
    m.stress, m.dx = stress, basis.dx
    dev = stress - np.eye(3)[:, :, None, None] * np.trace(stress) / 3
    vm = np.sqrt(1.5 * (dev * dev).sum(axis=(0, 1)))
    # Project the element-average equivalent stress to the corner nodes for display.
    avg = np.bincount(m.t.ravel(), np.repeat((vm * basis.dx).sum(axis=1), 4))
    avg /= np.bincount(m.t.ravel(), np.repeat(volume, 4))
    m.interior={"Stress":avg, "Displacement":np.linalg.norm(u.reshape(-1,3)[:len(m.p)],axis=1)}
    surface = avg[m.boundary]
    displacement = u.reshape(-1, 3)
    motion = displacement[m.boundary]
    peak = vm.max()
    if peak <= 0:
        raise ValueError("No elastic stress was resolved.")
    element_id, point_id = np.unravel_index(vm.argmax(), vm.shape)
    m.checks["peakAt"] = basis.global_coordinates()[:, element_id, point_id].tolist()
    near = getattr(m, "near_fixture", None)
    if near is not None and near.shape == vm.shape and (~near).any():
        # Idealized supports are singular: track the peak away from them for convergence.
        m.checks["peakAway"] = float(vm[~near].max())
        m.checks["ratioAway"] = float(mat["strength"] / m.checks["peakAway"])
    sf = mat["strength"] / peak
    strengths = np.full_like(surface, float(mat["strength"]))
    if study.get("bodyMaterials"):
        local = np.array([cards[tag]["strength"] for tag in m.body])
        sf = (local / np.maximum(vm.max(axis=1), 1e-20)).min()
        limits = np.full(len(m.p), np.inf)
        np.minimum.at(limits, m.t.ravel(), np.repeat(local, 4))
        strengths = limits[m.boundary]
    metrics = {
        "Peak stress MPa": peak,
        "Displacement mm": np.linalg.norm(displacement, axis=1).max(),
        "Min strength ratio": sf,
        "Mass g": mass_g,
    }
    fields = [
        scalar_field("Stress", "MPa", surface, motion),
        scalar_field("Displacement", "mm", np.linalg.norm(motion, axis=1), motion),
        scalar_field("Safety factor", "×", strengths / np.maximum(surface, peak * 1e-10), motion, True),
    ]
    if mode == "Buckling":

        @fe.BilinearForm
        def geometric(a, b, w):
            return -np.einsum("ij...,jk...,ik...->...", a.grad, stress, b.grad)

        G = T.T @ fe.asm(geometric, basis) @ T
        inv = sparse.linalg.LinearOperator(A.shape, matvec=factor.solve)
        vals, shapes = eigsh(G, k=1, M=A, Minv=inv, which="LA")
        if vals[0] <= 0:
            raise ValueError("No positive buckling factor. Check that the applied load produces compression.")
        metrics["Buckling factor"] = 1 / vals[0]
        v = (T @ shapes[:, 0]).reshape(-1, 3)[m.boundary]
        v /= np.linalg.norm(v, axis=1).max()
        fields.insert(0, scalar_field("Buckling", "relative", np.linalg.norm(v, axis=1), v))
    if mode == "Fatigue":
        life, damage = fatigue(study, peak, surface, motion, mat)
        fields.insert(0, life)
        metrics.update(damage)
    if mode == "Thermoelastic":
        metrics.update(heat_metrics)
        fields.append(scalar_field("Temperature", "°C", temp[m.boundary]))
    if study.get("orthotropic") or mode in ("Nonlinear", "Plastic"):
        del metrics["Min strength ratio"]
        fields.pop()
    if mode == "Nonlinear":
        # Large strain: principal stretch from C = HᵀH, reported as engineering strain.
        H = np.eye(3)[:, :, None, None] + basis.interpolate(u).grad
        C = np.einsum("ki...,kj...->...ij", H, H)
        stretch = np.sqrt(np.linalg.eigvalsh(C)[..., -1]).max(axis=1) - 1
        node = np.zeros(len(m.p))
        np.maximum.at(node, m.t.ravel(), np.repeat(stretch, 4))
        metrics["Peak strain %"] = 100 * float(stretch.max())
        fields.append(scalar_field("Strain", "%", 100 * node[m.boundary], motion))
        curve = m.checks.get("loadCurve") or []
        if enforced_faces and curve:
            metrics["Reaction force N"] = curve[-1]["force"]
        if curve and curve[-1].get("reached"):
            reached = curve[-1]["reached"]
            m.checks["reachedFraction"] = reached
            metrics["Load reached %"] = 100 * reached
            m.checks["warning"] = (f"The solve stopped at {100 * reached:.0f}% of the load (the part folds or snaps beyond it). "
                                   "Results are at that level; the full load is worse.")
        limit = mat.get("strainLimit") or (STRAIN_LIMITS.get(study["material"].upper()) if isinstance(study["material"], str) else None)
        if limit:
            metrics["Strain ratio"] = limit / max(metrics["Peak strain %"], 1e-12)
            m.checks["strainLimitPct"] = limit
    plastic_contact = m.checks.get("plasticState") is not None
    if plastic_contact:
        del metrics["Min strength ratio"]
        fields.pop()
    if mode == "Plastic" or plastic_contact:
        if plastic_contact:
            accumulated = m.checks.pop("plasticState")["accumulated"]
            final = m.checks.pop("finalPlastic")
            metrics["Permanent strain %"] = 100 * float(final.max())
        total = np.bincount(m.t.ravel(), np.repeat((accumulated * basis.dx).sum(axis=1), 4))
        strain = total / np.bincount(m.t.ravel(), np.repeat(volume, 4))
        metrics["Plastic strain %"] = 100 * accumulated.max()
        fields.append(scalar_field("Equivalent plastic strain", "%", 100 * strain[m.boundary], motion))
    if printed:
        ratio, layered = printed["ratio"](stress)
        node = np.full(len(m.p), np.inf)
        np.minimum.at(node, m.t.ravel(), np.repeat(ratio.min(axis=1), 4))
        metrics["Min strength ratio"] = float(ratio.min())
        m.checks["print"]["layerLimited"] = bool(layered.flat[ratio.argmin()])
        if (~m.near_fixture).any():
            metrics["Ratio away from supports"] = m.checks["ratioAway"] = float(ratio[~m.near_fixture].min())
        fields[-1] = scalar_field("Print strength ratio", "×", node[m.boundary], motion, True)
    if mode in ("Static", "Insertion") and (enforced_faces or study.get("snap")):
        # Strain at element corners: surface values, where snap arms peak (integration points sit inside).
        corners = fe.Basis(mesh, basis.elem, quadrature=(np.array([[0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1.0]]), np.full(4, 1 / 24)))
        snap_metrics(m, study, mat, corners.interpolate(u).grad, printed, enforced_faces, metrics)
    if creep:
        # Linear viscoelastic scaling: loads creep (displacement grows), enforced shapes relax (force falls).
        hours = np.unique(np.r_[0, np.geomspace(0.01, creep["hours"], 24), creep["hours"]])
        final = creep["grow"](creep["hours"])
        loaded = bool(np.linalg.norm(F))
        if loaded and not enforced_faces:
            metrics["Initial displacement mm"] = metrics["Displacement mm"] / final
            curve = [[float(t), float(metrics["Displacement mm"] * creep["grow"](t) / final)] for t in hours]
            unit = "mm"
        elif enforced_faces and not loaded:
            held = m.checks["enforcedReaction"][0]
            metrics["Initial holding force N"] = held * final
            curve = [[float(t), float(held * final / creep["grow"](t))] for t in hours]
            unit = "N"
        else:
            curve, unit = None, None
        m.checks["creep"] = dict(hours=creep["hours"], temperature=creep["temperature"], stiffness=creep["stiffness"],
                                 rupture=creep["rupture"], curve=curve, unit=unit)
    if study.get("contacts"):
        hist = m.checks["contactHistory"]
        if enforced_faces:
            metrics["Peak insertion force N"] = max(abs(h["force"]) for h in hist)
            final = abs(hist[-1]["force"])
            metrics["Final force N"] = final if final > 1e-6 * metrics["Peak insertion force N"] else 0.0
        metrics["Contact force N"] = hist[m.checks["governingStep"] - 1]["contactForce"]
        if mode == "Insertion":
            # Snap arms are judged on bending strain away from the indentation and supports.
            arm = max(h["strain"] for h in hist)
            metrics["Peak strain %"] = arm
            if "Snap strain ratio" in metrics:
                metrics["Snap strain ratio"] = m.checks["snap"]["allowablePct"] / max(arm, 1e-12)
            metrics.pop("Min strength ratio", None)
            fields[:] = [f for f in fields if f["name"] not in ("Safety factor", "Print strength ratio")]
        metrics["Max penetration mm"] = max(h["penetration"] for h in hist)
    if study.get("contact") or study.get("contacts"):
        fields.append(pressure_field)
        metrics.setdefault("Peak pressure MPa", float(np.max(pressure_field["values"])))
    return fields, metrics


def snap_metrics(m, study, mat, grad, printed, enforced_faces, metrics):
    """Peak strain against the snap-fit allowable, deflection force and push/pull forces."""
    from printing import frame, snap_allowable, snap_forces, FRICTION

    strain = (grad + grad.swapaxes(0, 1)) / 2
    snap = dict(study.get("snap") or {})
    key = study["material"] if isinstance(study["material"], str) else None
    allow = snap.get("allowable")
    if allow is None:
        if not key:
            raise ValueError("Give snap allowable strain in % for a custom material.")
        allow = snap_allowable(key, repeated=bool(snap.get("repeated")))
    allow = number(allow, "allowable strain %", 1e-3, 100) / 100
    if printed:
        # In-plane principal strain against the full allowable, stretch across layers against the reduced one.
        from printing import FDM

        R = frame(np.asarray(m.checks["print"]["build"]))
        local = np.einsum("ai,ab...,bj->ij...", R, strain, R)
        plane = np.linalg.eigvalsh(np.moveaxis(local[:2, :2], (0, 1), (-2, -1)))[..., -1]
        across = np.maximum(local[2, 2], 0)
        factor = FDM.get(key, dict(interlayer=0.5))["interlayer"]
        index = np.maximum(plane / allow, across / (allow * factor))
        metrics["Peak strain %"] = float(100 * max(plane.max(), across.max()))
    else:
        principal = np.linalg.eigvalsh(np.moveaxis(strain, (0, 1), (-2, -1)))[..., -1]
        index = principal / allow
        metrics["Peak strain %"] = float(100 * principal.max())
    metrics["Snap strain ratio"] = float(1 / max(index.max(), 1e-12))
    m.checks["snap"] = dict(allowablePct=100 * allow)
    if enforced_faces:
        P = abs(m.checks["enforcedReaction"][0])
        metrics["Deflection force N"] = P
        if study.get("snap"):
            mu = number(snap.get("friction", FRICTION.get(key, 0.4)), "friction", 0, 2)
            push, pull = snap_forces(P, snap.get("lead_angle", 30), snap.get("return_angle", 90), mu)
            metrics["Assembly force N"] = push
            if pull is not None:
                metrics["Separation force N"] = pull
            m.checks["snap"].update(friction=mu, selfLocking=pull is None)


def read(name):
    path = ROOT / name
    return json.loads(path.read_bytes()) if path.exists() else None


def warnings_for(study, metrics):
    notes = ["Check mesh convergence and the support idealization. This is an estimate, not certification."]
    if study.get("contact"):
        notes.append("Planar penalty contact with proportional small sliding. Check penalty sensitivity and slip. Pressure is shown on the first face.")
    if study["type"] in ("RandomVibration","TimeHistory"):
        notes.append("Truncated damped modes. Verify mode count, sampling and frequency coverage.")
    if study.get("temperature") is not None and study["type"] != "PrintWarp":
        notes.append(f"Short-term properties at {study['temperature']:g} °C: typical softening toward the service limit. Sustained loads also creep: add creep for long holds.")
    if study["type"] == "Shell" and study.get("layup") is not None:
        return ["Layered shells by classical laminate theory (thin plies, no transverse shear or delamination). Ply strength by Tsai-Wu at the top and bottom of every ply, typical datasheet values. "
                "Fibre angles follow the reference direction projected onto each face: check them on curved parts.",
                "Check mesh convergence and the edge supports. This is an estimate, not certification."]
    if study["type"] == "Shell":
        return ["Flat facet shells (Allman membrane, DKT plate): thin walls with thickness well below the span. Stresses are on the top and bottom skins at element centres. Joints, fillets and bosses are not modelled: check them with a solid study.",
                "Check mesh convergence and the edge supports. This is an estimate, not certification."]
    if study["type"] == "PrintWarp":
        from simulation_heat import load_calibration, thermal_data

        calibrated = "kappa" not in (study.get("warp") or {}) and thermal_data(study["material"])[0] in load_calibration()
        return ["Inherent-strain estimate: each slab shrinks in the layer plane as it cools, bonded to the bed, then released. "
                + ("Shrinkage scale calibrated from a measured test print of this material." if calibrated else
                   "Typical shrinkage scale: use it to compare orientations, materials and enclosures, or calibrate from one test print (calibrate_warp)."),
                "Bed hold-down is the total pull the bed must hold during the print: compare it between options, not against adhesion data. Local corner peel at a bonded edge is singular and not reported.",
                "Bottom warp is the lift of the bed face once the part comes off the bed; the lift point is where corners peel first during the print. A brim, an enclosure or a lower-shrink plastic reduces it. Uniform shrink is removed (slicer scale compensation)."]
    if study.get("creep"):
        c = study["creep"]
        notes.append(f"Creep after {c['hours']:g} h at {c.get('temperature', 23):g} °C: Findley power-law apparent modulus and log-time creep-rupture strength. Typical data, linear viscoelastic. Stress above about a third of strength creeps faster than shown.")
    if study.get("contacts") and study.get("yieldMPa") is not None:
        notes.append("Small-strain J2 plasticity with linear hardening in the contact solve: peak stress is capped near yield and Permanent strain % is the plastic strain left after the governing step. No rate effects, creep or fracture.")
    if study.get("contacts"):
        notes.append("Penalty contact projected onto deformed faces each step, Coulomb friction from slip in each step. Stresses inside the contact patch are local and mesh-dependent. Check penetration and step count.")
    if study["type"] == "Static" and isinstance(study.get("material"), str) and study["material"].upper().startswith("TPU"):
        notes.append("Flexible material in a linear study: if parts bend more than a few percent, rerun as Nonlinear for large deformation.")
    if study["type"] != "Nonlinear" and any(c["kind"] == "displacement" for c in study.get("conditions", [])):
        notes.append("Enforced displacement with linear elasticity. Snap-fit forces use the wedge-friction formula on the FE deflection force. Strain limits are typical one-time values.")
    if study.get("print"):
        notes.append("FDM estimate: solid walls and skins, homogenized infill, weaker layers. Typical properties, not coupon-calibrated." if not study["print"].get("calibration") else "FDM model with coupon-calibrated filament properties, homogenized infill and weaker layers.")
    if study.get("bonded"):
        notes.append("Shared faces are perfectly bonded. No slip or separation at bonded interfaces.")
    if any(c["kind"] == "connector" for c in study.get("conditions", [])):
        notes.append(
            "Axial spring between average face displacements. Initial tension can relax. No thread or joint friction."
        )
    if any(c["kind"] == "stop" for c in study.get("conditions", [])):
        notes.append("One-sided, frictionless spring stop. Check penetration and stiffness sensitivity.")
    if study["type"] == "Airflow":
        return ["Steady laminar airflow (Navier-Stokes) with forced convection and conduction in the parts. No turbulence model, buoyancy or radiation: "
                "above about Reynolds 2000 real flow is unsteady and cools better than shown, so treat temperatures as conservative. Check the energy balance and compare Coarse and Balanced.",
                "Air at 25 °C unless ambient is given. Plastic conductivities are typical bulk values; printed infill conducts less."]
    if study["type"]=="Flow":
        return ["Steady Stokes flow in a fluid volume. No slip at walls, pressure ports, negligible inertia. Check flow balance and mesh sensitivity."]
    if study["type"]=="Mechanism":
        return ["Rigid-body motion using the supplied MJCF, initial pose and contact geometry. Verify masses, joints and collision proxies."]
    if study["type"] == "Motion":
        notes.append("Rigid rotation around one frictionless hinge. No stops, collisions or flexible joints.")
    elif study["type"] == "Thermal":
        notes.append("Constant properties. Unspecified boundaries are insulated.")
    elif study["type"] == "Plastic":
        notes.append("Small-strain J2 plasticity, isotropic hardening and monotonic loading. No fracture model.")
    elif study["type"] == "Nonlinear":
        if hyperelastic(study, {"name": ""} if not isinstance(study.get("material"), dict) else study["material"], 1.0)[1] > 0:
            notes.append("Hyperelastic (neo-Hookean plus Yeoh stiffening) fitted to the small-strain modulus with typical large-stretch stiffening, reference loads. No yielding, permanent set or hysteresis. Give measured Yeoh constants for exact large-strain forces.")
        else:
            notes.append("Compressible neo-Hookean elasticity fitted to the small-strain modulus, reference loads. No yielding or permanent deformation. Elastomers stiffen at large stretch: add Yeoh constants (hyperelastic) past about 100% strain.")
    else:
        if study.get("orthotropic"):
            notes.append(
                "Global-axis orthotropic continuum. Von Mises is descriptive only. No ply failure criterion."
            )
        else:
            notes.append(
                "Small-strain isotropic solid. Stress plots average adjacent elements. Peaks use integration points."
            )
        if isinstance(study.get("material"), str):
            notes.append("Library properties are indicative. Poisson ratio is estimated.")
        key = study.get("material")
        if isinstance(key, str) and materials().get(key, {}).get("printed"):
            notes.append("Printed solid estimate. Infill, voids, creep and layer anisotropy are not modeled.")
        if study.get("order", 2) == 1:
            notes.append("Linear tetrahedra can be overly stiff in bending. Compare a quadratic mesh.")
        if metrics.get("Min strength ratio", 2) < 1:
            notes.insert(0, "Stress exceeds the selected strength. Elastic behavior may no longer apply.")
    more = {
        "Impact": "Frictionless plane spring contact after free fall. No gravity during contact, friction, yielding or damage. Refine dt and check stiffness.",
        "Drop": ("Free fall onto a rigid, frictionless floor, linear elastic, no gravity during the impact. Force and stress use a 4-step moving average (about 4 element transits). "
                 "Stress above the strength means likely yielding, whitening or cracking; sharp inside corners peak with refinement: compare Balanced and Fine. Restitution includes slight numerical damping."
                 if not study.get("conditions") else "Linear transient after instant face arrest. No rebound, contact evolution or plasticity. Refine time steps."),
        "Topology": "SIMP concept, surface density only. Verify redesigned geometry separately before manufacture.",
        "Modal": "Mode shapes have arbitrary amplitude. No damping or excitation is modeled.",
        "Buckling": "Ideal elastic eigenvalue factor on all applied loads. Imperfections can reduce capacity.",
        "Fatigue": "Miner damage, proportional amplitudes, optional Goodman correction. S–N life clipped at endpoints.",
        "Thermoelastic": "One-way thermal expansion at the final temperature. Check earlier times separately.",
        "Harmonic": "Truncated modal response. Check frequency spacing, damping and retained modes.",
    }
    if study["type"] in more:
        notes.append(more[study["type"]])
    if study["type"] in ("Thermal", "Thermoelastic") and "dt" in study:
        notes.append("Backward Euler. Refine the time step and check the temperature history.")
    if study["type"] == "Harmonic" and max(study["frequencies"]) >= metrics["Last mode Hz"]:
        notes.insert(0, "Sweep reaches the last retained mode. Increase the mode count.")
    return notes


def publish(study, mesh, fields, metrics, notes=None):
    """Publish surface fields from built-in or custom scripts and archive the previous summary."""
    if mesh.revision != study["revision"] or mesh.revision != fingerprint(study_parts(study)):
        raise ValueError("The part changed during the solve. Review the face selections.")
    if not fields or not metrics or not all(np.isfinite(float(v)) for v in metrics.values()):
        raise ValueError("Publish at least one field and a finite numerical summary.")
    for field in fields:
        if np.shape(field["values"]) != (len(mesh.boundary),):
            raise ValueError("Each field needs one value per displayed mesh node.")
        if "vector" in field and np.shape(field["vector"]) != (3 * len(mesh.boundary),):
            raise ValueError("Each deformation needs three components per displayed mesh node.")
    result = dict(
        id=uuid4().hex,
        study=study,
        fields=fields,
        metrics=metrics,
        geometry=mesh.display(),
        elements=len(mesh.t),
        nodes=len(mesh.p),
        notes=notes or warnings_for(study, metrics),
    )
    if mesh.checks.get("singularAtSupport"):
        result["notes"].insert(1, f"Peak stress at a support keeps rising with refinement (idealized fixture). Away from supports it converged within {mesh.checks['awayChange']:.1f}%. Use the ratio away from supports and check the real root geometry.")
    if mesh.checks.get("dropStillTouching"):
        result["notes"].insert(1, "The part was still rocking on the floor when the window ended. Peaks come from the first impacts; raise steps to follow later ones.")
    if mesh.checks.get("print", {}).get("layerLimited"):
        result["notes"] = [result["notes"][0], "The weakest point fails by layer adhesion. Reorient so layers run along the load path, or add walls.", *result["notes"][1:]]
    result["checks"] = mesh.checks
    if hasattr(mesh,"interior"):
        result["volume"]=dict(points=mesh.p.round(7).ravel().tolist(),cells=mesh.t.ravel().tolist(),
                           fields={name:values.tolist() for name,values in mesh.interior.items()})
    if study.get("designSearch"):
        result["checks"]["design"]=study["designSearch"]
    if mesh.checks.get("poor"):
        result["notes"].insert(
            0, f"{mesh.checks['poor']} low-quality tetrahedra (minSICN below 0.1). Review mesh."
        )
    if mesh.checks.get("warning"):
        result["notes"].insert(0, mesh.checks["warning"])
    return _store(result)


def _store(result):
    """Write a result as the current run and archive the previous one."""
    study = result["study"]
    encoded = json.dumps(result, allow_nan=False, separators=(",", ":")).encode()
    if len(encoded) > 25_000_000:
        raise ValueError("Too many surface values. Reduce mesh resolution.")
    history = read("history.json") or []
    previous = read("summary.json")
    if previous and previous.get("id") and (ROOT / "result.json").exists():
        archived = ROOT / "runs" / (previous["id"] + ".json")
        if len(previous["id"]) == 32 and previous["id"].isalnum():
            atomic(archived, (ROOT / "result.json").read_bytes())
            history.insert(0, previous)
        for old in history[5:]:
            key = old["id"]
            if len(key) == 32 and key.isalnum():
                (ROOT / "runs" / (key + ".json")).unlink(missing_ok=True)
        atomic(ROOT / "history.json", json.dumps(history[:5]).encode())
    save_setup(study)
    atomic(ROOT / "result.json", encoded)
    summary = {k: result[k] for k in ("id", "study", "metrics", "notes")}
    summary["checks"] = {
        k: v for k, v in result["checks"].items() if k not in ("temperatures", "response", "impact", "history","travelHistory")
    }
    atomic(ROOT / "summary.json", json.dumps(summary).encode())
    # Invalidate the previous PDF before a fresh export.
    (ROOT / "report.pdf").unlink(missing_ok=True)
    return result


# Solved studies are kept by a key of everything that decides the answer, so rerunning a script
# (after fixing a later study, or to print more) republishes earlier studies instantly.
CACHE_KEEP = 40
CODE_FILES = ("simulation.py", "simulation_physics.py", "simulation_drop.py", "simulation_extras.py", "simulation_contact.py",
              "simulation_heat.py", "simulation_systems.py", "simulation_shell.py", "simulation_airflow.py", "printing.py",
              "standards.py", "fastasm.py", "linsolve.py")


def _code_version():
    here = Path(__file__).parent
    digest = hashlib.sha256()
    for name in CODE_FILES:
        path = here / name
        if path.exists():
            digest.update(path.read_bytes())
    return digest.hexdigest()


def _cache_key(study):
    if study.get("cache") is False:
        return None
    try:
        inputs = {k: v for k, v in study.items() if k not in ("title", "description", "cache")}
        extra = {}
        manifest = Path("out/manifest.json")
        if manifest.exists() and study.get("print"):
            parts = set(study_parts(study) if isinstance(study_parts(study), list) else [study_parts(study)])
            extra["pose"] = [i.get("print_matrix") for i in json.loads(manifest.read_text()) if i.get("name") in parts]
        calibration = ROOT / "calibration.json"
        if calibration.exists():
            extra["calibration"] = calibration.read_text()
        blob = json.dumps([inputs, extra, _code_version()], sort_keys=True, default=str)
    except (TypeError, ValueError, OSError):
        return None
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def _cached(key, study):
    if not key:
        return None
    path = ROOT / "cache" / (key + ".json")
    if not path.exists():
        return None
    try:
        result = json.loads(path.read_bytes())
    except ValueError:
        return None
    path.touch()
    # Keep the solved study (verify runs record their final mesh) under the new title.
    result.update(id=uuid4().hex, study=dict(result["study"], **{k: study[k] for k in ("title", "description") if k in study}))
    result["checks"] = dict(result.get("checks") or {}, cached=True)
    return _store(result)


def _remember(key, result):
    if not key:
        return
    folder = ROOT / "cache"
    atomic(folder / (key + ".json"), json.dumps(result, allow_nan=False, separators=(",", ":")).encode())
    for old in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime)[:-CACHE_KEEP]:
        old.unlink(missing_ok=True)


_solve_seconds = 0.0
_budget_noted = False
BUDGET = Path(".panda") / "solve-budget.json"  # written by the app at the start of each user message


def _budget():
    try:
        return json.loads(BUDGET.read_text())
    except (OSError, ValueError):
        return None


def allow_more_solving(minutes):
    """Raise this question's solving budget. Only when the user asked for a longer or more thorough study."""
    budget = _budget()
    if budget:
        budget["limit"] = budget.get("limit", 360) + 60 * number(minutes, "minutes", 0, 120)
        atomic(BUDGET, json.dumps(budget).encode())


def _note_budget(budget=None):
    global _budget_noted
    _budget_noted = True
    used = f"{budget['seconds'] / 60:.1f} of {budget.get('limit', 360) / 60:.0f} min solving budget used for this question" if budget else \
        f"{_solve_seconds / 60:.1f} min of solving in this script so far"
    print(f"Note: {used}. Keep to the cases that decide the answer "
          "(about 6 landings, a second material only on the worst, verify or Fine only on the final case).", file=sys.stderr)


def extremes(key=None):
    """Where each published field peaks: {field: dict(unit, max, max_at, min, min_at, face)} plus the
    largest deformation vector. Coordinates are mm on the displayed surface. key selects a stored run."""
    result = stored_result(key) if key else read("result.json")
    if not result:
        raise ValueError("No published result yet.")
    points = np.asarray(result["geometry"]["points"], float).reshape(-1, 3)
    triangles = np.asarray(result["geometry"]["triangles"], int).reshape(-1, 3)
    tags = np.asarray(result["geometry"]["tags"])
    node_face = np.zeros(len(points), int)
    node_face[triangles.ravel()] = np.repeat(tags, 3)
    out = {}
    for field in result["fields"]:
        values = np.asarray(field["values"], float)
        hi, lo = int(values.argmax()), int(values.argmin())
        row = dict(unit=field["unit"], max=float(values[hi]), max_at=points[hi].round(3).tolist(), max_face=int(node_face[hi]),
                   min=float(values[lo]), min_at=points[lo].round(3).tolist(), min_face=int(node_face[lo]))
        if "vector" in field:
            vectors = np.asarray(field["vector"], float).reshape(-1, 3)
            big = int(np.linalg.norm(vectors, axis=1).argmax())
            row.update(largest_motion=vectors[big].round(4).tolist(), largest_motion_at=points[big].round(3).tolist())
        out[field["name"]] = row
    return out


def help(kind=None):
    """Print the quick reference: study types, or one type's inputs, conditions and outputs."""
    print(sim_reference.help(kind))


def check(study):
    """Fast setup check without meshing: returns a list of problems (empty when the study is ready)."""
    errors, warnings = sim_reference.check(study)
    return errors + warnings


def run(study):
    """Run a study, persist it and return a compact summary for Python callers.

    An identical study (same geometry, settings and library) solved before is republished from
    simulation/cache instantly (checks.cached). Pass cache=False to force a fresh solve."""
    sim_progress.begin(study)
    started = time.time()
    try:
        summary = _run(study)
        summary["seconds"] = round(time.time() - started, 1)
    except BaseException:
        sim_progress.end(ok=False)
        raise
    ratio = summary["metrics"].get("Min strength ratio")
    global _solve_seconds
    _solve_seconds += summary.get("seconds", 0)
    budget = _budget()
    if budget and not summary["checks"].get("cached"):
        budget["seconds"] = budget.get("seconds", 0) + summary.get("seconds", 0)
        try:
            atomic(BUDGET, json.dumps(budget).encode())
        except OSError:
            pass
    if not _budget_noted and (_solve_seconds > 240 or (budget and budget.get("seconds", 0) > 0.7 * budget.get("limit", 360))):
        _note_budget(budget)
    text = f"ratio {ratio:.2f}" if isinstance(ratio, (int, float)) and np.isfinite(ratio) else ""
    sim_progress.end(ok=True, summary=", ".join(filter(None, [text, "reused" if summary["checks"].get("cached") else ""])))
    return summary


def _run(study):
    errors, warnings = sim_reference.check(study)
    if errors:
        kind = study.get("type")
        raise ValueError("Study setup problems (nothing was solved):\n- " + "\n- ".join(errors)
                         + (f"\nsim.help({kind!r}) lists the inputs." if kind in sim_reference.TYPES else ""))
    for warning in warnings:
        print("Note:", warning, file=sys.stderr)
    study = with_print_profile(study)
    part = study_parts(study)
    if study.get("revision") != fingerprint(part):
        raise ValueError("Geometry changed. Inspect the new part and select faces again.")
    key = _cache_key(study)
    hit = _cached(key, study)
    if hit:
        sim_progress.stage("Saving", detail="Same study as an earlier run: reused its result")
        return {k: hit[k] for k in ("metrics", "notes", "nodes", "elements", "checks")}
    budget = _budget()
    if budget and budget.get("seconds", 0) >= budget.get("limit", 360):
        raise ValueError(f"Solving budget for this question used ({budget['seconds'] / 60:.1f} min). Answer with the studies already run "
                         "(they are saved and reused) and offer the remaining cases to the user. Only if the user asked for a longer or "
                         "more thorough study, call sim.allow_more_solving(minutes).")
    if study["type"] not in (
        "Static","Flow","Mechanism","Insertion","PrintWarp","Shell","Airflow",
        "Modal",
        "Thermal",
        "Buckling",
        "Fatigue",
        "Drop",
        "Topology",
        "Motion",
        "Thermoelastic",
        "Harmonic","TimeHistory","RandomVibration",
        "Nonlinear",
        "Impact",
        "Plastic",
    ):
        raise ValueError("This study needs its custom Python script.")
    if study.get("adaptive") and not study.get("verify"):
        raise ValueError("Adaptive refinement requires verify=True.")
    if study.get("order", 2) not in (1, 2):
        raise ValueError("Element order must be 1 or 2.")
    if study["type"] == "Motion" and study.get("conditions"):
        raise ValueError("Use the hinge pivot, axis, torque and gravity for rigid motion.")
    resolution = study.get("mesh", "Balanced")
    verify = study.get("verify", False)
    if verify and (study["type"] != "Static" or study.get("order", 2) != 2):
        raise ValueError("Automatic mesh comparison requires quadratic Static.")
    levels = list(SIZES) if verify else [resolution]
    history = []
    refine = study.get("refine", [])
    for index, level in enumerate(levels):
        sim_progress.stage("Meshing", detail=f"{level} mesh {index + 1} of {len(levels)}" if verify else f"{level} mesh")
        if study.get("scale", 1) != 1 and study["type"] in ("Shell", "Airflow"):
            raise ValueError("Scale applies to solid studies. Export the part at full size for Shell or Airflow.")
        if study["type"] == "Shell":
            from simulation_shell import ShellMesh, solve as shell_solve

            m = ShellMesh(part, level, refine=refine)
            sim_progress.stage("Solving", detail=f"{len(m.t):,} shell elements")
            fields, metrics = shell_solve(m, study, material(study))
            break
        if study["type"] == "Airflow":
            from simulation_airflow import airflow

            m = Mesh(part, level, refine=refine, separate=True)
            sim_progress.stage("Solving", detail="Airflow")
            fields, metrics = airflow(m, study)
            break
        m = Mesh(part, level, refine=refine,separate=bool(study.get("contact") or study.get("contacts") or study["type"]=="Mechanism"),
                 scale=study.get("scale", 1))
        sim_progress.stage("Solving", detail=f"{len(m.t):,} elements" + (f", mesh {index + 1} of {len(levels)}" if verify else ""))
        if study["type"]!="Mechanism" and len(m.bodies) > 1 and not (study.get("bonded") or study.get("contact") or study.get("contacts")):
            raise ValueError("Confirm that all shared faces are bonded before using bonded=True.")
        if (study.get("bodyMaterials") or study.get("orthotropic")) and study["type"] not in ("Static", "Modal"):
            raise ValueError("Per-body or orthotropic materials require Static or Modal.")
        if study["type"] in ("Mechanism","Flow"):
            from simulation_systems import mechanism,flow
            fields,metrics=(flow if study["type"]=="Flow" else mechanism)(m,study)
        elif study["type"] == "Impact":
            from simulation_extras import impact

            fields, metrics = impact(m, study, material(study))
        elif study["type"] == "Motion":
            from simulation_extras import hinge

            fields, metrics = hinge(m, study, material(study))
        elif study["type"] == "Thermal":
            fields, metrics = thermal(m, study)
        elif study["type"] == "PrintWarp":
            from simulation_heat import warp

            fields, metrics = warp(m, study, material(study))
        else:
            fields, metrics = mechanics(m, study, material(study))
        if verify:
            history.append(
                dict(
                    mesh=level,
                    elements=len(m.t),
                    displacement=metrics["Displacement mm"],
                    stress=metrics["Peak stress MPa"],
                    away=m.checks.get("peakAway"),
                    point=m.checks["peakAt"],
                    refine=refine,
                )
            )
            if study.get("adaptive") and level == "Balanced":
                # Pick the surface triangle nearest the integration point with the highest stress.
                centroids = m.p[m.surface].mean(axis=1)
                nearest = np.linalg.norm(centroids - m.checks["peakAt"], axis=1).argmin()
                tag = next(
                    t for t, end in zip(m.tri, np.cumsum([len(v) for v in m.tri.values()])) if nearest < end
                )
                refine = sorted(set([*refine, tag]))
    if verify:
        study = dict(study, mesh=level)
        tolerance = number(study.get("tolerance", 5), "comparison tolerance %", 0.01, 20)
        checks = m.checks
        checks.update(history=history, tolerance=tolerance)
        for key in ("displacement", "stress"):
            changes = [100 * abs(a[key] / b[key] - 1) for a, b in zip(history, history[1:])]
            checks[key + "Change"] = max(changes)
        if any(b["elements"] <= a["elements"] for a, b in zip(history, history[1:])):
            checks["warning"] = "Mesh sizes did not consistently increase. Refinement is inconclusive."
        elif (checks["stressChange"] > tolerance and checks["displacementChange"] <= tolerance
              and all(h["away"] for h in history)
              and max(100 * abs(a["away"] / b["away"] - 1) for a, b in zip(history, history[1:])) <= tolerance):
            # Converged except for the singular peak at an idealized support.
            checks["awayChange"] = max(100 * abs(a["away"] / b["away"] - 1) for a, b in zip(history, history[1:]))
            checks["singularAtSupport"] = True
        elif checks["stressChange"] > tolerance or checks["displacementChange"] > tolerance:
            checks["warning"] = (
                "Mesh-sensitive result. Refine near the peak and check fixture edges before using the strength ratio."
            )
    if study.get("order", 2) == 1 and study["type"] in (
        "Static",
        "Nonlinear",
        "Plastic",
        "Thermoelastic",
        "Buckling",
        "Fatigue",
    ):
        m.checks["warning"] = "First-order tetrahedra may severely underestimate bending. Repeat with order 2."
    if verify:
        changes = [row["stress"] for row in history]
        if changes[0] < changes[1] < changes[2] and checks["stressChange"] > tolerance and checks.get("warning"):
            checks["warning"] += " Peak rose on both passes. Check for a stress singularity."
    if study.get("quality") or verify:
        worst = np.ones(len(m.p))
        np.minimum.at(worst, m.t.ravel(), np.repeat(m.quality, 4))
        fields.append(scalar_field("Mesh quality", "minSICN", worst[m.boundary], reverse=True))
    sim_progress.stage("Saving")
    result = publish(study, m, fields, metrics)
    _remember(key, result)
    return {k: result[k] for k in ("metrics", "notes", "nodes", "elements", "checks")}


def compare_designs(cases, *, minimum_ratio, maximum_mm, tolerance=5):
    """Screen a set of explicit CAD variants. Only rank mesh-checked, eligible cases."""
    minimum_ratio = number(minimum_ratio, "minimum strength ratio", 1)
    maximum_mm = number(maximum_mm, "displacement limit mm", 0)
    rows = []
    selected = None
    for case in cases:
        if case["type"] != "Static" or case.get("orthotropic"):
            raise ValueError("Compare isotropic static cases with independent verified face selections.")
        study = dict(case, verify=True, order=2, tolerance=tolerance)
        result = run(study)
        metrics, checks = result["metrics"], result["checks"]
        valid = not checks.get("warning") and not checks["poor"]
        eligible = (
            valid and metrics["Min strength ratio"] >= minimum_ratio and metrics["Displacement mm"] <= maximum_mm
        )
        row = dict(
            part=study["part"],
            title=study.get("title"),
            revision=study["revision"],
            eligible=bool(eligible),
            metrics=metrics,
            notes=result["notes"],
        )
        rows.append(row)
        if eligible and (selected is None or metrics["Mass g"] < selected[0]):
            selected = (metrics["Mass g"], study, len(rows) - 1)
    if not rows:
        raise ValueError("Supply at least one design.")
    if selected:
        run(selected[1])
    comparison = dict(
        cases=rows,
        selectedIndex=selected[2] if selected else None,
        minimumRatio=minimum_ratio,
        maximumMM=maximum_mm,
        tolerance=tolerance,
    )
    atomic(ROOT / "comparison.json", json.dumps(comparison, allow_nan=False, indent=2).encode())
    return comparison


def stored_result(key=None):
    latest = read("summary.json") or {}
    if key is None or key == latest.get("id"):
        return read("result.json")
    if len(key) != 32 or not key.isalnum():
        raise ValueError("Invalid run ID.")
    result = read("runs/" + key + ".json")
    if not result:
        raise ValueError("Run no longer available. Return to the latest result.")
    return result


def report(key=None):
    from simulation_report import render

    result = stored_result(key)
    if not result:
        raise ValueError("Ask Panda to run a study first.")
    path = ROOT / "report.pdf"
    if not part_file_exists(study_parts(result["study"])) or result["study"]["revision"] != fingerprint(
        study_parts(result["study"])
    ):
        result["notes"] = ["Archived run. The current part differs from this STEP revision.", *result["notes"]]
    atomic(path, render(result))
    return str(path)


def handle(req):
    if req["action"] == "report":
        return {"path": report(req.get("key"))}
    if req["action"] != "load":
        raise ValueError("Unknown viewer action.")
    history = read("history.json") or []
    latest = read("summary.json")
    if latest:
        history.insert(0, latest)
    result = stored_result(req.get("key"))
    study = result["study"] if req.get("key") else read("study.json")
    part = req.get("part") or (study or {}).get("part")
    if not part:
        raise ValueError("Select a part to view.")
    if study and study["part"] != part:
        study = None
    if result and result["study"] != study:
        result = None
    stale = bool(
        study
        and (not part_file_exists(study_parts(study)) or study["revision"] != fingerprint(study_parts(study)))
    )
    if stale and not result:
        study = None
    return dict(
        part=part,
        materials=materials(),
        study=study,
        stale=stale,
        history=history,
        result=result,
        preview=None if result else Mesh(study_parts(study) if study else part, "Coarse", False,separate=bool(study and (study.get("contact") or study.get("contacts") or study["type"]=="Mechanism"))).display(),
    )


def part_file_exists(part):
    if isinstance(part, list):
        return all(part_file_exists(name) for name in part)
    try:
        part_file(part)
        return True
    except ValueError:
        return False


if __name__ == "__main__":
    for line in sys.stdin:
        request = {}
        try:
            request = json.loads(line)
            reply = handle(request)
            print(json.dumps(dict(reply, id=request["id"]), allow_nan=False), flush=True)
        except Exception as error:
            print(json.dumps(dict(error=str(error), id=request.get("id"))), flush=True)
