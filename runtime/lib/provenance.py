"""Features inside a part, and which feature made each face.

A part file splits its build() into named steps:

    @panda.feature
    def body():
        \"\"\"Drafted outer shell.\"\"\"
        return extrude(...)

    @panda.feature
    def lip(shape):
        return shape + ...

    @panda.feature
    def fillets(shape):
        return panda.fillet(shape, panda.edges_between(shape, "lip", "body"), 1)

    def build():
        return panda.chain(body, lip, fillets)

chain() caches every step on its own. A step's key is its own source, the helpers
it calls, the params.py values it reads and the key of the step before it, so an
edit to the last fillet rebuilds only that fillet.

While the chain runs, every face is owned by the step that first made its surface.
A face keeps its owner when later steps trim or split it, because a cut or a union
keeps the surface a face lies on. faces_of(), edges_of() and edges_between() select
by owner, so a selection stays right when a dimension changes. The owners are saved
with the part, so the app can tell which step made a face the user clicks.
"""
import ast
import hashlib
import inspect
import json
import os
import sys
import time

# ---------------------------------------------------------------------------
# Face fingerprints: the surface a face lies on, in model coordinates
# ---------------------------------------------------------------------------


def _r(v, n=3):
    v = round(float(v), n)
    return 0.0 if v == 0 else v


def _axis(ax):
    """An unoriented axis: direction (sign fixed) and the point on it nearest the origin."""
    d, p = ax.Direction(), ax.Location()
    dx, dy, dz = d.X(), d.Y(), d.Z()
    if (round(dx, 6), round(dy, 6), round(dz, 6)) < (0, 0, 0):
        dx, dy, dz = -dx, -dy, -dz
    t = p.X() * dx + p.Y() * dy + p.Z() * dz
    return (_r(dx, 4), _r(dy, 4), _r(dz, 4), _r(p.X() - t * dx), _r(p.Y() - t * dy), _r(p.Z() - t * dz))


def fingerprint(face):
    """A short string naming the surface the face lies on. The same after a cut or a
    union trims the face, different when a dimension moves it."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere, GeomAbs_Torus

    wrapped = getattr(face, "wrapped", face)
    try:
        a = BRepAdaptor_Surface(wrapped)
        t = a.GetType()
        if t == GeomAbs_Plane:
            pl = a.Plane()
            n, o = pl.Axis().Direction(), pl.Location()
            nx, ny, nz = n.X(), n.Y(), n.Z()
            if (round(nx, 6), round(ny, 6), round(nz, 6)) < (0, 0, 0):
                nx, ny, nz = -nx, -ny, -nz
            key = ("plane", _r(nx, 4), _r(ny, 4), _r(nz, 4), _r(nx * o.X() + ny * o.Y() + nz * o.Z()))
        elif t == GeomAbs_Cylinder:
            c = a.Cylinder()
            key = ("cyl", _r(c.Radius())) + _axis(c.Axis())
        elif t == GeomAbs_Cone:
            c = a.Cone()
            apex = c.Apex()
            key = ("cone", _r(abs(c.SemiAngle()), 4), _r(apex.X()), _r(apex.Y()), _r(apex.Z())) + _axis(c.Axis())[:3]
        elif t == GeomAbs_Sphere:
            c = a.Sphere()
            p = c.Location()
            key = ("sphere", _r(c.Radius()), _r(p.X()), _r(p.Y()), _r(p.Z()))
        elif t == GeomAbs_Torus:
            c = a.Torus()
            key = ("torus", _r(c.MajorRadius()), _r(c.MinorRadius())) + _axis(c.Axis())
        else:
            # Free-form: points on the untrimmed surface, which trimming leaves alone.
            s = BRep_Tool.Surface_s(wrapped)
            u0, u1, v0, v1 = (max(-1e3, min(1e3, x)) for x in s.Bounds())
            pts = []
            for fu, fv in ((0.17, 0.23), (0.61, 0.41), (0.37, 0.83)):
                p = s.Value(u0 + fu * (u1 - u0), v0 + fv * (v1 - v0))
                pts += [_r(p.X(), 2), _r(p.Y(), 2), _r(p.Z(), 2)]
            key = ("surface", int(t)) + tuple(pts)
    except Exception:
        return "unknown"
    return "|".join(str(k) for k in key)


def face_kind(fp):
    return fp.split("|", 1)[0]


def nearest(fp, keys, tol=0.02):
    """The saved fingerprint fp stands for: itself, or the one clearly closest within
    tol (a STEP round trip can move the last digit). None when two differ by about
    as much, since then the click could be either."""
    if fp in keys:
        return fp
    kind, _, rest = fp.partition("|")
    try:
        mine = [float(v) for v in rest.split("|")]
    except ValueError:
        return None
    scored = []
    for other in keys:
        k, _, r = other.partition("|")
        if k != kind:
            continue
        try:
            vals = [float(v) for v in r.split("|")]
        except ValueError:
            continue
        if len(vals) != len(mine):
            continue
        d = max((abs(a - b) for a, b in zip(mine, vals)), default=0.0)
        if d <= tol:
            scored.append((d, other))
    if not scored:
        return None
    scored.sort()
    if len(scored) > 1 and scored[1][0] <= max(2 * scored[0][0], 1e-6):
        return None
    return scored[0][1]


def lookup(fp, owners, tol=0.02):
    """The owner of a fingerprint in a saved map (see nearest)."""
    key = nearest(fp, owners, tol)
    return owners.get(key) if key else None


# ---------------------------------------------------------------------------
# Owners: which feature made each face
# ---------------------------------------------------------------------------

_owners = None  # fingerprint -> feature name, while a chain runs
_current = None  # the feature now running (its new faces belong to it)
_tags = None  # fingerprint -> tag (panda.tag), while a chain runs
_pending_tags = {}  # fingerprints of pieces tagged in the running feature -> tag


def tag(piece, name):
    """Name one piece inside a feature, so it can be told apart from its siblings:
        for i, (x, y) in enumerate(spots):
            shape -= panda.tag(Pos(x, y, 0) * Cylinder(r, 50), f"hole_{i + 1}")
    The faces the piece leaves on the part carry the tag: a click names it
    ("feature holes, hole_3") and faces_of(shape, "holes", tag="hole_3") selects them.
    A tag belongs to a surface: when two pieces leave faces on the same plane or
    cylinder (a left and right rib side by side), those faces get no tag rather
    than the wrong one. Returns the piece unchanged."""
    shape = getattr(piece, "part", piece)
    if _owners is not None:
        for f in shape.faces():
            fp = fingerprint(f)
            _pending_tags[fp] = str(name) if _pending_tags.get(fp, str(name)) == str(name) else None
    return piece


def _signature(face):
    """What a face is, ignoring where it is: a copy (mirrored, moved, patterned)
    has the same signature as its source."""
    fp = fingerprint(face)
    kind, _, rest = fp.partition("|")
    vals = rest.split("|")
    intrinsic = {"cyl": vals[:1], "cone": vals[:1], "sphere": vals[:1], "torus": vals[:2]}.get(kind, [])
    try:
        area = round(face.area, 1)
    except Exception:
        area = None
    return (kind, *intrinsic, area)


def _owner_of(face, owners=None):
    owners = _owners if owners is None else owners
    fp = fingerprint(face)
    return owners.get(fp, _current) if owners is not None else None


_states = {}  # TShape of a shape panda.state returned -> its (owners, tags), most recent last


def _owners_of_state(shape):
    """In a script that loaded several parts with panda.state, select on each by its
    own features, not just the last one loaded."""
    global _owners, _tags
    if _current is not None:  # inside a running feature
        return
    try:
        kept = _states.get(getattr(shape, "part", shape).wrapped.TShape())
    except Exception:
        kept = None
    if kept is not None:
        _owners, _tags = kept


def _need_owners(fn):
    if _owners is None:
        raise RuntimeError(
            f"panda.{fn}() works inside a feature run by panda.chain(...): it selects faces by the feature that made them. "
            f"To try it in a script, load the part first: shape = panda.state(\"lid\", upto=\"hinge_lug\"), then panda.{fn}(shape, ...). "
            "Outside features use panda.new_edges, panda.edges_near or panda.faces_facing."
        )


def state(part, upto=None):
    """For trying things in a script: the part's solid as it stands after feature
    `upto` (all of them by default), from the cache where it can be. Afterwards
    faces_of / edges_of / edges_between work on it as inside the next feature:
        s = panda.state("lid", upto="hinge_lug")
        print(len(panda.edges_between(s, "hinge_lug", "cap", kind="concave")))
    It reads params.py as it is: to try other values, edit params.py (or run
    python -m sweep), since assigning params.X in a script does not reach the part."""
    global _probe, _owners, _tags, _current
    import panda

    _probe = {"upto": upto, "shape": None}
    try:
        panda._build_part(part, {})
        shape = _probe["shape"]
    finally:
        keep = _probe
        _probe = None
    if shape is None:
        raise ValueError(f"panda.state('{part}'): parts/{part}.py does not build with panda.chain(...)")
    _owners, _tags, _current = keep["owners"], keep["tags"], None
    try:
        _states.pop(shape.wrapped.TShape(), None)
        _states[shape.wrapped.TShape()] = (_owners, _tags)
        while len(_states) > 16:
            _states.pop(next(iter(_states)))
    except Exception:
        pass
    return shape


def _names(names):
    if isinstance(names, str):
        return {names}
    return set(names)


def _check_names(fn, wanted):
    known = set(_owners.values()) | ({_current} if _current else set())
    unknown = sorted(wanted - known)
    if unknown:
        raise ValueError(f"panda.{fn}(): no feature named {', '.join(map(repr, unknown))} made a face of this shape. Features so far: {', '.join(sorted(known))}")


def faces_of(shape, features, facing=None, within=5.0, tag=None):
    """Faces made by a feature (or any of several): faces_of(shape, "lip").
    facing=(0, 0, 1) keeps those whose outward normal points that way (within
    `within` degrees): faces_of(shape, "cap", facing=(0, 0, 1)).edges() is the
    outline of the cap's top, however its size changes."""
    from build123d import ShapeList, Vector

    _owners_of_state(shape)
    _need_owners("faces_of")
    wanted = _names(features)
    _check_names("faces_of", wanted)
    shape = getattr(shape, "part", shape)
    out = [f for f in shape.faces() if _owner_of(f) in wanted]
    if tag is not None:
        tags = {**(_tags or {}), **_pending_tags}
        out = [f for f in out if tags.get(fingerprint(f)) == str(tag)]
    if facing is not None:
        d = Vector(facing).normalized()
        kept = []
        for f in out:
            try:
                if f.normal_at(f.center()).get_angle(d) <= within:
                    kept.append(f)
            except Exception:
                pass
        out = kept
    return ShapeList(out)


def _edge_faces(shape):
    """Each edge of shape with the faces it bounds."""
    from build123d import Edge, Face
    from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as EdgeFaces
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS

    m = EdgeFaces()
    TopExp.MapShapesAndAncestors_s(shape.wrapped, TopAbs_EDGE, TopAbs_FACE, m)
    out = []
    for raw in shape.edges():
        if not m.Contains(raw.wrapped):
            continue
        faces = [Face(TopoDS.Face(f)) for f in m.FindFromKey(raw.wrapped)]
        out.append((Edge(raw.wrapped), faces))
    return out


def _into(face, p, tangent, step):
    """The direction from p (on an edge of face) that runs into the face, square to the edge."""
    from build123d import Vector

    n = face.normal_at(p)
    c = n.cross(tangent)
    if c.length < 1e-9:
        return None
    c = c.normalized()
    ahead, back = p + c * step, p - c * step
    return c if face.distance_to(ahead) <= face.distance_to(back) else c * -1


def edge_kind(shape, edge, faces, step=None):
    """"concave" (an inside corner: the seam to round over), "convex" (an outside
    corner) or "smooth" (tangent faces). step: how far to probe into a face, worked
    out from shape's size when not given."""
    try:
        p = edge.position_at(0.5)
        t = edge.tangent_at(0.5)
        if len(faces) < 2:
            return "smooth"
        a, b = faces[0], faces[1]
        na, nb = a.normal_at(p), b.normal_at(p)
        if na.get_angle(nb) < 2:
            return "smooth"
        step = step or _probe_step(shape)
        into_b = _into(b, p, t, step)
        if into_b is None:
            return "smooth"
        # Face b runs off away from the edge; at an inside corner it rises above
        # face a (along a's outward normal), at an outside corner it drops below.
        return "concave" if na.dot(into_b) > 0 else "convex"
    except Exception:
        return "smooth"


def _probe_step(shape):
    return max(1e-3, min(0.05, shape.bounding_box().diagonal * 1e-4))


def sharp_edges(shape, exclude=(), kind=None):
    """Edges where two faces meet at a corner, not rounded off or tangent: what
    "round all the sharp edges" leaves to do, or proof none are left. Fast on any
    part, so a model.py check can use it:
        panda.requirement("Sharp edges left", len(panda.sharp_edges(s, exclude="bolt_hole")), "==", 0, "edges")
    exclude: features whose edges stay sharp on purpose (a screw seat); needs a shape
    from panda.state or a running feature. kind="concave" or "convex" keeps one sort."""
    from build123d import ShapeList

    if kind not in (None, "concave", "convex"):
        raise ValueError('kind must be "concave", "convex" or None')
    shape = getattr(shape, "part", shape)
    skip = _names(exclude) if exclude else set()
    if skip:
        _owners_of_state(shape)
        _need_owners("sharp_edges")
        _check_names("sharp_edges", skip)
    step = _probe_step(shape)
    out = []
    for e, faces in _edge_faces(shape):
        if skip and any(_owner_of(f) in skip for f in faces):
            continue
        k = edge_kind(shape, e, faces, step)
        if k != "smooth" and (kind is None or k == kind):
            out.append(e)
    return ShapeList(out)


def _by_kind(shape, pairs, kind):
    if kind is None:
        return [e for e, _faces in pairs]
    if kind not in ("concave", "convex"):
        raise ValueError('kind must be "concave", "convex" or None')
    step = _probe_step(shape)
    return [e for e, faces in pairs if edge_kind(shape, e, faces, step) == kind]


def edges_of(shape, features, kind=None):
    """Edges of the faces a feature made (the rim, seams and outline of that feature).
    kind="concave" keeps inside corners, kind="convex" outside ones."""
    from build123d import ShapeList

    _owners_of_state(shape)
    _need_owners("edges_of")
    wanted = _names(features)
    _check_names("edges_of", wanted)
    shape = getattr(shape, "part", shape)
    pairs = [(e, faces) for e, faces in _edge_faces(shape) if any(_owner_of(f) in wanted for f in faces)]
    return ShapeList(_by_kind(shape, pairs, kind))


def edges_between(shape, a, b, kind=None):
    """Edges where faces of feature a meet faces of feature b: the seam to fillet
    where a boss meets a plate, a rib meets a wall. Stays right when sizes change.
        fillet(shape, edges_between(shape, "boss", "plate"), 2)
    kind="concave" keeps only inside corners (the seam itself) when a face of one
    lies flush with the other, so their outline edges also touch."""
    from build123d import ShapeList

    _owners_of_state(shape)
    _need_owners("edges_between")
    wa, wb = _names(a), _names(b)
    _check_names("edges_between", wa | wb)
    shape = getattr(shape, "part", shape)
    pairs = []
    for e, faces in _edge_faces(shape):
        owners = {_owner_of(f) for f in faces}
        if owners & wa and owners & wb:
            pairs.append((e, faces))
    return ShapeList(_by_kind(shape, pairs, kind))


def owners_for(shape, owners):
    """[(face, feature or None)] for a shape, from a saved fingerprint map."""
    shape = getattr(shape, "part", shape)
    return [(f, owners.get(fingerprint(f))) for f in shape.faces()]


# ---------------------------------------------------------------------------
# Features and the chain
# ---------------------------------------------------------------------------


def feature(fn):
    """Marks a step of a part's build: a function that makes the first solid (no
    argument) or takes the solid so far and returns the next one. Run them with
    panda.chain(first, second, ...)."""
    fn._panda_feature = True
    return fn


_context = {"part": None, "file": None, "overrides": {}}  # set by panda.part for the part being built
_probe = None  # set by state(): {"upto": feature or None, "shape": result}
_last_trace = None  # the last chain's trace, read by panda after a part builds


def _source_info(path):
    """Top-level definitions of a part file: name -> (source, names it uses), plus
    the names of feature functions. Imports and build() are left out, so adding an
    import or a step to the chain does not invalidate the steps before."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    tree = ast.parse(text)
    defs, features = {}, set()
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names = [node.name]
            if node.name == "build":
                continue
            if any(_is_feature_decorator(d) for d in getattr(node, "decorator_list", [])):
                features.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)]
        else:
            names = [f"_stmt{len(defs)}"]
        used = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
        src = ast.get_source_segment(text, node) or ""
        for name in names:
            prev = defs.get(name)
            defs[name] = ((prev[0] + "\n" if prev else "") + src, (prev[1] if prev else set()) | used)
    return defs, features


def _is_feature_decorator(d):
    return (isinstance(d, ast.Attribute) and d.attr == "feature") or (isinstance(d, ast.Name) and d.id == "feature")


def _closure(start, defs, features):
    """Source and names of a definition and every top-level helper or constant it
    uses, followed through. Other features are not followed."""
    seen, stack, srcs, names = set(), [start], [], set()
    while stack:
        name = stack.pop()
        if name in seen or name not in defs:
            continue
        seen.add(name)
        src, used = defs[name]
        srcs.append(src)
        names |= used
        for u in used:
            if u in defs and u not in features and u not in seen:
                stack.append(u)
    # Statements that name nothing (a bare call at the top of the file) could matter to anything.
    for name, (src, used) in defs.items():
        if name.startswith("_stmt") and name not in seen:
            srcs.append(src)
            names |= used
    return srcs, names


def _local_modules(path):
    """Source of local modules the part file imports (helpers.py, parts/_common.py), and the names they use."""
    import panda

    seen = {}
    panda._scan(path, seen)
    seen.pop(path, None)
    srcs = sorted((p, e["source"]) for p, e in seen.items())
    names = set().union(*(e["names"] for e in seen.values())) if seen else set()
    files = sorted(set().union(*(e["files"] for e in seen.values()))) if seen else []
    return srcs, names, files


def _first_takes_shape(fn):
    try:
        params = [p for p in inspect.signature(fn).parameters.values() if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD) and p.default is p.empty]
        return len(params) > 0
    except (TypeError, ValueError):
        return False


def _as_solid(value, name, path):
    from build123d import Shape

    value = getattr(value, "part", value)
    if not isinstance(value, Shape) or value.volume <= 0:
        raise ValueError(f"feature '{name}' in {path} must return a solid (got {type(value).__name__})")
    return value


def _claim(name, before, shape, owners, tags, copies):
    """Give the faces a step made to that step, with any tags, and note when they
    are copies of an earlier feature's faces (a mirror or a pattern)."""
    new = []
    for face in shape.faces():
        fp = fingerprint(face)
        if fp not in owners:
            owners[fp] = name
            new.append(face)
        if _pending_tags.get(fp) and owners.get(fp) == name:
            tags[fp] = _pending_tags[fp]
    if before is None or not new:
        return
    prior = before.faces()
    if prior and not any(fingerprint(f) in owners and owners[fingerprint(f)] != name for f in shape.faces()):
        print(f"[features] {_context.get('part') or 'part'} / {name}: every face moved; this feature owns all of them from here on")
    # Copies: most new faces match the shape of faces from one earlier feature.
    by_sig = {}
    for f in prior:
        owner = owners.get(fingerprint(f))
        if owner and owner != name:
            by_sig.setdefault(_signature(f), set()).add(owner)
    if len(new) < 2:
        return
    votes = {}
    matched = {}
    for f in new:
        sources = by_sig.get(_signature(f), set())
        if len(sources) == 1:
            src = next(iter(sources))
            votes[src] = votes.get(src, 0) + 1
            matched[fingerprint(f)] = src
    if votes:
        src, n = max(votes.items(), key=lambda kv: kv[1])
        if n >= 0.8 * len(new):
            for fp, s in matched.items():
                if s == src:
                    copies[fp] = src


def chain(*steps):
    """Run a part's features in order, each cached on its own: chain(body, lip, fillets).
    Returns the final solid. Unchanged steps up to the first edited one load from the
    cache; that step and the ones after it rebuild."""
    global _owners, _current, _last_trace, _tags, _pending_tags
    import panda
    from build123d import export_brep, import_brep

    if not steps:
        raise ValueError("panda.chain() needs at least one feature")
    names = [s.__name__ for s in steps]
    dupes = sorted({n for n in names if names.count(n) > 1})
    if dupes:
        raise ValueError(f"panda.chain(): each feature needs its own name; {', '.join(dupes)} appears twice")
    if _probe and _probe["upto"]:
        if _probe["upto"] not in names:
            raise ValueError(f"panda.state(): no feature {_probe['upto']!r}; this part's features are {', '.join(names)}")
        steps = steps[: names.index(_probe["upto"]) + 1]
        names = names[: len(steps)]
    path = _context["file"] or inspect.getsourcefile(steps[0]) or "part.py"
    rel = os.path.relpath(path) if os.path.isabs(path) else path
    part = _context["part"] or os.path.splitext(os.path.basename(path))[0]
    overrides = _context["overrides"] or {}

    defs, _features = _source_info(path)
    feature_names = set(names)
    mod_srcs, mod_names, mod_files = _local_modules(path)
    data = []
    for f in mod_files:
        with open(f, "rb") as fh:
            data.append((f, hashlib.sha1(fh.read()).hexdigest()))
    values = panda._params()

    plan, prev = [], panda._digest("chain", part, sorted(overrides.items()))
    for fn in steps:
        name = fn.__name__
        if name in defs:
            srcs, used = _closure(name, defs, feature_names - {name})
        else:  # defined somewhere else (another module, a nested function)
            try:
                srcs = [inspect.getsource(fn)]
            except (OSError, TypeError):
                srcs = [repr(fn.__code__.co_code)]
            used = set(fn.__code__.co_names)
            print(f"[features] {part} / {name}: not a top-level function of {rel}, so its cache follows only its own code; "
                  "define features at the top of the file")
        used |= mod_names
        params = sorted(n for n in used if n in values)
        key = panda._digest("feature", prev, name, srcs, mod_srcs, data, [(n, repr(values[n])) for n in params])
        try:
            lines, start = inspect.getsourcelines(fn)
            span = [start, start + len(lines) - 1]
        except (OSError, TypeError):
            span = None
        doc = (inspect.getdoc(fn) or "").strip().split("\n")[0][:120]
        plan.append({"name": name, "fn": fn, "key": key, "params": params, "lines": span, "doc": doc})
        prev = key

    def files(i):
        base = panda._cache_path("features", part, f"{i:02d}-{plan[i]['name']}-{plan[i]['key']}")
        return base + ".brep", base + ".json"

    # The deepest step already cached.
    shape, owners, tags, copies, start = None, {}, {}, {}, 0
    for i in range(len(plan) - 1, -1, -1):
        brep, meta = files(i)
        if os.path.exists(brep) and os.path.exists(meta):
            try:
                shape = import_brep(brep)
                with open(meta) as f:
                    saved = json.load(f)
                owners, tags, copies = saved["owners"], saved.get("tags", {}), saved.get("copies", {})
                panda._touch(brep)
                panda._touch(meta)
                start = i + 1
                break
            except Exception:
                shape, owners = None, {}
    for step in plan[:start]:
        step["cached"], step["seconds"] = True, None

    try:
        for i in range(start, len(plan)):
            step = plan[i]
            _owners, _current, _tags, _pending_tags = owners, step["name"], tags, {}
            t0 = time.time()
            fn = step["fn"]
            before = shape
            if i == 0 and not _first_takes_shape(fn):
                result = fn()
            else:
                result = fn(shape)
            shape = _as_solid(result, step["name"], rel)
            _claim(step["name"], before, shape, owners, tags, copies)
            step["cached"], step["seconds"] = False, round(time.time() - t0, 2)
            brep, meta = files(i)
            try:
                export_brep(shape, brep)
                with open(meta, "w") as f:
                    json.dump({"owners": owners, "tags": tags, "copies": copies}, f)
            except OSError:
                pass
    finally:
        _owners, _current, _tags, _pending_tags = None, None, None, {}

    final = {fingerprint(f) for f in shape.faces()}
    counts = {}
    for fp in final:
        counts[owners.get(fp)] = counts.get(owners.get(fp), 0) + 1
    _last_trace = {
        "part": part,
        "file": rel,
        "features": [
            {"name": s["name"], "doc": s["doc"], "lines": s["lines"], "params": s["params"], "cached": s["cached"], "seconds": s["seconds"], "faces": counts.get(s["name"], 0)}
            for s in plan
        ],
        "owners": {fp: owners[fp] for fp in final if fp in owners},
        "tags": {fp: tags[fp] for fp in final if fp in tags},
        "copies": {fp: copies[fp] for fp in final if fp in copies},
    }
    if _probe is not None:
        _probe.update(shape=shape, owners=dict(owners), tags=dict(tags))
        return shape
    built = [s["name"] for s in plan if not s["cached"]]
    if built and start:
        print(f"[features] {part}: {', '.join(s['name'] for s in plan[:start])} cached · {', '.join(built)} rebuilt")
    sys.stdout.flush()
    return shape


# ---------------------------------------------------------------------------
# Change report: what a run changed, compared with the run before
# ---------------------------------------------------------------------------


def part_state(shape, owners, info, built):
    """What the change report keeps of one exported part: face fingerprints with
    their features, volume, size and whether it rebuilt this run."""
    faces = {}
    for f in shape.faces():
        fp = fingerprint(f)
        faces[fp] = (owners or {}).get(fp)
    return {"faces": faces, "volume_cm3": info.get("volume_cm3"), "size": info.get("size"), "built": bool(built), "source": info.get("source")}


def _feature_sets(faces):
    sets = {}
    for fp, owner in faces.items():
        sets.setdefault(owner or "", set()).add(fp)
    return sets


def diff_checks(old, new):
    """Requirements whose value or verdict changed: [{name, before, after, passed_before, passed}]."""
    out = []
    for name in list(dict.fromkeys(list(old) + list(new))):
        a, b = old.get(name), new.get(name)
        if a == b:
            continue
        out.append({
            "name": name, "unit": (b or a).get("unit") or "",
            "before": a.get("value") if a else None, "after": b.get("value") if b else None,
            "passed_before": a.get("passed") if a else None, "passed": b.get("passed") if b else None,
        })
    return out


def format_checks(changed, label="[changes]"):
    if not changed:
        return []
    bits = []
    for c in changed[:8]:
        unit = f" {c['unit']}" if c["unit"] and c["unit"] != "is" else ""
        if c["before"] is None:
            bits.append(f"{c['name']} new: {c['after']}{unit}")
        elif c["after"] is None:
            bits.append(f"{c['name']} gone")
        else:
            flip = "" if c["passed"] == c["passed_before"] else (" (now PASS)" if c["passed"] else " (now FAIL)")
            bits.append(f"{c['name']}: {c['before']} -> {c['after']}{unit}{flip}")
    more = f"; +{len(changed) - 8} more" if len(changed) > 8 else ""
    return [f"{label} checks: " + "; ".join(bits) + more]


def diff_runs(old, new):
    """{part: {...}} describing what changed between two runs' part states."""
    report = {}
    for name in sorted(set(old) | set(new)):
        if name not in old:
            report[name] = {"status": "added"}
            continue
        if name not in new:
            report[name] = {"status": "removed"}
            continue
        a, b = old[name], new[name]
        entry = {"status": "unchanged", "features": {}}
        dv = (b.get("volume_cm3") or 0) - (a.get("volume_cm3") or 0)
        size = [round((y or 0) - (x or 0), 3) for x, y in zip(a.get("size") or [0, 0, 0], b.get("size") or [0, 0, 0])]
        if set(a["faces"]) == set(b["faces"]) and abs(dv) <= 1e-3 and all(abs(v) <= 1e-3 for v in size):
            # Same geometry. A refactor may have regrouped the faces into other features.
            if b.get("built"):
                entry["status"] = "rebuilt, no geometry change"
            if a["faces"] != b["faces"]:
                entry["status"] = "rebuilt, no geometry change (faces regrouped into features)"
            report[name] = entry
            continue
        sa, sb = _feature_sets(a["faces"]), _feature_sets(b["faces"])
        for feat in list(dict.fromkeys(list(sb) + list(sa))):
            fa, fb = sa.get(feat, set()), sb.get(feat, set())
            if fa == fb:
                continue
            added, removed = len(fb - fa), len(fa - fb)
            moved = min(added, removed)
            entry["features"][feat or "(part)"] = {
                "moved": moved, "added": added - moved, "removed": removed - moved,
                "new_feature": not fa, "gone": not fb,
            }
        # The faces that are new or moved, for the app to light up (pick.py changes()).
        entry["faces"] = sorted(set(b["faces"]) - set(a["faces"]))[:4000]
        if abs(dv) > 1e-3:
            entry["volume_cm3"] = round(dv, 3)
        if any(abs(v) > 1e-3 for v in size):
            entry["size_mm"] = size
        entry["status"] = "changed"
        report[name] = entry
    return report


def format_changes(report, label="[changes]", quiet=False):
    """Lines for a report. quiet leaves out parts that did not change."""
    lines = []
    for name, e in report.items():
        status = e["status"]
        if status != "changed":
            if not quiet or status in ("added", "removed"):
                lines.append(f"{label} {name}: {status}")
            continue
        parts = []
        for feat, d in e["features"].items():
            if d["new_feature"]:
                parts.append(f"{feat} (new feature, {d['added'] + d['moved']} faces)")
                continue
            if d["gone"]:
                parts.append(f"{feat} (feature removed)")
                continue
            bits = [f"{d[k]} face{'s' if d[k] != 1 else ''} {k}" for k in ("moved", "added", "removed") if d[k]]
            parts.append(f"{feat}: {', '.join(bits)}")
        extra = []
        if "volume_cm3" in e:
            extra.append(f"volume {e['volume_cm3']:+.2f} cm3")
        if "size_mm" in e:
            extra.append("size " + " ".join(f"{ax} {v:+.2f}" for ax, v in zip("XYZ", e["size_mm"]) if abs(v) > 1e-3) + " mm")
        lines.append(f"{label} {name}: " + "; ".join(parts or ["faces unchanged"]) + (" · " + " · ".join(extra) if extra else ""))
    return lines
