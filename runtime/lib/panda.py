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

Parts in their own files: part("arm") builds parts/arm.py (its build() function,
or a module-level `part`) and caches the result in .cache/. It is rebuilt only when
that file, a local module it imports, a file it reads or a params.py value it uses
changes. parts("arm", "base", ...) builds several, the uncached ones in parallel.
Exports, interference and clearance are cached by geometry too, so a run that
changes one part only redoes the work for that part.

Robust details: fillet(shape, edges, r) and chamfer(shape, edges, d) never crash
the build: they try smaller sizes, then leave the edges sharp with a [warning].
new_edges(result, *before) gives the edges an operation created (where a boss
meets a plate, the rim of a new pocket), which survives changes to dimensions
unlike sort_by()[-1]. edges_near(shape, point) and faces_facing(shape, dir) select
by place and direction.

Assemblies: joint("lid_hinge", "base", "lid", "revolute", origin, axis, (0, 110))
records how parts move (the viewer gets a slider); motion_check("lid_hinge")
sweeps it and reports clashes. hardware("M4 x 16 countersunk screw, ISO 10642", 2)
adds bought parts to the bill of materials.

Checks: min_wall("arm", 1.2) measures the thinnest wall of an exported part and
records it as a requirement.
"""
import hashlib
import io
import json
import math
import os
import re
import shutil
import sys
import time

import trimesh
from build123d import Location, Shape, export_step, export_stl

OUT = "out"
CACHE = ".cache"
_started = False
_manifest = []
_requirements = []
_warnings = []
_shapes = {}  # exported name -> shape in its assembled place
_sources = {}  # TShape of a part() result -> its part file name
_built = []  # what part() did this run, for the app: cached or rebuilt, and the params each part uses
_assembly = {"joints": [], "hardware": []}


def _begin():
    global _started
    if _started:
        return
    _started = True
    shutil.rmtree(OUT, ignore_errors=True)
    for sub in ("", "print", "step"):
        os.makedirs(os.path.join(OUT, sub), exist_ok=True)
    _prune_cache()


# ---------------------------------------------------------------------------
# Cache: geometry work keyed by what it was computed from
# ---------------------------------------------------------------------------

def _runtime_salt():
    """Changes when the runtime does, so results made by older code are not reused."""
    h = hashlib.sha1()
    try:
        import build123d
        h.update(str(build123d.__version__).encode())
    except Exception:
        pass
    here = os.path.dirname(os.path.abspath(__file__))
    for name in sorted(os.listdir(here)):
        if name.endswith(".py"):
            with open(os.path.join(here, name), "rb") as f:
                h.update(name.encode() + f.read())
    return h.hexdigest()[:12]


_SALT = None


def _salt():
    global _SALT
    if _SALT is None:
        _SALT = _runtime_salt()
    return _SALT


def _digest(*items):
    h = hashlib.sha1(_salt().encode())
    for item in items:
        h.update(b"\0")
        h.update(item if isinstance(item, bytes) else repr(item).encode())
    return h.hexdigest()[:24]


def shape_key(shape):
    """A fingerprint of a shape's geometry and placement (moved copies differ)."""
    from OCP.BRepTools import BRepTools
    from OCP.TopTools import TopTools_FormatVersion

    shape = getattr(shape, "part", shape)
    BRepTools.Clean_s(shape.wrapped)
    buf = io.BytesIO()
    BRepTools.Write_s(shape.wrapped, buf, False, False, TopTools_FormatVersion.TopTools_FormatVersion_VERSION_1)
    # Status flags (checked, modified) change as OCC works on a shape; the geometry does not.
    return hashlib.sha1(re.sub(rb"(?m)^[01]{7}\r?\n", b"", buf.getvalue())).hexdigest()


def _cache_path(*parts):
    path = os.path.join(CACHE, *parts)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    return path


def _touch(path):
    try:
        os.utime(path)
    except OSError:
        pass


def _prune_cache(days=21, limit_mb=1500):
    """Drop cache entries unused for weeks, then the oldest past a size limit."""
    if not os.path.isdir(CACHE):
        return
    entries = []
    for root, _dirs, files in os.walk(CACHE):
        for f in files:
            p = os.path.join(root, f)
            try:
                st = os.stat(p)
                entries.append((st.st_mtime, st.st_size, p))
            except OSError:
                pass
    now = time.time()
    total = sum(e[1] for e in entries)
    for mtime, size, p in sorted(entries):
        if now - mtime > days * 86400 or total > limit_mb * 1e6:
            try:
                os.remove(p)
                total -= size
            except OSError:
                pass


def _memo(kind, key, compute):
    """A cached JSON-able result of compute(), keyed by key."""
    path = _cache_path("checks", f"{kind}-{key}.json")
    if os.path.exists(path):
        try:
            with open(path) as f:
                value = json.load(f)["value"]
            _touch(path)
            return value
        except Exception:
            pass
    value = compute()
    try:
        with open(path, "w") as f:
            json.dump({"value": value}, f)
    except (TypeError, OSError):
        pass
    return value


def warn(message):
    """Note something the build did instead of what was asked (a fillet left sharp)."""
    message = str(message)
    _warnings.append(message)
    print(f"[warning] {message}")
    if _started:
        with open(os.path.join(OUT, "warnings.json"), "w") as f:
            json.dump(_warnings, f, indent=1)


# ---------------------------------------------------------------------------
# Parts in their own files
# ---------------------------------------------------------------------------

_PARAM_NAME = re.compile(r"^[A-Z][A-Z0-9_]*$")


def _params():
    """params.py's UPPER_CASE values, freshly imported."""
    if not os.path.exists("params.py"):
        return {}
    import importlib

    if "params" in sys.modules:
        module = importlib.reload(sys.modules["params"])
    else:
        sys.path.insert(0, os.getcwd()) if os.getcwd() not in sys.path else None
        module = importlib.import_module("params")
    return {k: v for k, v in vars(module).items() if _PARAM_NAME.match(k)}


def _local_module(name):
    for candidate in (f"{name}.py", os.path.join("parts", f"{name}.py"), os.path.join(name, "__init__.py")):
        if os.path.isfile(candidate):
            return candidate
    return None


def _scan(path, seen):
    """Names, local modules and data files a source file depends on, recursively."""
    import ast

    if path in seen:
        return
    with open(path, "rb") as f:
        source = f.read()
    seen[path] = {"source": source, "names": set(), "files": set()}
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return
    entry = seen[path]
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            entry["names"].add(node.id)
        elif isinstance(node, ast.Attribute):
            entry["names"].add(node.attr)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) < 300:
            if "/" in node.value or "." in node.value:
                if os.path.isfile(node.value):
                    entry["files"].add(node.value)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
            for mod in mods:
                top = mod.split(".")[0]
                if top and top != "params":
                    local = _local_module(top)
                    if local:
                        _scan(local, seen)


def _part_file(name):
    path = os.path.join("parts", f"{name}.py")
    if not os.path.isfile(path):
        raise FileNotFoundError(f"part('{name}'): {path} not found. Put each part in parts/<name>.py with a build() function.")
    return path


def _part_key(name, overrides):
    path = _part_file(name)
    seen = {}
    _scan(path, seen)
    values = _params()
    names = set().union(*(e["names"] for e in seen.values()))
    used = sorted(n for n in names if n in values)
    files = sorted(set().union(*(e["files"] for e in seen.values())))
    data = []
    for f in files:
        with open(f, "rb") as fh:
            data.append((f, hashlib.sha1(fh.read()).hexdigest()))
    key = _digest(
        "part", name, sorted((p, e["source"]) for p, e in seen.items()),
        [(n, repr(values[n])) for n in used], data, sorted(overrides.items()),
    )
    return key, used


def _build_part(name, overrides):
    import runpy

    path = _part_file(name)
    if os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    _params()  # a fresh params module for the part to import
    ns = runpy.run_path(path, run_name=f"part_{name}")
    if callable(ns.get("build")):
        shape = ns["build"](**overrides)
    elif overrides:
        raise TypeError(f"part('{name}'): overrides need a build() function in {path}")
    else:
        shape = ns.get("part", ns.get("shape", ns.get("result")))
    shape = getattr(shape, "part", shape)
    if not isinstance(shape, Shape) or shape.volume <= 0:
        raise ValueError(f"part('{name}'): build() in {path} must return a solid (got {type(shape).__name__})")
    return shape


def _record_part(name, key, used, seconds):
    _built[:] = [b for b in _built if b["name"] != name] + [
        {"name": name, "key": key, "params": used, "cached": seconds is None, "seconds": None if seconds is None else round(seconds, 2)}
    ]
    if _started:
        with open(os.path.join(OUT, "parts.json"), "w") as f:
            json.dump(_built, f, indent=1)


def _remember(name, shape):
    try:
        _sources[shape.wrapped.TShape()] = name
    except Exception:
        pass
    return shape


def part(name, **overrides):
    """Build parts/<name>.py, or reuse the cached result when nothing it depends on
    changed. The file defines build(**overrides) returning a solid (or sets `part`).
    Name part files after their panda.export name so the app links the two."""
    from build123d import export_brep, import_brep

    _begin()
    key, used = _part_key(name, overrides)
    path = _cache_path("parts", f"{name}-{key}.brep")
    if os.path.exists(path):
        try:
            shape = import_brep(path)
            _touch(path)
            _record_part(name, key, used, None)
            print(f"[part] {name}: cached")
            return _remember(name, shape)
        except Exception:
            pass
    start = time.time()
    shape = _build_part(name, overrides)
    export_brep(shape, path)
    _record_part(name, key, used, time.time() - start)
    print(f"[part] {name}: built in {time.time() - start:.1f} s")
    return _remember(name, shape)


def _build_worker(job):
    name, overrides, path = job
    from build123d import export_brep

    start = time.time()
    try:
        export_brep(_build_part(name, overrides), path)
        return name, time.time() - start, None
    except Exception as error:
        import traceback

        return name, None, f"{type(error).__name__}: {error}\n{traceback.format_exc(limit=6)}"


def parts(*names, **overrides_by_name):
    """Several parts at once: {name: shape}. Uncached ones build in parallel.
    parts("arm", "base", arm={"length": 90}) passes overrides to one part's build()."""
    from build123d import import_brep

    _begin()
    jobs, out = [], {}
    for name in names:
        over = overrides_by_name.get(name, {})
        key, used = _part_key(name, over)
        path = _cache_path("parts", f"{name}-{key}.brep")
        if os.path.exists(path):
            out[name] = (path, key, used, None)
        else:
            jobs.append((name, over, path, key, used))
    if len(jobs) > 1 and (os.cpu_count() or 1) > 1:
        import multiprocessing

        try:
            with multiprocessing.get_context("fork").Pool(min(len(jobs), os.cpu_count())) as pool:
                results = pool.map(_build_worker, [(n, o, p) for n, o, p, _k, _u in jobs])
        except Exception as error:
            print(f"[parts] parallel build unavailable ({error}); building one at a time")
            results = [_build_worker((n, o, p)) for n, o, p, _k, _u in jobs]
    else:
        results = [_build_worker((n, o, p)) for n, o, p, _k, _u in jobs]
    for (name, _o, path, key, used), (_n, seconds, error) in zip(jobs, results):
        if error:
            raise RuntimeError(f"part('{name}') failed:\n{error}")
        out[name] = (path, key, used, seconds)
    shapes = {}
    for name in names:
        path, key, used, seconds = out[name]
        _touch(path)
        _record_part(name, key, used, seconds)
        print(f"[part] {name}: " + ("cached" if seconds is None else f"built in {seconds:.1f} s" if seconds >= 0.1 else "built in under 0.1 s"))
        shapes[name] = _remember(name, import_brep(path))
    return shapes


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
    try:
        source = _sources.get(shape.wrapped.TShape())
    except Exception:
        source = None
    if source is None and any(b["name"] == name for b in _built):
        source = name
    pose = None
    if print_pose is not None:
        try:
            pose = Location(print_pose).to_tuple()
        except Exception:
            pose = repr(print_pose)
    key = _digest("export", shape_key(shape), pose)
    cached = _cache_path("export", key)
    files = {"stl": os.path.join(OUT, f"{name}.stl"), "print": os.path.join(OUT, "print", f"{name}.stl"), "step": os.path.join(OUT, "step", f"{name}.step")}
    geom = None
    if os.path.exists(os.path.join(cached, "geom.json")):
        try:
            with open(os.path.join(cached, "geom.json")) as f:
                geom = json.load(f)
            for kind, path in files.items():
                shutil.copyfile(os.path.join(cached, kind), path)
            _touch(os.path.join(cached, "geom.json"))
        except Exception:
            geom = None
    if geom is None:
        geom = _export_files(shape, print_pose, files)
        try:
            os.makedirs(cached, exist_ok=True)
            for kind, path in files.items():
                shutil.copyfile(path, os.path.join(cached, kind))
            with open(os.path.join(cached, "geom.json"), "w") as f:
                json.dump(geom, f)
        except OSError:
            pass
    _shapes[name] = shape
    size, pb, solids, mesh = geom["size"], geom["print_size"], geom["solids"], geom["mesh"]
    info = {
        "name": name,
        "size": size,
        "print_size": pb,
        "volume_cm3": geom["volume_cm3"],
        "solids": solids,
        "valid": geom["valid"],
        **mesh,
        "color": color,
        "reference": bool(reference),
        "label": str(label).strip()[:60] if label else None,
        "material": None,
        "mass_g": None,
        "process": str(process)[:40] if process else None,
        # Row-major 4x4 taking the assembled STL onto the print STL, so the
        # viewer can animate each part between the two layouts.
        "print_matrix": geom["print_matrix"],
        # The parts/<file>.py it was built from, so the app knows which parameters shape it.
        "source": source,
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
        f"{info['volume_cm3']} cm3, print {pb[0]:.1f} x {pb[1]:.1f} x {pb[2]:.1f}"
        + (" | " + ", ".join(flags) if flags else " | ok")
    )
    return info


def _export_files(shape, print_pose, files):
    """Write the assembled STL, print STL and STEP for one part; returns what they measure."""
    # Merge faces that unions left split on the same plane or cylinder, so no
    # stray seam lines show where pieces were joined.
    try:
        cleaned = shape.clean()
        if cleaned.is_valid and abs(cleaned.volume - shape.volume) < 1e-3 * max(1.0, shape.volume):
            shape = cleaned
    except Exception:
        pass
    export_stl(shape, files["stl"], tolerance=0.02, angular_tolerance=0.1)
    printed = shape if print_pose is None else (print_pose * shape if isinstance(print_pose, Location) else shape.moved(print_pose))
    bb = printed.bounding_box()
    printed = printed.moved(Location((-(bb.min.X + bb.max.X) / 2, -(bb.min.Y + bb.max.Y) / 2, -bb.min.Z)))
    export_stl(printed, files["print"], tolerance=0.02, angular_tolerance=0.1)
    _seal(files["print"])
    export_step(shape, files["step"])
    size = shape.bounding_box().size
    pb = printed.bounding_box().size
    return {
        "size": [round(size.X, 2), round(size.Y, 2), round(size.Z, 2)],
        "print_size": [round(pb.X, 2), round(pb.Y, 2), round(pb.Z, 2)],
        "volume_cm3": round(shape.volume / 1000, 3),
        "solids": len(shape.solids()),
        "valid": bool(shape.is_valid),
        "mesh": _mesh_report(files["stl"]),
        "print_matrix": _relative_matrix(shape, printed),
    }


def interference(a, b, name_a="a", name_b="b", tolerance=0.01):
    """Volume (mm3) where two parts overlap in their assembled positions."""
    vol = _overlap(a, b)
    if vol is None:
        print(f"[interference] {name_a} / {name_b}: check failed")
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


def _overlap(a, b, quiet=True):
    """Overlap volume in mm3 (cached by both shapes' geometry), None when OCC fails."""
    a = getattr(a, "part", a)
    b = getattr(b, "part", b)
    # Boxes apart: nothing can overlap, and the boolean is the slow part.
    ba, bb = a.bounding_box(), b.bounding_box()
    if (ba.min.X > bb.max.X or bb.min.X > ba.max.X or ba.min.Y > bb.max.Y or bb.min.Y > ba.max.Y
            or ba.min.Z > bb.max.Z or bb.min.Z > ba.max.Z):
        return 0.0

    def compute():
        try:
            common = a & b
            return sum(s.volume for s in common.solids()) if common is not None else 0.0
        except Exception:
            return None

    return _memo("overlap", _digest(*sorted([shape_key(a), shape_key(b)])), compute)


def clearance(a, b, name_a="a", name_b="b"):
    """Minimum distance (mm) between two parts in their assembled positions."""
    a = getattr(a, "part", a)
    b = getattr(b, "part", b)
    d = _memo("distance", _digest(*sorted([shape_key(a), shape_key(b)])), lambda: a.distance_to(b))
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


# ---------------------------------------------------------------------------
# Robust details: fillets and chamfers that never crash the build, and edge
# selection by what an operation made rather than by position
# ---------------------------------------------------------------------------

def _edge_list(shape, edges):
    from build123d import Edge

    if edges is None:
        return list(shape.edges())
    if isinstance(edges, Edge):
        return [edges]
    return [e for e in edges if isinstance(e, Edge)]


def _round(shape, edges, size, minimum, what, op):
    shape = getattr(shape, "part", shape)
    picked = _edge_list(shape, edges)
    if not picked:
        warn(f"{what}: no edges selected, left as is")
        return shape
    minimum = size / 4 if minimum is None else minimum
    s = size
    while s >= minimum - 1e-9:
        try:
            res = op(shape, s, picked)
            if _sane(res, shape):
                if s < size - 1e-9:
                    warn(f"{what}: {size:g} mm did not fit, used {s:g} mm on {len(picked)} edge(s)")
                return res
        except Exception:
            pass
        s = round(s * 0.7, 3)
    # Edge by edge, keeping every edge that still rounds at the smallest size.
    kept, best = [], None
    for e in sorted(picked, key=lambda e: -e.length)[:60]:
        try:
            res = op(shape, minimum, kept + [e])
            if _sane(res, shape):
                kept, best = kept + [e], res
        except Exception:
            pass
    if best is not None:
        warn(f"{what}: {size:g} mm did not fit; {len(kept)}/{len(picked)} edge(s) done at {minimum:g} mm, the rest left sharp")
        return best
    warn(f"{what}: could not apply {size:g} mm (down to {minimum:g} mm) to {len(picked)} edge(s); left sharp")
    return shape


def fillet(shape, edges, radius, min_radius=None, what="fillet"):
    """Round edges without ever failing the build. Tries radius, then smaller (down
    to min_radius, default radius/4), then edge by edge; anything it cannot round
    stays sharp and is reported with [warning]. edges: an Edge, a list, or None for all."""
    return _round(shape, edges, radius, min_radius, what, lambda s, r, es: s.fillet(r, es))


def chamfer(shape, edges, length, min_length=None, what="chamfer"):
    """Bevel edges without ever failing the build (same fallbacks as fillet)."""
    return _round(shape, edges, length, min_length, what, lambda s, d, es: s.chamfer(d, None, es))


def _edge_sig(e, digits=3):
    c = e.center()
    return (str(e.geom_type), round(c.X, digits), round(c.Y, digits), round(c.Z, digits), round(e.length, digits))


def new_edges(result, *before):
    """Edges of result that none of the shapes in before had: the edges an operation
    made. After plate + boss they are where the boss meets the plate; after a cut,
    the rim and floor of the pocket. Stays right when dimensions change.
        merged = plate + boss
        merged = fillet(merged, new_edges(merged, plate, boss), 2)"""
    from build123d import ShapeList, Vertex

    result = getattr(result, "part", result)
    old, old_edges = set(), []
    for shape in before:
        shape = getattr(shape, "part", shape)
        old |= {_edge_sig(e) for e in shape.edges()}
        old_edges += list(shape.edges())
    out = []
    for e in result.edges():
        if _edge_sig(e) in old:
            continue
        # A piece of an old edge that the operation trimmed is not a new edge.
        c = e.center()
        mid = Vertex(c.X, c.Y, c.Z)
        box = e.bounding_box()
        trimmed = False
        for o in old_edges:
            ob = o.bounding_box()
            if (ob.min.X - 1e-3 > box.max.X or box.min.X > ob.max.X + 1e-3 or ob.min.Y - 1e-3 > box.max.Y
                    or box.min.Y > ob.max.Y + 1e-3 or ob.min.Z - 1e-3 > box.max.Z or box.min.Z > ob.max.Z + 1e-3):
                continue
            if str(o.geom_type) == str(e.geom_type) and o.distance_to(mid) < 1e-4:
                trimmed = True
                break
        if not trimmed:
            out.append(e)
    return ShapeList(out)


def edges_near(shape, point, distance=0.5):
    """Edges passing within distance (mm) of a point: pick an edge by where it is
    in the design (from your parameters), not by its rank in a sort."""
    from build123d import ShapeList, Vector, Vertex

    shape = getattr(shape, "part", shape)
    v = Vector(point)
    p = Vertex(v.X, v.Y, v.Z)
    return ShapeList(e for e in shape.edges() if e.distance_to(p) <= distance)


def faces_facing(shape, direction, within=5.0):
    """Faces whose outward normal points within `within` degrees of direction,
    e.g. faces_facing(part, (0, 0, 1)) for every upward face."""
    from build123d import ShapeList, Vector

    shape = getattr(shape, "part", shape)
    d = Vector(direction).normalized()
    out = []
    for f in shape.faces():
        try:
            n = f.normal_at(f.center())
        except Exception:
            continue
        if n.get_angle(d) <= within:
            out.append(f)
    return ShapeList(out)


# ---------------------------------------------------------------------------
# Assemblies: joints, motion checks and the bill of materials
# ---------------------------------------------------------------------------

def _save_assembly():
    _begin()
    with open(os.path.join(OUT, "assembly.json"), "w") as f:
        json.dump(_assembly, f, indent=1)


def joint(name, parent, child, kind="revolute", origin=(0, 0, 0), axis=(0, 0, 1), range=(0, 90), rest=0.0, label=None):
    """Record how an exported part moves relative to another, so the viewer can
    move it and motion_check can sweep it. kind: "revolute" (range in degrees,
    about axis through origin) or "slider" (range in mm along axis). rest is the
    joint value the parts were exported at. Children of child move with it."""
    if kind not in ("revolute", "slider"):
        raise ValueError('kind must be "revolute" or "slider"')
    lo, hi = float(range[0]), float(range[1])
    if not lo <= float(rest) <= hi:
        raise ValueError(f"joint {name}: rest {rest} is outside range {range}")
    entry = {
        "name": str(name), "label": str(label or name), "parent": str(parent), "child": str(child), "kind": kind,
        "origin": [float(v) for v in origin], "axis": [float(v) for v in axis], "range": [lo, hi], "rest": float(rest),
        "clashes": None,
    }
    _assembly["joints"] = [j for j in _assembly["joints"] if j["name"] != entry["name"]] + [entry]
    _save_assembly()
    print(f"[joint] {name}: {child} {kind} on {parent}, {lo:g} to {hi:g} {'deg' if kind == 'revolute' else 'mm'}")
    return entry


def _moving(child):
    """The child and every part attached below it through joints."""
    out, todo = [], [child]
    while todo:
        name = todo.pop()
        if name in out:
            continue
        out.append(name)
        todo += [j["child"] for j in _assembly["joints"] if j["parent"] == name]
    return out


def _posed(shape, j, value):
    from build123d import Axis, Location, Vector

    delta = value - j["rest"]
    if abs(delta) < 1e-12:
        return shape
    if j["kind"] == "revolute":
        return shape.rotate(Axis(tuple(j["origin"]), tuple(j["axis"])), delta)
    return shape.moved(Location(Vector(*j["axis"]).normalized() * delta))


def motion_check(name, steps=12, ignore=(), tolerance=0.5):
    """Sweep a joint through its range and report where moving parts overlap the
    rest of the assembly (overlap above tolerance mm3). Returns {"clear": bool,
    "clashes": [{"from", "to", "part", "other", "worst_mm3"}]}, saves the clashes
    for the viewer's slider, and prints a summary.
        r = motion_check("lid_hinge")
        requirement("Lid opens fully without hitting the base", r["clear"], "is", True)"""
    j = next((j for j in _assembly["joints"] if j["name"] == name), None)
    if j is None:
        raise ValueError(f"motion_check: no joint named {name}; call joint() first")
    moving = [n for n in _moving(j["child"]) if n in _shapes]
    still = [n for n in _shapes if n not in moving and n not in ignore]
    if not moving:
        raise ValueError(f"motion_check: export {j['child']} before checking its motion")
    lo, hi = j["range"]
    values = [lo + (hi - lo) * i / max(1, steps) for i in range(steps + 1)]
    hits = {}
    for v in values:
        for m in moving:
            posed = _posed(_shapes[m], j, v)
            for o in still:
                vol = _overlap(posed, _shapes[o])
                if vol is not None and vol > tolerance:
                    hits.setdefault((m, o), []).append((v, vol))
    clashes = []
    step = (hi - lo) / max(1, steps)
    for (m, o), found in hits.items():
        # Merge neighbouring steps into ranges.
        start = prev = found[0][0]
        worst = found[0][1]
        for v, vol in found[1:] + [(None, 0)]:
            if v is not None and v - prev <= step * 1.01:
                prev, worst = v, max(worst, vol)
                continue
            clashes.append({"from": round(start, 3), "to": round(prev, 3), "part": m, "other": o, "worst_mm3": round(worst, 2)})
            if v is not None:
                start = prev = v
                worst = vol
    j["clashes"] = clashes
    _save_assembly()
    unit = "deg" if j["kind"] == "revolute" else "mm"
    if not clashes:
        print(f"[motion] {name}: clear over {lo:g} to {hi:g} {unit} ({steps + 1} positions)")
    for c in clashes:
        print(f"[motion] {name}: CLASH {c['part']} / {c['other']} from {c['from']:g} to {c['to']:g} {unit}, up to {c['worst_mm3']} mm3")
    return {"clear": not clashes, "clashes": clashes}


def hardware(name, qty=1, spec=None, note=None):
    """Add a bought part (screws, inserts, bearings, magnets) to the bill of materials,
    e.g. hardware("Countersunk screw M4 x 16", 2, "ISO 10642")."""
    entry = {"name": str(name)[:80], "qty": int(qty), "spec": str(spec)[:60] if spec else None, "note": str(note)[:120] if note else None}
    _assembly["hardware"] = [h for h in _assembly["hardware"] if h["name"] != entry["name"]] + [entry]
    _save_assembly()
    return entry


# ---------------------------------------------------------------------------
# Measured checks
# ---------------------------------------------------------------------------

def min_wall(name, minimum, label=None, samples=1500):
    """Measure the thinnest wall of an exported part (inward rays from its surface)
    and record it as a requirement. Returns the thickness in mm."""
    import numpy as np

    import printing

    if name not in _shapes:
        raise ValueError(f"min_wall: export {name} first")
    key = _digest("wall", shape_key(_shapes[name]), samples)

    def compute():
        thick = printing.thickness(name, samples)
        finite = np.isfinite(thick)
        return float(thick[finite].min()) if finite.any() else None

    value = _memo("wall", key, compute)
    if value is None:
        warn(f"min_wall {name}: no opposing faces found to measure")
        return None
    requirement(label or f"Thinnest wall, {name}", value, ">=", minimum, "mm", "printing")
    return value
