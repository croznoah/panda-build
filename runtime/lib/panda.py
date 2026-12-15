"""Panda Studio helpers for build123d model scripts.

    from build123d import *
    from panda import export, interference, clearance, sweep_morph, blend

    export(receiver, "receiver")                       # assembled pose
    export(striker, "striker", print_pose=Rot(90, 0, 0))  # plus print orientation

The first export() in a run clears out/ so stale parts never linger. Each part is
written to out/<name>.stl (assembled position, shown in the viewer),
out/print/<name>.stl (print orientation, resting on z=0) and out/step/<name>.step.
A one-line report per part prints size, volume, solids and mesh checks.

Requirements: requirement("Max width", part.bounding_box().size.X, "<=", 80, "mm")
records a pass/fail check in out/requirements.json, which the app shows in the
Requirements panel and the drawing title block.

Existing parts: load_step("refs/motor.step") imports a STEP file (vendor CAD such
as McMaster-Carr or a part the user attached); holes(shape) lists its round holes
and bosses so mating features can be placed from real geometry.
step_parts("refs/arm.step") splits an assembly into named solids; load_mesh("refs/x.stl")
turns a mesh (STL, OBJ, PLY, 3MF, glTF, OFF) into a solid, one flat face per triangle.

Smooth joints: sweep_morph(path, [(t, profile), ...]) makes one seamless solid
whose cross-section changes along a path (a round rod flattening into a tab).
blend(a, b, radius) unions two solids and rounds only the edges where they meet.
"""
import json
import math
import os
import shutil

import trimesh
from build123d import Location, Shape, export_step, export_stl

OUT = "out"
_started = False
_manifest = []
_requirements = []


def _begin():
    global _started
    if _started:
        return
    _started = True
    shutil.rmtree(OUT, ignore_errors=True)
    for sub in ("", "print", "step"):
        os.makedirs(os.path.join(OUT, sub), exist_ok=True)


def _seal(path):
    """Close tessellation cracks (a few open edges where a curved intersection
    meets a surface seam). The B-rep is fine; only the triangle mesh has a pinhole.
    Rewrites the STL when that makes it watertight."""
    mesh = trimesh.load(path, force="mesh")
    if mesh.is_watertight:
        return mesh, False
    open_edges = len(trimesh.grouping.group_rows(mesh.edges_sorted, require_count=1))
    if open_edges > 24:
        return mesh, False
    fixed = mesh.copy()
    fixed.merge_vertices(digits_vertex=4)
    fixed.update_faces(fixed.nondegenerate_faces())
    fixed.remove_unreferenced_vertices()
    trimesh.repair.fill_holes(fixed)
    trimesh.repair.fix_normals(fixed)
    if fixed.is_watertight:
        fixed.export(path)
        return fixed, True
    return mesh, False


def _mesh_report(path):
    mesh, sealed = _seal(path)
    bodies = mesh.split(only_watertight=False)
    return {
        "sealed": sealed,
        "watertight": bool(mesh.is_watertight),
        "bodies": len(bodies),
        "triangles": int(len(mesh.faces)),
    }


def _relative_matrix(src, dst):
    """Row-major 4x4 (flat list of 16) for the move from src's placement to dst's."""
    try:
        t = (dst.location * src.location.inverse()).wrapped.Transformation()
        rows = [[t.Value(r, c) for c in range(1, 5)] for r in range(1, 4)]
        return [round(v, 6) for row in rows for v in row] + [0, 0, 0, 1]
    except Exception:
        return None


def export(shape, name, print_pose=None, color=None, reference=False, label=None, material=None, process=None):
    """Export one part. print_pose: a Location/Rot applied before laying it on the bed.
    label: the name shown to the user, such as "Main bracket" (defaults to name).
    material: a standards.MATERIALS key such as "PETG" or "AL6061" (mass and title block).
    process: how it is made, such as "FDM", "laser cut 3 mm", "CNC" (title block).
    reference=True marks context geometry (the pipe a clip holds, a wall, a mating
    part): it is shown ghosted in the viewer and left out of print files."""
    _begin()
    if not isinstance(shape, Shape):
        shape = getattr(shape, "part", shape)
    if shape is None or shape.volume <= 0:
        raise ValueError(f"{name}: empty shape, nothing to export")
    # Merge faces that unions left split on the same plane or cylinder, so no
    # stray seam lines show where pieces were joined.
    try:
        cleaned = shape.clean()
        if cleaned.is_valid and abs(cleaned.volume - shape.volume) < 1e-3 * max(1.0, shape.volume):
            shape = cleaned
    except Exception:
        pass
    stl = os.path.join(OUT, f"{name}.stl")
    export_stl(shape, stl, tolerance=0.02, angular_tolerance=0.1)
    printed = shape if print_pose is None else (print_pose * shape if isinstance(print_pose, Location) else shape.moved(print_pose))
    bb = printed.bounding_box()
    printed = printed.moved(Location((-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z)))
    export_stl(printed, os.path.join(OUT, "print", f"{name}.stl"), tolerance=0.02, angular_tolerance=0.1)
    _seal(os.path.join(OUT, "print", f"{name}.stl"))
    print_matrix = _relative_matrix(shape, printed)
    export_step(shape, os.path.join(OUT, "step", f"{name}.step"))
    size = shape.bounding_box().size
    pb = printed.bounding_box().size
    mesh = _mesh_report(stl)
    solids = len(shape.solids())
    info = {
        "name": name,
        "size": [round(size.X, 2), round(size.Y, 2), round(size.Z, 2)],
        "print_size": [round(pb.X, 2), round(pb.Y, 2), round(pb.Z, 2)],
        "volume_cm3": round(shape.volume / 1000, 3),
        "solids": solids,
        "valid": bool(shape.is_valid),
        **mesh,
        "color": color,
        "reference": bool(reference),
        "label": str(label).strip()[:60] if label else None,
        "material": None,
        "mass_g": None,
        "process": str(process)[:40] if process else None,
        # Row-major 4x4 taking the assembled STL onto the print STL, so the
        # viewer can animate each part between the two layouts.
        "print_matrix": print_matrix,
    }
    if material:
        try:
            from standards import material as _material
            m = _material(material)
            info["material"] = m.name
            info["mass_g"] = round(shape.volume / 1000 * m.density, 1)
        except Exception as error:
            print(f"[export] {name}: material ignored ({error})")
    _manifest.append(info)
    with open(os.path.join(OUT, "manifest.json"), "w") as f:
        json.dump(_manifest, f, indent=1)
    flags = ["reference, not printed"] if reference else []
    if not info["valid"]:
        flags.append("INVALID B-REP")
    if not mesh["watertight"]:
        flags.append("MESH NOT WATERTIGHT")
    if solids != 1:
        flags.append(f"{solids} SOLIDS (expected 1 per part)")
    print(
        f"[export] {name}: {info['size'][0]} x {info['size'][1]} x {info['size'][2]} mm, "
        f"{info['volume_cm3']} cm3, print {pb.X:.1f} x {pb.Y:.1f} x {pb.Z:.1f}"
        + (" | " + ", ".join(flags) if flags else " | ok")
    )
    return info


def interference(a, b, name_a="a", name_b="b", tolerance=0.01):
    """Volume (mm3) where two parts overlap in their assembled positions."""
    a = getattr(a, "part", a)
    b = getattr(b, "part", b)
    try:
        common = a & b
        vol = sum(s.volume for s in common.solids()) if common is not None else 0.0
    except Exception as error:
        print(f"[interference] {name_a} / {name_b}: check failed ({error})")
        return None
    status = "CLASH" if vol > tolerance else "clear"
    print(f"[interference] {name_a} / {name_b}: {vol:.3f} mm3 {status}")
    return vol


_OPS = {
    "<=": lambda v, t: v <= t, "<": lambda v, t: v < t, ">=": lambda v, t: v >= t, ">": lambda v, t: v > t,
    "==": lambda v, t: abs(v - t) <= 1e-6, "between": lambda v, t: t[0] <= v <= t[1],
}


def requirement(name, value, op, target, unit="", source=""):
    """Record and print one requirement check, such as
    requirement("Fits printer bed X", size.X, "<=", 220, "mm", "user").
    op is <=, <, >=, >, == or "between" (target=(lo, hi)). value=True/False with
    op="is" records a yes/no check computed in the script. Returns whether it passed."""
    _begin()
    if op == "is":
        ok = bool(value)
    else:
        if op not in _OPS:
            raise ValueError(f"op must be one of {list(_OPS)} or 'is'")
        ok = bool(_OPS[op](float(value), target))
    shown = value if isinstance(value, bool) else round(float(value), 3)
    entry = {"name": str(name)[:80], "value": shown, "op": op, "target": target, "unit": unit, "source": str(source)[:40], "passed": ok}
    _requirements[:] = [r for r in _requirements if r["name"] != entry["name"]] + [entry]
    with open(os.path.join(OUT, "requirements.json"), "w") as f:
        json.dump(_requirements, f, indent=1)
    tgt = f"{target[0]} to {target[1]}" if op == "between" else target
    rule = "" if op == "is" else f" ({op} {tgt} {unit})".replace(" )", ")")
    print(f"[requirement] {'PASS' if ok else 'FAIL'} {name}: {shown}{' ' + unit if unit and op != 'is' else ''}{rule}")
    return ok


def load_step(path):
    """Import a STEP file as one build123d shape (millimetres). Vendor files often
    sit at an arbitrary origin: inspect bounding_box() and move it into place."""
    from build123d import Compound, import_step

    shape = import_step(path)
    solids = shape.solids()
    if len(solids) > 1:
        shape = Compound(children=list(solids))
    bb = shape.bounding_box()
    print(f"[step] {os.path.basename(path)}: {len(solids)} solid(s), size {bb.size.X:.2f} x {bb.size.Y:.2f} x {bb.size.Z:.2f} mm, "
          f"min ({bb.min.X:.2f}, {bb.min.Y:.2f}, {bb.min.Z:.2f})")
    return shape


def _part_name(text, fallback="part"):
    import re

    name = re.sub(r"[^0-9a-zA-Z]+", "_", str(text or "")).strip("_").lower()[:40]
    return name if name and not name[0].isdigit() else (f"{fallback}_{name}" if name else fallback)


def step_parts(path, prefix=None, limit=40):
    """The solids of a STEP file as (name, label, solid), named from the file's own part
    names where it has them. One entry for a single part, and also when there are more than
    limit solids (then they stay together as one compound)."""
    from build123d import Compound, Solid, import_step

    stem = os.path.splitext(os.path.basename(path))[0]
    prefix = prefix or _part_name(stem)
    shape = import_step(path)
    found = []

    def walk(node, label):
        label = getattr(node, "label", "") or label
        if isinstance(node, Solid):
            found.append((label, node))
            return
        kids = list(getattr(node, "children", ()) or ())
        if kids:
            for kid in kids:
                walk(kid, label)
        else:
            found.extend((label, s) for s in node.solids())

    walk(shape, "")
    found = [(label, s) for label, s in found if s.volume > 0] or found  # drop empty bodies
    if len(found) <= 1 or len(found) > limit:
        solids = [s for _, s in found] or shape.solids()
        whole = solids[0] if len(solids) == 1 else Compound(children=list(solids))
        return [(prefix, stem.replace("_", " ").replace("-", " ").strip().capitalize() or prefix, whole)]
    out, used = [], set()
    for i, (label, solid) in enumerate(found, 1):
        label = label if label and label.upper() not in ("COMPOUND", "SOLID", "SHAPE") else f"{stem} {i}"
        name = _part_name(label, prefix)
        base, n = name, 2
        while name in used:
            name, n = f"{base}_{n}", n + 1
        used.add(name)
        label = label.replace("_", " ").strip()[:60]
        out.append((name, label[:1].upper() + label[1:], solid))
    return out


def load_mesh(path):
    """Import a mesh (STL, OBJ, PLY, 3MF, glTF in metres, OFF) as a build123d solid in mm,
    one flat face per triangle. Small cracks are repaired first; a mesh that stays open
    becomes a solid that is not valid (it shows and exports, but booleans may fail).
    About 15 s per 80,000 triangles."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeVertex, BRepBuilderAPI_MakeWire
    from OCP.gp import gp_Pnt
    from OCP.TopoDS import TopoDS, TopoDS_Shell, TopoDS_Solid
    from build123d import Compound, Solid

    from convert import read_mesh

    mesh = read_mesh(path)
    mesh.merge_vertices()
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.update_faces(mesh.unique_faces())
    mesh.remove_unreferenced_vertices()
    if not len(mesh.faces):
        raise ValueError(f"{os.path.basename(path)}: no triangles")
    builder = BRep_Builder()
    solids = []
    bodies = mesh.split(only_watertight=False) if mesh.body_count > 1 else [mesh]
    for body in bodies:
        if not body.is_watertight:
            trimesh.repair.fill_holes(body)
        trimesh.repair.fix_normals(body)
        vertices = [BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, p))).Vertex() for p in body.vertices]
        edges = {}

        def edge(a, b):
            key = (a, b) if a < b else (b, a)
            e = edges.get(key)
            if e is None:
                e = edges[key] = BRepBuilderAPI_MakeEdge(vertices[key[0]], vertices[key[1]]).Edge()
            return e if key == (a, b) else TopoDS.Edge(e.Reversed())

        shell = TopoDS_Shell()
        builder.MakeShell(shell)
        for a, b, c in body.faces.tolist():
            try:
                wire = BRepBuilderAPI_MakeWire(edge(a, b), edge(b, c), edge(c, a)).Wire()
                builder.Add(shell, BRepBuilderAPI_MakeFace(wire, True).Face())
            except Exception:
                continue  # a sliver too thin to make a plane
        shell.Closed(bool(body.is_watertight))
        solid = TopoDS_Solid()
        builder.MakeSolid(solid)
        builder.Add(solid, shell)
        s = Solid(solid)
        if s.volume < 0:
            s = Solid(solid.Reversed())
        solids.append(s)
    shape = solids[0] if len(solids) == 1 else Compound(children=solids)
    bb = shape.bounding_box()
    print(f"[mesh] {os.path.basename(path)}: {len(mesh.faces)} triangles, {len(solids)} bod{'y' if len(solids) == 1 else 'ies'}, "
          f"size {bb.size.X:.2f} x {bb.size.Y:.2f} x {bb.size.Z:.2f} mm" + ("" if mesh.is_watertight else ", repaired or open"))
    return shape


def holes(shape, min_d=0.5, max_d=200):
    """Round features of a shape: one entry per cylindrical face, grouped by axis
    and diameter. kind is "hole" (material outside) or "boss" (material inside).
    Positions are the axis point nearest the origin plane plus the axis direction."""
    from build123d import GeomType

    shape = getattr(shape, "part", shape)
    found = []
    for face in shape.faces().filter_by(GeomType.CYLINDER):
        try:
            r = face.radius
            axis = face.axis_of_rotation
        except Exception:
            continue
        d = 2 * r
        if not (min_d <= d <= max_d):
            continue
        c = face.center()
        n = face.normal_at(c)
        to_axis = (axis.position - c)
        # A hole's outward normal points toward its own axis.
        kind = "hole" if n.dot(to_axis - axis.direction * to_axis.dot(axis.direction)) > 0 else "boss"
        dirn = axis.direction
        p = axis.position
        found.append({"d": round(d, 3), "kind": kind, "axis": [round(v, 3) for v in (dirn.X, dirn.Y, dirn.Z)],
                      "at": [round(v, 3) for v in (p.X, p.Y, p.Z)], "length": round(face.area / (math.pi * d), 2) if d else 0})
    # merge faces that are halves of one cylinder
    merged = []
    for h in found:
        same = next((m for m in merged if m["d"] == h["d"] and m["kind"] == h["kind"] and m["axis"] == h["axis"]
                     and sum((a - b) ** 2 for a, b in zip(m["at"], h["at"])) < 1e-4), None)
        if same:
            same["length"] = max(same["length"], h["length"])
        else:
            merged.append(dict(h))
    for h in merged:
        print(f"[holes] {h['kind']} d{h['d']} axis {h['axis']} through {h['at']}")
    return merged


def clearance(a, b, name_a="a", name_b="b"):
    """Minimum distance (mm) between two parts in their assembled positions."""
    a = getattr(a, "part", a)
    b = getattr(b, "part", b)
    d = a.distance_to(b)
    print(f"[clearance] {name_a} / {name_b}: {d:.3f} mm")
    return d


# ---------------------------------------------------------------------------
# Smooth joints
# ---------------------------------------------------------------------------

def _ring(profile, n):
    """n points (x, y) around a 2D profile's outer wire: counter-clockwise, by arc
    length, starting at the point straight out along +X from its centre. Gives
    every profile the same point order so sections never twist."""
    import numpy as np
    from build123d import Wire

    if isinstance(profile, Wire):
        wire = profile
    else:
        faces = profile.faces()
        if not faces:
            raise ValueError("sweep_morph: profile has no face")
        wire = faces[0].outer_wire()
    m = n * 8
    pts = np.array([[p.X, p.Y] for p in (wire.position_at(i / m) for i in range(m))])
    area = 0.5 * np.sum(pts[:, 0] * np.roll(pts[:, 1], -1) - np.roll(pts[:, 0], -1) * pts[:, 1])
    if area < 0:
        pts = pts[::-1]
    c = pts.mean(axis=0)
    ang = np.arctan2(pts[:, 1] - c[1], pts[:, 0] - c[0])
    pts = np.roll(pts, -int(np.argmin(np.abs(ang))), axis=0)
    seg = np.linalg.norm(np.diff(np.vstack([pts, pts[:1]]), axis=0), axis=1)
    s = np.concatenate([[0], np.cumsum(seg)])
    closed = np.vstack([pts, pts[:1]])
    target = np.linspace(0, s[-1], n, endpoint=False)
    return np.column_stack([np.interp(target, s, closed[:, 0]), np.interp(target, s, closed[:, 1])])


def _frame(path, t, up):
    from build123d import Vector

    o = path @ t
    z = (path % t).normalized()
    u = Vector(*up)
    if abs(z.dot(u)) > 0.95:
        u = Vector(0, 1, 0) if abs(z.Y) < 0.9 else Vector(1, 0, 0)
    y = (u - z * z.dot(u)).normalized()
    return o, y.cross(z), y


def sweep_morph(path, profiles, up=(0, 0, 1), step=1.5, samples=64):
    """One seamless solid along a path whose cross-section changes shape.

    path: an Edge/Wire (FilletPolyline, Spline, Line...).
    profiles: [(t, profile), ...] where t is 0..1 along the path and profile is a
    2D Face/Sketch drawn in XY around the origin (Circle, RectangleRounded,
    Ellipse, a made face). The section holds a profile until the next key, then
    changes to it with zero slope at both ends, so it blends tangentially.
    Repeat a profile to hold it: [(0, round), (0.55, round), (0.7, flat), (1, flat)].
    up: the profile's local +Y points this way (default +Z); local +X is Y x tangent.

    Use this instead of sweep + loft + extrude pieces unioned together: a rod that
    flattens into a tab, a handle that thickens, a tube that becomes a square
    socket. Keep each shape change on a straight run of the path, about 1 to 2
    times the larger section size long, not on a bend. Give corners a radius of
    at least 0.5 mm; sharp corners overshoot. Cut holes and add end features after.
    """
    import math

    from build123d import Solid, Spline, Wire

    keys = sorted(((float(t), p) for t, p in profiles), key=lambda k: k[0])
    if len(keys) < 1:
        raise ValueError("sweep_morph: give at least one (t, profile)")
    rings = [(t, _ring(p, samples)) for t, p in keys]
    n = max(4, int(math.ceil(path.length / step)))
    ts = sorted({round(i / n, 6) for i in range(n + 1)} | {t for t, _ in rings if 0 <= t <= 1})
    changing = []
    sections = []
    for t in ts:
        if t <= rings[0][0]:
            pts = rings[0][1]
        elif t >= rings[-1][0]:
            pts = rings[-1][1]
        else:
            for (ta, a), (tb, b) in zip(rings, rings[1:]):
                if ta <= t <= tb:
                    s = (t - ta) / (tb - ta) if tb > ta else 1.0
                    w = s * s * s * (s * (6 * s - 15) + 10)  # smootherstep
                    pts = (1 - w) * a + w * b
                    if (a != b).any() and 0 < s < 1:
                        changing.append(t)
                    break
        o, x, y = _frame(path, t, up)
        sections.append(Wire([Spline(*[o + x * px + y * py for px, py in pts], periodic=True)]))
    if changing:
        bent = [t for t in changing if (path % max(0.0, t - 0.002) - path % min(1.0, t + 0.002)).length > 0.005]
        if bent:
            print(f"[sweep_morph] warning: section changes shape on a bend (t {min(bent):.2f}-{max(bent):.2f}); "
                  "move that key onto a straight run to avoid a dent")
    solid = Solid.make_loft(sections, ruled=False) if hasattr(Solid, "make_loft") else Solid.loft(sections)
    if not solid.is_valid:
        print("[sweep_morph] warning: result is not a valid solid; lengthen the transition or raise step")
    return solid


def _seam_edges(a, b, u, tol=1e-3):
    from build123d import Vertex

    out = []
    for e in u.edges():
        c = e.center()
        p = Vertex(c.X, c.Y, c.Z)
        try:
            if a.distance_to(p) < tol and b.distance_to(p) < tol:
                out.append(e)
        except Exception:
            pass
    return out


def _sane(res, base):
    """A fillet result we trust: valid, same solid count, no growth outside the
    original bounds and a small volume change (OCC sometimes returns junk)."""
    try:
        if res is None or not res.is_valid or len(res.solids()) != len(base.solids()):
            return False
        a, b = res.bounding_box(), base.bounding_box()
        if (a.min.X < b.min.X - 0.01 or a.min.Y < b.min.Y - 0.01 or a.min.Z < b.min.Z - 0.01
                or a.max.X > b.max.X + 0.01 or a.max.Y > b.max.Y + 0.01 or a.max.Z > b.max.Z + 0.01):
            return False
        return abs(res.volume - base.volume) < 0.15 * base.volume
    except Exception:
        return False


def _try_fillet(base, edges, radius, min_radius):
    r = radius
    while r >= min_radius - 1e-9:
        try:
            res = base.fillet(r, edges)
            if _sane(res, base):
                return res, r
        except Exception:
            pass
        r = round(r * 0.6, 3)
    return None, None


def blend(a, b, radius=1.0, min_radius=0.3):
    """Union a and b and round the new edges where they meet (and only those),
    so the joint looks like one molded part instead of two blocks glued together.
    Tries every joint edge at the radius, then smaller radii, then the largest set
    of edges that will round. Prints what it did. Chain it for more parts:
    part = blend(blend(base, boss, 2), arm, 1.5)."""
    a = getattr(a, "part", a)
    b = getattr(b, "part", b)
    u = (a + b).clean()
    seams = _seam_edges(a, b, u)
    if not seams:
        print("[blend] the parts do not touch: plain union. Overlap them by 0.5 mm or more")
        return u
    res, r = _try_fillet(u, seams, radius, min_radius)
    if res is not None:
        print(f"[blend] rounded all {len(seams)} joint edges, r={r:g}")
        return res.clean()
    # Greedy: keep each edge that still rounds together with those already kept.
    kept, best, best_r = [], None, None
    for e in sorted(seams, key=lambda e: -e.length)[:40]:
        res, r = _try_fillet(u, kept + [e], best_r or radius, min_radius)
        if res is not None:
            kept, best, best_r = kept + [e], res, r
    if best is None:
        print(f"[blend] could not round any of {len(seams)} joint edges: plain union. "
              "Usual causes: a part overhangs the other at the joint, or edges meet in a tight corner")
        return u
    print(f"[blend] rounded {len(kept)}/{len(seams)} joint edges, r={best_r:g}; the rest stay sharp. "
          "Usual causes: a part overhangs the other at the joint, or edges meet in a tight corner")
    return best.clean()
