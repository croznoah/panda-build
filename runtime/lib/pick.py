"""Identify the B-rep face or edge under a point the user clicked in the viewer.

Runs as a long-lived helper: one JSON request per line on stdin, one JSON reply
per line on stdout (each echoes the request "id").

    {"id": 1, "part": "bracket", "point": [x, y, z], "tol": 0.8}
 -> {"id": 1, "kind": "face", "label": "hole Ø10.0", "description": "...",
     "highlight": {"triangles": [[x, y, z], ...]}}        # or {"polyline": [...]}

Coordinates are model coordinates (the assembled pose in model.py). tol is how
close (mm) the click must be to an edge for the edge to win over the face.
"""
import json
import math
import os
import sys
import warnings

warnings.filterwarnings("ignore")

from build123d import Edge, GeomType, Vector, Vertex, import_step  # noqa: E402

_cache = {}


def _shape(part):
    path = os.path.join("out", "step", f"{part}.step")
    if not os.path.exists(path):
        raise FileNotFoundError(f"no STEP export for {part}")
    stamp = os.path.getmtime(path)
    hit = _cache.get(part)
    if hit and hit[0] == stamp:
        return hit[1]
    shape = import_step(path)
    _cache[part] = (stamp, shape)
    return shape


def f1(v):
    v = 0.0 if abs(v) < 5e-3 else v
    return f"{v:.1f}" if abs(v) >= 10 else f"{v:.2f}".rstrip("0").rstrip(".") if v else "0"


def vec(v):
    return "(" + ", ".join(f1(c) for c in (v.X, v.Y, v.Z)) + ")"


def axis_name(d):
    d = Vector(d).normalized()
    for name, a in (("X", Vector(1, 0, 0)), ("Y", Vector(0, 1, 0)), ("Z", Vector(0, 0, 1))):
        dot = d.dot(a)
        if abs(dot) > 0.999:
            return ("+" if dot > 0 else "-") + name
    return vec(d)


def axis_line(d):
    n = axis_name(d)
    return n[1:] if len(n) == 2 else n


def _uv_span(face):
    from OCP.BRepTools import BRepTools

    u0, u1, v0, v1 = BRepTools.UVBounds_s(face.wrapped)
    return u1 - u0, v0, v1


def describe_face(face, point):
    t = face.geom_type
    bb = face.bounding_box()
    n = face.normal_at(point)
    extra = {}
    if t == GeomType.PLANE:
        holes = len(face.inner_wires())
        size = sorted([bb.size.X, bb.size.Y, bb.size.Z], reverse=True)[:2]
        side = axis_name(n)
        label = f"flat face {side}"
        text = (f"flat face facing {side}, about {f1(size[0])} x {f1(size[1])} mm, area {f1(face.area)} mm2, "
                f"centre {vec(face.center())}" + (f", with {holes} opening{'s' if holes > 1 else ''}" if holes else ""))
    elif t == GeomType.CYLINDER:
        ad = face.geom_adaptor()
        cyl = ad.Cylinder()
        r = cyl.Radius()
        ax = cyl.Axis()
        d = Vector(ax.Direction().X(), ax.Direction().Y(), ax.Direction().Z())
        o = Vector(ax.Location().X(), ax.Location().Y(), ax.Location().Z())
        p = Vector(*point)
        foot = o + d * (p - o).dot(d)
        radial = p - foot
        concave = n.dot(radial) < 0
        span, v0, v1 = _uv_span(face)
        # axial extent from the face bounds projected on the axis
        corners = [Vector(x, y, z) for x in (bb.min.X, bb.max.X) for y in (bb.min.Y, bb.max.Y) for z in (bb.min.Z, bb.max.Z)]
        ts = [(c - o).dot(d) for c in corners]
        length = min(abs(v1 - v0), max(ts) - min(ts))
        centre = foot
        full = span > 2 * math.pi - 0.05
        if full and concave:
            label = f"hole Ø{f1(2 * r)}"
            text = f"hole (cylindrical bore) Ø{f1(2 * r)} mm, {f1(length)} mm deep, axis {axis_line(d)} through {vec(centre)}"
        elif full:
            label = f"cylinder Ø{f1(2 * r)}"
            text = f"round boss / pin / shaft Ø{f1(2 * r)} mm, {f1(length)} mm long, axis {axis_line(d)} through {vec(centre)}"
        elif concave:
            label = f"inside round r{f1(r)}"
            text = f"concave rounded surface (inside fillet or partial bore) r{f1(r)} mm over {round(math.degrees(span))}°, {f1(length)} mm long, axis {axis_line(d)}"
        else:
            label = f"rounded edge r{f1(r)}"
            text = f"convex rounded surface (outside fillet / rounded edge) r{f1(r)} mm over {round(math.degrees(span))}°, {f1(length)} mm long, axis {axis_line(d)}"
    elif t == GeomType.CONE:
        cone = face.geom_adaptor().Cone()
        angle = 2 * math.degrees(cone.SemiAngle())
        label = f"cone {round(abs(angle))}°"
        text = f"conical face (countersink, chamfer or taper), included angle {round(abs(angle))}°, centre {vec(face.center())}"
    elif t == GeomType.SPHERE:
        r = face.geom_adaptor().Sphere().Radius()
        label = f"sphere r{f1(r)}"
        text = f"spherical face r{f1(r)} mm, centre {vec(face.center())}"
    elif t == GeomType.TORUS:
        tor = face.geom_adaptor().Torus()
        label = f"round r{f1(tor.MinorRadius())}"
        text = f"toroidal face (fillet around a curve) r{f1(tor.MinorRadius())} mm, major r{f1(tor.MajorRadius())} mm"
    else:
        label = "curved surface"
        text = f"freeform curved surface ({t.name.lower()}), about {f1(bb.size.X)} x {f1(bb.size.Y)} x {f1(bb.size.Z)} mm, centre {vec(face.center())}"
    return label, text, extra


def describe_edge(edge):
    t = edge.geom_type
    if t == GeomType.LINE:
        a, b = edge.position_at(0), edge.position_at(1)
        label = f"edge {f1(edge.length)} mm"
        text = f"straight edge {f1(edge.length)} mm along {axis_name(b - a)}, from {vec(a)} to {vec(b)}"
    elif t == GeomType.CIRCLE:
        r = edge.radius
        c = edge.arc_center
        full = edge.is_closed
        label = f"circle Ø{f1(2 * r)}" if full else f"arc r{f1(r)}"
        sweep = 360 if full else round(math.degrees(edge.length / r))
        text = f"{'circular' if full else 'arc'} edge r{f1(r)} mm (Ø{f1(2 * r)}), {sweep}°, centre {vec(c)}"
    else:
        label = f"curved edge {f1(edge.length)} mm"
        text = f"curved edge ({t.name.lower()}) {f1(edge.length)} mm, from {vec(edge.position_at(0))} to {vec(edge.position_at(1))}"
    return label, text


def pick(part, point, tol):
    shape = _shape(part)
    p = Vertex(*point)
    faces = shape.faces()
    face = min(faces, key=lambda f: f.distance_to(p))
    # Only edges of the picked face (or touching the point) compete.
    edges = face.edges()
    edge = min(edges, key=lambda e: e.distance_to(p)) if edges else None
    size = shape.bounding_box().size.length
    if edge is not None and edge.distance_to(p) <= tol:
        label, text = describe_edge(edge)
        pts = [edge.position_at(i / 64) for i in range(65)]
        return {
            "kind": "edge",
            "label": label,
            "description": f"{part}: {text}",
            "highlight": {"polyline": [[q.X, q.Y, q.Z] for q in pts]},
        }
    label, text, _ = describe_face(face, point)
    verts, tris = face.tessellate(max(0.02, size / 600), 0.2)
    flat = [[verts[i].X, verts[i].Y, verts[i].Z] for tri in tris for i in tri]
    return {
        "kind": "face",
        "label": label,
        "description": f"{part}: {text}",
        "highlight": {"triangles": flat},
    }


def main():
    for line in sys.stdin:
        if not line.strip():
            continue
        req = {}
        try:
            req = json.loads(line)
            if req.get("warm"):
                for part in req.get("parts", []):
                    try:
                        _shape(part)
                    except Exception:
                        pass
                out = {"ok": True}
            else:
                out = pick(req["part"], [float(v) for v in req["point"]], float(req.get("tol", 0.5)))
        except Exception as error:  # report and keep serving
            out = {"error": f"{type(error).__name__}: {error}"}
        out["id"] = req.get("id")
        sys.stdout.write(json.dumps(out) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
