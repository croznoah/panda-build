"""Design-for-manufacturing checks on a part's B-rep, for how it will be made.

    import dfm
    report = dfm.check(shape, "cnc")                 # 3-axis milling
    report = dfm.check(shape, "sheet")               # sheet metal: laser cut and bent
    report = dfm.check(shape, "molding", pull=(0, 0, 1))

panda.dfm(name, process) runs this on an exported part, prints each finding,
writes out/dfm.json and records a pass/fail requirement. Each finding is
{"check", "severity": "error" | "warn", "message", "value", "limit", "at": [x, y, z]}.
Errors are what the process can't make as drawn; warnings cost money or quality.
"""
import math

from build123d import Axis, GeomType, Vector

PROCESSES = {
    "cnc": {
        "tool_radius": 1.0,    # smallest end mill radius worth planning on (a 2 mm cutter)
        "min_wall": 0.8,       # metal; plastics want about 1.5
        "depth_per_radius": 12, # a corner deeper than this many radii needs a long-reach tool
        "hole_depth_ratio": 10, # drilled hole depth / diameter beyond which drilling gets hard
        "axis": (0, 0, 1),     # spindle direction for the main setup
    },
    "sheet": {
        "thickness": None,     # measured from the part when not given
        "bend_radius": None,   # minimum inside bend radius, default = thickness
        "hole_edge": 2.0,      # hole edge to part edge, in thicknesses
        "min_hole": 1.0,       # smallest hole diameter, in thicknesses
    },
    "molding": {
        "pull": (0, 0, 1),     # the direction the mould opens
        "draft": 1.0,          # minimum draft on walls along the pull, degrees
        "min_wall": 1.0,
        "max_wall": 4.0,
        "uniformity": 1.6,     # thickest / thinnest wall section
        "corner_radius": 0.5,  # minimum inside corner radius, mm
    },
}
ALIASES = {"machining": "cnc", "milling": "cnc", "mill": "cnc", "sheet metal": "sheet", "sheetmetal": "sheet", "laser": "sheet",
           "injection": "molding", "injection molding": "molding", "moulding": "molding", "mold": "molding", "mould": "molding"}


def _v(p):
    return [round(p.X, 2), round(p.Y, 2), round(p.Z, 2)]


def _edge_faces(shape):
    """Each edge of the solid with the two faces that meet at it."""
    seen = {}
    for face in shape.faces():
        for edge in face.edges():
            seen.setdefault(edge, (edge, []))[1].append(face)
    return [(edge, faces[0], faces[1]) for edge, faces in seen.values() if len(faces) == 2]


def _concave(edge, f1, f2):
    """True when the two faces meet at edge in an inside corner (the material wraps
    more than half way round it); None for a smooth (tangent) join."""
    try:
        p = edge.position_at(0.5)
        t = edge.tangent_at(0.5)
        n1, n2 = f1.normal_at(p), f2.normal_at(p)
    except Exception:
        return None
    if n1.cross(n2).length < 0.05:
        return None
    d1 = t.cross(n1).normalized()
    step = max(0.02, min(0.2, edge.length * 0.05))
    if f1.distance_to(p + d1 * step) > step * 0.2:
        d1 = -d1
    return d1.dot(n2) > 1e-6


def _thickness(shape, p, n, reach=200.0):
    """Material straight in from a surface point p with outward normal n, or None."""
    n = n.normalized()
    start = p - n * 1e-3
    try:
        hits = shape.find_intersection_points(Axis(start, -n))
    except Exception:
        return None
    best = None
    for item in hits:
        q = item[0] if isinstance(item, tuple) else item
        d = (q - start).dot(-n)
        if 2e-3 < d < reach and (best is None or d < best):
            best = d
    return None if best is None else best + 1e-3


def _samples(face, n=3):
    """Points on a face from an n x n grid of its parameters, kept where they land on it."""
    out = []
    for i in range(n):
        for j in range(n):
            u, v = (i + 0.5) / n, (j + 0.5) / n
            try:
                p = face.position_at(u, v)
                if face.distance_to(p) < 1e-3:
                    out.append(p)
            except Exception:
                pass
    if not out:
        try:
            out.append(face.center())
        except Exception:
            pass
    return out


def _walls(shape, faces, limit=240):
    """(thickness, point) samples across the part's faces. A ray from a face much
    narrower than the depth it measures runs along a wall (from a rim or a cut
    edge), not through it, so it is left out."""
    found = []
    for face in faces[:limit]:
        try:
            wide = 4 * face.area / max(1e-9, sum(e.length for e in face.outer_wire().edges()))
        except Exception:
            wide = float("inf")
        for p in _samples(face):
            try:
                t = _thickness(shape, p, face.normal_at(p))
            except Exception:
                t = None
            if t is not None and t <= 1.5 * wide:
                found.append((t, p))
    return found


def _axis_point(face):
    """The point on a cylindrical face's axis level with the face's middle."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface

    ax = BRepAdaptor_Surface(face.wrapped).Cylinder().Axis()
    d = Vector(ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z())
    o = Vector(ax.Location().X(), ax.Location().Y(), ax.Location().Z())
    bb = face.bounding_box()
    mid = Vector((bb.min.X + bb.max.X) / 2, (bb.min.Y + bb.max.Y) / 2, (bb.min.Z + bb.max.Z) / 2)
    return o + d * (mid - o).dot(d)


def _cyl(face):
    """(radius, axis direction, concave) for a cylindrical face."""
    try:
        from OCP.BRepAdaptor import BRepAdaptor_Surface

        cyl = BRepAdaptor_Surface(face.wrapped).Cylinder()
        r = cyl.Radius()
        ax = cyl.Axis()
        d = Vector(ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z())
        o = Vector(ax.Location().X(), ax.Location().Y(), ax.Location().Z())
        p = face.center()
        radial = (p - o) - d * (p - o).dot(d)
        concave = face.normal_at(p).dot(radial) < 0
        return r, d, concave
    except Exception:
        return None


def _full(face, d):
    """True when a cylindrical face goes all the way round (a hole or a boss)."""
    try:
        from OCP.BRepTools import BRepTools

        umin, umax, _, _ = BRepTools.UVBounds_s(face.wrapped)
        return umax - umin > 2 * math.pi - 1e-3
    except Exception:
        return False


def _height_along(face, d):
    bb = face.bounding_box()
    ext = Vector(bb.size.X, bb.size.Y, bb.size.Z)
    return abs(ext.X * d.X) + abs(ext.Y * d.Y) + abs(ext.Z * d.Z)


def _cnc(shape, o, found):
    axis = Vector(*o["axis"]).normalized()
    faces = shape.faces()
    # Sharp inside corners along the cutter: a round tool leaves its radius there.
    sharp = []
    for edge, f1, f2 in _edge_faces(shape):
        if edge.geom_type != GeomType.LINE or abs(edge.tangent_at(0.5).dot(axis)) < 0.98:
            continue
        if _concave(edge, f1, f2):
            sharp.append(edge)
    if sharp:
        e = min(sharp, key=lambda e: -e.length)
        found.append({"check": "inside corners", "severity": "error", "value": 0, "limit": o["tool_radius"],
                      "message": f"{len(sharp)} sharp inside corner{'s' if len(sharp) > 1 else ''} along the cutter axis: an end mill leaves at least r{o['tool_radius']:g}. Round them (fillet the vertical edges) or plan for EDM.",
                      "at": _v(e.position_at(0.5))})
    small, deep = [], []
    holes = []
    for face in faces:
        if face.geom_type != GeomType.CYLINDER:
            continue
        info = _cyl(face)
        if not info:
            continue
        r, d, concave = info
        if not concave:
            continue
        h = _height_along(face, d)
        if _full(face, d):
            holes.append((face, r, d, h))
            continue
        if abs(d.dot(axis)) > 0.98:
            if r < o["tool_radius"] - 1e-6:
                small.append((face, r))
            elif h > o["depth_per_radius"] * r:
                deep.append((face, r, h))
    if small:
        f, r = min(small, key=lambda x: x[1])
        found.append({"check": "inside corners", "severity": "error", "value": round(r, 3), "limit": o["tool_radius"],
                      "message": f"{len(small)} inside corner radi{'i' if len(small) > 1 else 'us'} below the r{o['tool_radius']:g} tool (smallest r{r:.2f}). Make them r{o['tool_radius']:g} or more.",
                      "at": _v(f.center())})
    if deep:
        f, r, h = max(deep, key=lambda x: x[2] / x[1])
        found.append({"check": "pocket depth", "severity": "warn", "value": round(h / r, 1), "limit": o["depth_per_radius"],
                      "message": f"A {h:.1f} mm deep corner at r{r:.2f} needs a long, slow tool ({h / r:.0f}× its radius). A bigger corner radius or a shallower pocket cuts faster.",
                      "at": _v(f.center())})
    for face, r, d, h in holes:
        if h > o["hole_depth_ratio"] * 2 * r:
            found.append({"check": "hole depth", "severity": "warn", "value": round(h / (2 * r), 1), "limit": o["hole_depth_ratio"],
                          "message": f"Ø{2 * r:.2f} hole {h:.1f} mm deep ({h / (2 * r):.0f}× its diameter): deep drilling. Keep holes under {o['hole_depth_ratio']}× diameter or drill from both sides.",
                          "at": _v(face.center())})
    # Faces no 3-axis setup reaches: tilted to every machine axis.
    tilted = []
    for face in faces:
        if face.geom_type != GeomType.PLANE:
            continue
        n = face.normal_at(face.center())
        if max(abs(n.X), abs(n.Y), abs(n.Z)) < 0.995:
            tilted.append(face)
    if tilted:
        area = sum(f.area for f in tilted)
        found.append({"check": "setups", "severity": "warn", "value": len(tilted), "limit": 0,
                      "message": f"{len(tilted)} flat face{'s' if len(tilted) > 1 else ''} at an angle to every axis ({area:.0f} mm²): each needs a tilted setup, a 5-axis machine or ball-end finishing. A chamfer tool cuts small 45° bevels in the main setup.",
                      "at": _v(tilted[0].center())})
    walls = _walls(shape, faces)
    thin = [(t, p) for t, p in walls if t < o["min_wall"]]
    if thin:
        t, p = min(thin, key=lambda x: x[0])
        found.append({"check": "thin walls", "severity": "error" if t < o["min_wall"] / 2 else "warn", "value": round(t, 3), "limit": o["min_wall"],
                      "message": f"Wall {t:.2f} mm thin (under {o['min_wall']:g} mm): it chatters and bends while cut.",
                      "at": _v(p)})


def _sheet(shape, o, found):
    faces = shape.faces()
    planes = [f for f in faces if f.geom_type == GeomType.PLANE]
    t = o["thickness"]
    if t is None:
        # The most common thickness across the flat faces.
        values = sorted(round(w, 2) for w, _ in _walls(shape, planes))
        t = max(set(values), key=values.count) if values else None
    if not t:
        found.append({"check": "thickness", "severity": "error", "value": None, "limit": None, "message": "No sheet thickness found: is this a sheet metal part?", "at": None})
        return t
    # Measure through the sheet only: the narrow cut edges (about t wide) read in-plane widths.
    width = lambda f: 2 * f.area / max(1e-9, sum(e.length for e in f.outer_wire().edges()))
    sheets = [f for f in planes if width(f) > 2.5 * t]
    walls = _walls(shape, sheets)
    off = [(w, p) for w, p in walls if abs(w - t) > max(0.02, 0.03 * t)]
    # Through-the-sheet samples only: ones that hit the far side of a flange read the flange's width.
    off = [(w, p) for w, p in off if w < 4 * t]
    if off:
        w, p = max(off, key=lambda x: abs(x[0] - t))
        found.append({"check": "uniform thickness", "severity": "error", "value": round(w, 3), "limit": t,
                      "message": f"Material is {w:.2f} mm here but {t:.2f} mm elsewhere: sheet metal is one thickness throughout.",
                      "at": _v(p)})
    bend_min = o["bend_radius"] if o["bend_radius"] is not None else t
    tight = []
    holes = []
    for face in faces:
        if face.geom_type != GeomType.CYLINDER:
            continue
        info = _cyl(face)
        if not info:
            continue
        r, d, concave = info
        if _full(face, d):
            if concave:
                holes.append((face, r))
            continue
        if concave and r < bend_min - 1e-6:
            tight.append((face, r))
    sharp = [e for e, f1, f2 in _edge_faces(shape) if e.geom_type == GeomType.LINE and _concave(e, f1, f2)]
    if sharp:
        found.append({"check": "bend radius", "severity": "error", "value": 0, "limit": bend_min,
                      "message": f"{len(sharp)} sharp inside bend{'s' if len(sharp) > 1 else ''} (no radius): a press brake bends round a radius. Give the inside r{bend_min:g} or more, the outside r + thickness.",
                      "at": _v(sharp[0].position_at(0.5))})
    if tight:
        f, r = min(tight, key=lambda x: x[1])
        found.append({"check": "bend radius", "severity": "error", "value": round(r, 3), "limit": bend_min,
                      "message": f"Inside bend radius r{r:.2f} is under r{bend_min:g} (the sheet thickness): it cracks on the outside of the bend.",
                      "at": _v(f.center())})
    outline = [e for f in planes for e in f.outer_wire().edges()] if planes else []
    for face, r in holes:
        if 2 * r < o["min_hole"] * t - 1e-6:
            found.append({"check": "hole size", "severity": "warn", "value": round(2 * r, 3), "limit": round(o["min_hole"] * t, 3),
                          "message": f"Ø{2 * r:.2f} hole is smaller than the sheet is thick ({t:.2f} mm): punched holes tear; laser them or open them up.",
                          "at": _v(face.center())})
        try:
            c = _axis_point(face)
        except Exception:
            c = face.center()
        near = None
        info = _cyl(face)
        h = _height_along(face, info[1]) if info else 0
        ends = [c + info[1] * (h / 2), c - info[1] * (h / 2)] if info else [c]
        for e in outline:
            try:
                dist = min(e.distance_to(q) for q in ends)
            except Exception:
                continue
            if dist > r + 1e-3 and (near is None or dist < near):
                near = dist
        if near is not None and near - r < o["hole_edge"] * t - 1e-6:
            found.append({"check": "hole to edge", "severity": "warn", "value": round(near - r, 3), "limit": round(o["hole_edge"] * t, 3),
                          "message": f"Hole edge {near - r:.2f} mm from the part edge (want {o['hole_edge']:g}× thickness, {o['hole_edge'] * t:.2f} mm): it distorts when cut or bent.",
                          "at": _v(c)})
    return t


def _molding(shape, o, found):
    pull = Vector(*o["pull"]).normalized()
    faces = shape.faces()
    sin_draft = math.sin(math.radians(o["draft"]))
    undrafted = []
    for face in faces:
        if face.geom_type not in (GeomType.PLANE, GeomType.CYLINDER):
            continue
        try:
            n = face.normal_at(face.center())
        except Exception:
            continue
        if abs(n.dot(pull)) < sin_draft - 1e-6:
            undrafted.append(face)
    if undrafted:
        area = sum(f.area for f in undrafted)
        f = max(undrafted, key=lambda f: f.area)
        found.append({"check": "draft", "severity": "error", "value": round(area, 1), "limit": o["draft"],
                      "message": f"{len(undrafted)} wall{'s' if len(undrafted) > 1 else ''} along the pull with under {o['draft']:g}° draft ({area:.0f} mm²): parts stick and drag in the mould. Taper them (build123d: extrude(..., taper=1) or draft()).",
                      "at": _v(f.center())})
    # Undercuts: a face that looks along the pull but has the part in its way.
    trapped = []
    for face in faces:
        try:
            p = face.center()
            n = face.normal_at(p)
        except Exception:
            continue
        k = n.dot(pull)
        if abs(k) < 0.1 or face.distance_to(p) > 1e-3:
            continue
        way = pull * (1 if k > 0 else -1)
        try:
            hits = shape.find_intersection_points(Axis(p + way * 1e-3, way))
        except Exception:
            continue
        if any(((q[0] if isinstance(q, tuple) else q) - p).dot(way) > 2e-3 for q in hits):
            trapped.append(face)
    if trapped:
        found.append({"check": "undercuts", "severity": "error", "value": len(trapped), "limit": 0,
                      "message": f"{len(trapped)} face{'s' if len(trapped) > 1 else ''} hidden from both mould halves (undercuts): they need side actions or lifters. Open them along the pull or move the feature.",
                      "at": _v(trapped[0].center())})
    walls = [(t, p) for t, p in _walls(shape, faces) if t < 4 * o["max_wall"]]
    if walls:
        thin = min(walls, key=lambda x: x[0])
        thick = max(walls, key=lambda x: x[0])
        if thin[0] < o["min_wall"]:
            found.append({"check": "thin walls", "severity": "error", "value": round(thin[0], 3), "limit": o["min_wall"],
                          "message": f"Wall {thin[0]:.2f} mm: plastic won't fill under {o['min_wall']:g} mm.", "at": _v(thin[1])})
        if thick[0] > o["max_wall"]:
            found.append({"check": "thick walls", "severity": "warn", "value": round(thick[0], 3), "limit": o["max_wall"],
                          "message": f"Section {thick[0]:.2f} mm thick (over {o['max_wall']:g} mm): it sinks and voids as it cools. Core it out to an even wall with ribs.",
                          "at": _v(thick[1])})
        if thin[0] > 0 and thick[0] / thin[0] > o["uniformity"] and thick[0] <= 4 * o["max_wall"]:
            found.append({"check": "wall uniformity", "severity": "warn", "value": round(thick[0] / thin[0], 2), "limit": o["uniformity"],
                          "message": f"Walls run from {thin[0]:.2f} to {thick[0]:.2f} mm ({thick[0] / thin[0]:.1f}×): uneven cooling warps the part. Keep walls within {o['uniformity']:g}× of each other.",
                          "at": _v(thick[1])})
    sharp = []
    for edge, f1, f2 in _edge_faces(shape):
        if edge.geom_type == GeomType.LINE and _concave(edge, f1, f2):
            sharp.append(edge)
    if sharp:
        found.append({"check": "inside corners", "severity": "warn", "value": len(sharp), "limit": o["corner_radius"],
                      "message": f"{len(sharp)} sharp inside corner{'s' if len(sharp) > 1 else ''}: they concentrate stress and block flow. Round them to r{o['corner_radius']:g} or more (half the wall is a good rule).",
                      "at": _v(sharp[0].position_at(0.5))})


def check(shape, process="cnc", **options):
    """Run the checks for process ("cnc", "sheet" or "molding") on a solid. options
    override PROCESSES[process]. Returns {"process", "options", "findings", "passed"}."""
    process = ALIASES.get(str(process).lower().strip(), str(process).lower().strip())
    if process not in PROCESSES:
        raise ValueError(f"process must be one of {sorted(PROCESSES)}")
    unknown = set(options) - set(PROCESSES[process])
    if unknown:
        raise ValueError(f"unknown {process} options {sorted(unknown)}; known: {sorted(PROCESSES[process])}")
    o = {**PROCESSES[process], **options}
    found = []
    extra = {}
    if process == "cnc":
        _cnc(shape, o, found)
    elif process == "sheet":
        extra["thickness"] = _sheet(shape, o, found)
    else:
        _molding(shape, o, found)
    found.sort(key=lambda f: f["severity"] != "error")
    return {"process": process, "options": {k: v for k, v in o.items()}, "findings": found,
            "passed": not any(f["severity"] == "error" for f in found), **extra}
