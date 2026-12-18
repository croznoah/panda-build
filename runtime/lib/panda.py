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
sweeps it and reports clashes. hardware("screw.countersunk.M4x16", 2) adds required
hardware to the bill of materials by catalog ID (see skill hardware).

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

from build123d import Location, Shape, export_step, export_stl

import exact_box  # makes Shape.bounding_box quick on round and spline faces
import exact_volume  # makes Shape.volume right on spline shapes


class _LazyModule:
    """Imports a module on first use. trimesh costs about 0.3 s to import and a fully
    cached build never touches it."""

    def __init__(self, name):
        self._name = name

    def __getattr__(self, attr):
        import importlib

        module = importlib.import_module(self._name)
        globals()[self._name] = module
        return getattr(module, attr)


trimesh = _LazyModule("trimesh")

# The app's range sweep and face-drag probes run model.py with other parameter
# values into a scratch folder: PANDA_PARAMS (JSON overrides), PANDA_OUT, PANDA_CACHE
# (the design's shared cache) and PANDA_SWEEP=1 (measure, write no mesh files).
OUT = os.environ.get("PANDA_OUT") or "out"
CACHE = os.environ.get("PANDA_CACHE") or ".cache"
_SWEEP = os.environ.get("PANDA_SWEEP") == "1"
try:
    _overrides = json.loads(os.environ.get("PANDA_PARAMS") or "{}")
except ValueError:
    _overrides = {}
_started = False
_manifest = []
_requirements = []
_warnings = []
_shapes = {}  # exported name -> shape in its assembled place
_sources = {}  # TShape of a part() result -> its part file name
_part_shapes = {}  # part file name -> the shape part() returned
_traces = {}  # part file name -> its features and which feature made each face (provenance.chain)
_run_state = {}  # exported name -> faces, features, volume and size, for the change report
_run_where = []  # the folder of the first export: the change report is written there
_failed = False
_built = []  # what part() did this run, for the app: cached or rebuilt, and the params each part uses
_assembly = {"joints": [], "hardware": []}


def _begin():
    global _started
    if _started:
        return
    _started = True
    _watch_run()
    shutil.rmtree(OUT, ignore_errors=True)
    for sub in ("", "print", "step"):
        os.makedirs(os.path.join(OUT, sub), exist_ok=True)
    if not _SWEEP:
        _prune_cache()


def _watch_run():
    """Report what this run changed when model.py finishes without an error. The
    app's own probes (range sweep, face drag) write elsewhere and are not reported."""
    if _SWEEP or os.environ.get("PANDA_OUT") or os.environ.get("PANDA_STOP_AFTER"):
        return
    import atexit

    previous = sys.excepthook

    def hook(*exc):
        global _failed
        _failed = True
        previous(*exc)

    sys.excepthook = hook
    atexit.register(_report_changes)


def _report_printing():
    """[print] lines for printed parts whose shape or pose is new: what the agent would
    otherwise measure in a script of its own. Only in the agent's terminal: the app
    rebuilds while the user drags a value and shows printability elsewhere."""
    if os.environ.get("PANDA_AGENT") != "1":
        return
    for info in _manifest:
        name = info["name"]
        if info.get("reference") or info.get("copy_of") or not re.match(r"fdm|fff|3d|print|$", str(info.get("process") or "").lower()) or name not in _shapes:
            continue
        with open(os.path.join(OUT, "print", f"{name}.stl"), "rb") as f:
            key = _digest("printing", name, f.read(), info.get("material"))
        fresh = []

        def measure():
            import printing

            fresh.append(name)
            c = printing.check(name, material=info.get("material") or "PLA", bed=(1e9, 1e9, 1e9))
            return {k: c[k] for k in ("bedContactMM2", "supportMM3", "minWallMM", "grams", "issues")}

        c = _memo("printing", key, measure)
        if fresh:
            wall = f", thinnest wall {c['minWallMM']:.2f} mm" if c["minWallMM"] else ""
            print(f"[print] {name}: {c['bedContactMM2']:.0f} mm2 on the bed, {c['supportMM3'] / 1000:.1f} cm3 of support{wall}, about {c['grams']:.0f} g at 20% infill" + "".join(f" | {i}" for i in c["issues"]))


def _report_changes():
    import provenance

    if _failed or not _run_state:
        return
    # A script may have changed folder since its exports: report where they went,
    # and not at all if that folder is gone (a temporary project).
    if _run_where and os.getcwd() != _run_where[0]:
        if not os.path.isdir(_run_where[0]):
            return
        os.chdir(_run_where[0])
    try:
        _write_design_map()
    except Exception as error:
        print(f"[map] skipped ({type(error).__name__}: {error})")
    try:
        _report_printing()
    except Exception as error:
        print(f"[print] skipped ({type(error).__name__}: {error})")
    for item in _assembly["hardware"]:
        missing = set(item["parts"]) - {p["name"] for p in _manifest}
        if missing:
            print(f"[warning] {item['name']} links to unknown exports: {sorted(missing)}")
    last = os.path.join(CACHE, "last_run.json")
    checks = {r["name"]: {"value": r["value"], "passed": r["passed"], "unit": r.get("unit") or ""} for r in _requirements}
    state = {"version": 2, "parts": _run_state, "checks": checks}

    def read(path):
        try:
            with open(path) as f:
                data = json.load(f)
        except (OSError, ValueError):
            return None
        return data if data.get("version") == 2 else {"parts": data, "checks": {}}

    old = read(last)
    base = read(os.path.join(".panda", "turn_base.json"))
    try:
        out = {}
        if old is not None:
            report = provenance.diff_runs(old["parts"], _run_state)
            checks_changed = provenance.diff_checks(old["checks"], checks)
            lines = provenance.format_changes(report) + provenance.format_checks(checks_changed)
            out.update(since_last_run=report, checks_since_last_run=checks_changed)
            if base is not None:
                # The whole change since the user's request (the app shows it); printed
                # from the second run of a turn, when it differs from the line above.
                total = provenance.diff_runs(base["parts"], _run_state)
                total_checks = provenance.diff_checks(base["checks"], checks)
                if base != old:
                    label = "[since your request]"
                    lines += provenance.format_changes(total, label, quiet=True) + provenance.format_checks(total_checks, label)
                    if not any(e["status"] == "changed" or e["status"] in ("added", "removed") for e in total.values()):
                        lines.append(f"{label} no geometry change")
                out.update(since_request=total, checks_since_request=total_checks)
            if lines:
                print("\n".join(lines))
            os.makedirs(OUT, exist_ok=True)
            with open(os.path.join(OUT, "changes.json"), "w") as f:
                json.dump(out, f, indent=1)
        os.makedirs(CACHE, exist_ok=True)
        with open(last, "w") as f:
            json.dump(state, f)
        sys.stdout.flush()
    except Exception as error:
        print(f"[changes] skipped ({type(error).__name__}: {error})")


def _write_design_map():
    """out/design_map.md: where everything is, so an edit starts at the right lines
    instead of reading every file."""
    lines = ["# Design map", "Written by each model.py run. Open only the lines you need (read_file offset/limit).", ""]
    if os.path.exists("params.py"):
        try:
            import params_info

            entries = params_info.read("params.py")
            sections = {}
            for e in entries:
                sections.setdefault(e.get("group") or "Other", []).append(e)
            lines.append("## params.py")
            for group, es in sections.items():
                plain = [f"{e['name']}={e['value']:g}" for e in es if e["editable"]]
                derived = [f"{e['name']}" for e in es if not e["editable"]]
                lines.append(f"- {group} (line {es[0]['line']}): " + ", ".join(plain) + (f"; worked out: {', '.join(derived)}" if derived else ""))
            lines.append("")
        except Exception:
            pass
    exports = {}
    for info in _manifest:
        if info.get("source"):
            exports.setdefault(info["source"], []).append(info)
    lines.append("## Parts")
    for b in _built:
        name = b["name"]
        path = os.path.join("parts", f"{name}.py")
        try:
            with open(path, encoding="utf-8") as f:
                count = len(f.read().splitlines())
        except OSError:
            count = 0
        names = [i["name"] for i in exports.get(name, [])]
        label = next((i.get("label") for i in exports.get(name, []) if i.get("label")), None)
        head = f"- {name}" + (f' "{label}"' if label else "") + f" — {path} ({count} lines)"
        if names and names != [name]:
            head += f", exported as {', '.join(names)}"
        head += " — rebuilt" if not b["cached"] else ""
        trace = _traces.get(name)
        if not trace:
            lines.append(head + f" — no features; uses {', '.join(b['params']) or 'no params'}")
            continue
        lines.append(head)
        for step in trace["features"]:
            span = f"{step['lines'][0]}-{step['lines'][1]}" if step.get("lines") else "?"
            doc = f" {step['doc']}" if step.get("doc") else ""
            uses = f" [{', '.join(step['params'])}]" if step.get("params") else ""
            lines.append(f"  - {step['name']} {span}:{doc}{uses} ({step.get('faces', 0)} face{'' if step.get('faces', 0) == 1 else 's'})")
    lines += _param_index()
    inline = [i["name"] for i in _manifest if not i.get("source") and not i.get("reference")]
    refs = [i["name"] for i in _manifest if i.get("reference")]
    if inline:
        lines.append(f"- made in model.py: {', '.join(inline)}")
    if refs:
        lines.append(f"- reference geometry: {', '.join(refs)}")
    if _assembly["joints"]:
        lines += ["", "## Joints (model.py)"]
        for j in _assembly["joints"]:
            lines.append(f"- {j['name']}: {j['child']} {j['kind']} on {j['parent']}" + (f", follows {j['follows']}" if j.get("follows") else ""))
    if _requirements:
        lines += ["", "## Checks"]
        for r in _requirements:
            lines.append(f"- {'PASS' if r['passed'] else 'FAIL'} {r['name']}: {r['value']} {r.get('unit') or ''}".rstrip())
    try:
        import glob

        import lint

        files = sorted(glob.glob(os.path.join("parts", "*.py")))
        found = lint.lint_files(files, files + (["model.py"] if os.path.exists("model.py") else []))
        if found:
            counts = {}
            for x in found:
                counts.setdefault(x["file"], {}).setdefault(x["rule"], 0)
                counts[x["file"]][x["rule"]] += 1
            lines += ["", "## Lint (fix in the code you touch; python -m lint <file> for lines)"]
            for path, rules in counts.items():
                lines.append(f"- {path}: " + ", ".join(f"{n} {r}" for r, n in rules.items()))
    except Exception:
        pass
    os.makedirs(OUT, exist_ok=True)
    with open(os.path.join(OUT, "design_map.md"), "w") as f:
        f.write("\n".join(lines) + "\n")


def _param_index():
    """'## Who uses each parameter': for each parameter used in more than one place,
    the part features and model.py lines that read it, so a change that spans parts
    starts from a list instead of a search."""
    import ast

    users = {}
    for b in _built:
        trace = _traces.get(b["name"])
        if trace:
            for step in trace["features"]:
                for p in step.get("params") or []:
                    users.setdefault(p, []).append(f"{b['name']}/{step['name']}")
        else:
            for p in b.get("params") or []:
                users.setdefault(p, []).append(b["name"])
    try:
        with open("model.py", encoding="utf-8") as f:
            tree = ast.parse(f.read())
        lines_by = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and _PARAM_NAME.match(node.id) and not isinstance(getattr(node, "ctx", None), ast.Store):
                lines_by.setdefault(node.id, set()).add(node.lineno)
        for p, nums in lines_by.items():
            if p in _params():
                nums = sorted(nums)
                users.setdefault(p, []).append("model.py:" + ",".join(map(str, nums[:6])) + ("…" if len(nums) > 6 else ""))
    except (OSError, SyntaxError):
        pass
    shared = {p: u for p, u in users.items() if len(u) > 1}
    if not shared:
        return []
    out = ["", "## Who uses each parameter (more than one place)"]
    for p in sorted(shared):
        out.append(f"- {p}: {', '.join(shared[p])}")
    return out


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
    """Note something the build did instead of what was asked (a fillet left sharp).
    Inside a feature the message names the part and feature it came from."""
    message = str(message)
    try:
        import provenance

        if provenance._current:
            message = f"{provenance._context.get('part') or 'part'} / {provenance._current}: {message}"
    except Exception:
        pass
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

    if _overrides:
        module = patched_params(_overrides)
        return {k: v for k, v in vars(module).items() if _PARAM_NAME.match(k)}
    if "params" in sys.modules:
        module = importlib.reload(sys.modules["params"])
    else:
        sys.path.insert(0, os.getcwd()) if os.getcwd() not in sys.path else None
        module = importlib.import_module("params")
    return {k: v for k, v in vars(module).items() if _PARAM_NAME.match(k)}


def patched_params(overrides, path="params.py"):
    """params.py run with some plain values replaced (derived values follow), installed
    as the params module so `from params import X` sees the new values."""
    import types

    from params_info import patch_source

    with open(path, encoding="utf-8") as f:
        source = patch_source(f.read(), overrides)
    module = types.ModuleType("params")
    module.__file__ = os.path.abspath(path)
    exec(compile(source, module.__file__, "exec"), module.__dict__)
    sys.modules["params"] = module
    return module


def _local_modules(name):
    """The project's files that importing a dotted name runs: helpers, parts/_common."""
    found = []
    steps = name.split(".")
    for n in range(1, len(steps) + 1):
        base = os.path.join(*steps[:n])
        for candidate in (f"{base}.py", os.path.join("parts", f"{base}.py"), os.path.join(base, "__init__.py")):
            if os.path.isfile(candidate):
                found.append(candidate)
                break
    return found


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
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            else:  # from parts._common import x, or from parts import _common
                mods = [f"{node.module}.{a.name}" for a in node.names] if node.module else []
            for mod in mods:
                if mod.split(".")[0] != "params":
                    for local in _local_modules(mod):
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


def _build_part(name, overrides, cache_path=None):
    """Build parts/<name>.py. With cache_path, the feature trace (when build() runs
    a panda.chain) is saved beside the cached solid as <cache_path>.trace.json."""
    import runpy

    import provenance

    path = _part_file(name)
    if os.getcwd() not in sys.path:
        sys.path.insert(0, os.getcwd())
    _params()  # a fresh params module for the part to import
    provenance._context.update(part=name, file=path, overrides=dict(overrides))
    provenance._last_trace = None
    try:
        ns = runpy.run_path(path, run_name=f"part_{name}")
        if callable(ns.get("build")):
            shape = ns["build"](**overrides)
        elif overrides:
            raise TypeError(f"part('{name}'): overrides need a build() function in {path}")
        else:
            shape = ns.get("part", ns.get("shape", ns.get("result")))
    finally:
        provenance._context.update(part=None, file=None, overrides={})
    shape = getattr(shape, "part", shape)
    if not isinstance(shape, Shape) or shape.volume <= 0:
        raise ValueError(f"part('{name}'): build() in {path} must return a solid (got {type(shape).__name__})")
    trace = provenance._last_trace if provenance._last_trace and provenance._last_trace.get("part") == name else None
    if cache_path:
        trace_file = cache_path + ".trace.json"
        try:
            if trace:
                with open(trace_file, "w") as f:
                    json.dump(trace, f)
            elif os.path.exists(trace_file):
                os.remove(trace_file)
        except OSError:
            pass
    return shape


_linted = set()


def _lint(names):
    """[lint] lines for part files that rebuilt this run (never for the app's probes)."""
    if _SWEEP or os.environ.get("PANDA_OUT") or os.environ.get("PANDA_STOP_AFTER"):
        return
    try:
        import glob

        import lint

        paths = [os.path.join("parts", f"{n}.py") for n in names if n not in _linted]
        _linted.update(names)
        if not paths:
            return
        others = sorted(glob.glob(os.path.join("parts", "*.py"))) + (["model.py"] if os.path.exists("model.py") else [])
        for line in lint.format_lines(lint.lint_files(paths, others)):
            print(line)
    except Exception as error:  # the lint must never cost a build
        print(f"[lint] skipped ({type(error).__name__}: {error})")


def _record_part(name, key, used, seconds):
    _built[:] = [b for b in _built if b["name"] != name] + [
        {"name": name, "key": key, "params": used, "cached": seconds is None, "seconds": None if seconds is None else round(seconds, 2)}
    ]
    if _started:
        with open(os.path.join(OUT, "parts.json"), "w") as f:
            json.dump(_built, f, indent=1)


def _remember(name, shape, cache_path=None, built=False):
    try:
        _sources[shape.wrapped.TShape()] = name
    except Exception:
        pass
    _part_shapes[name] = shape
    _traces.pop(name, None)
    if cache_path and os.path.exists(cache_path + ".trace.json"):
        try:
            with open(cache_path + ".trace.json") as f:
                trace = json.load(f)
            if not built:  # nothing in this part rebuilt this run
                for step in trace["features"]:
                    step["cached"], step["seconds"] = True, None
            _traces[name] = trace
            _touch(cache_path + ".trace.json")
        except (OSError, ValueError, KeyError):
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
            return _remember(name, shape, path)
        except Exception:
            pass
    start = time.time()
    shape = _build_part(name, overrides, path)
    export_brep(shape, path)
    _record_part(name, key, used, time.time() - start)
    print(f"[part] {name}: built in {time.time() - start:.1f} s")
    _lint([name])
    return _remember(name, shape, path, built=True)


def _build_worker(job):
    name, overrides, path = job
    from build123d import export_brep

    start = time.time()
    try:
        export_brep(_build_part(name, overrides, path), path)
        return name, time.time() - start, None
    except Exception as error:
        import traceback

        return name, None, f"{type(error).__name__}: {error}\n{traceback.format_exc(limit=6)}"


def _forked_builds(jobs, limit):
    """_build_worker for each job, each in its own forked process, limit at a time.
    A process that dies (OpenCascade can segfault on hard geometry) gives that part
    an error instead of hanging the build, as a crashed multiprocessing.Pool worker would."""
    import multiprocessing
    import multiprocessing.connection

    ctx = multiprocessing.get_context("fork")

    def child(job, result_file):
        try:
            out = _build_worker(job)
        except BaseException as exc:  # noqa: BLE001
            out = (job[0], None, f"{type(exc).__name__}: {exc}")
        with open(result_file, "w") as f:
            json.dump(out, f)
        # The part's own [warning] lines go to the build log too.
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(0)

    results, pending, running = {}, list(jobs), {}
    while pending or running:
        while pending and len(running) < limit:
            job = pending.pop(0)
            result_file = job[2] + f".{os.getpid()}.result"
            proc = ctx.Process(target=child, args=(job, result_file))
            proc.start()
            running[proc] = (job, result_file)
        multiprocessing.connection.wait([p.sentinel for p in running], timeout=1)
        for proc in [p for p in running if not p.is_alive()]:
            job, result_file = running.pop(proc)
            proc.join()
            try:
                with open(result_file) as f:
                    results[job[0]] = tuple(json.load(f))
                os.remove(result_file)
            except (OSError, ValueError):
                code = proc.exitcode
                why = f"signal {-code}" if code is not None and code < 0 else f"exit {code}"
                results[job[0]] = (job[0], None, f"the build process crashed ({why}) inside OpenCascade, usually on a fillet, "
                                   "shell or boolean of hard geometry. Build this part alone to find the step: "
                                   f"python -c \"import sys; sys.path.insert(0, 'parts'); import {job[0]}; {job[0]}.build()\"")
    return [results[job[0]] for job in jobs]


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
    if len(jobs) > 1 and (os.cpu_count() or 1) > 1 and not os.environ.get("PANDA_STOP_AFTER"):
        try:
            results = _forked_builds([(n, o, p) for n, o, p, _k, _u in jobs], min(len(jobs), os.cpu_count()))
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
        shapes[name] = _remember(name, import_brep(path), path, built=seconds is not None)
    _lint([name for name in names if out[name][3] is not None])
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


def _same_as(shape, name):
    """The earlier exported part this one is a copy of (same solid, moved), or None:
    the same B-rep moved (shape.moved / Location * shape) or an identical rebuild,
    judged by volume, area and sorted size."""
    sig = _signature(shape)
    for other, info in list(_instances.items()):
        if other == name:
            continue
        try:
            if info["wrapped"] is not None and shape.wrapped.IsPartner(info["wrapped"]):
                return info["root"]
        except Exception:
            pass
        a = info["sig"]
        if a and sig and all(abs(x - y) <= 1e-4 * max(1.0, abs(x)) for x, y in zip(a, sig)) and _rigid_match(info["shape"], shape):
            return info["root"]
    return None


def _rigid_match(a, b):
    """True when a turn and a shift (no mirroring) puts a exactly onto b: the
    principal axes are lined up each proper way and the leftover volume checked.
    A mirrored (left/right) part is not a copy. Unsure cases answer False."""
    try:
        import itertools

        import numpy as np
        from build123d import CenterOf
        from OCP.gp import gp_Trsf
        from OCP.TopLoc import TopLoc_Location

        ca, cb = a.center(CenterOf.MASS), b.center(CenterOf.MASS)
        wa, va = np.linalg.eigh(np.array(a.matrix_of_inertia))
        wb, vb = np.linalg.eigh(np.array(b.matrix_of_inertia))
        if np.any(np.abs(wa - wb) > 1e-3 * max(1.0, float(np.max(np.abs(wa))))):
            return False
        tol = 1e-4 * max(1.0, a.volume)
        # A plain shift first: the usual copy, and the one symmetric parts' axes can't pin down.
        turns = [np.eye(3)] + [(vb * np.array(signs)) @ va.T for signs in itertools.product((1, -1), repeat=3)]
        for r in turns:
            if np.linalg.det(r) < 0:  # that one mirrors
                continue
            t = np.array([cb.X, cb.Y, cb.Z]) - r @ np.array([ca.X, ca.Y, ca.Z])
            trsf = gp_Trsf()
            trsf.SetValues(*r[0], t[0], *r[1], t[1], *r[2], t[2])
            moved = a.moved(Location(TopLoc_Location(trsf)))
            if (moved - b).volume + (b - moved).volume < tol:
                return True
        return False
    except Exception:
        return False


def _signature(shape):
    try:
        bb = shape.bounding_box().size
        return (round(shape.volume, 4), round(shape.area, 4), *sorted(round(v, 4) for v in (bb.X, bb.Y, bb.Z)))
    except Exception:
        return None


_instances = {}


def export(shape, name, print_pose=None, color=None, reference=False, label=None, material=None, process=None, group=None, face_params=None):
    """Export one part. face_params maps outer planes in assembly coordinates to
    (parameter name, outward mm per unit), e.g. {"+z": ("HEIGHT", 1)}. print_pose: a Location/Rot applied before laying it on the bed.
    group: the subassembly it belongs to, such as "Hinge" or "Drive train": the
    parts list folds each group, and drawings and the BOM keep them together.
    Exporting the same solid again at another place (shape.moved(loc)) is
    recorded as a copy: the BOM counts it, the viewer lists them as one row.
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
    group = str(group).strip()[:60] if group else None
    copy_of = None if reference else _same_as(shape, name)
    if not reference:
        _instances[name] = {"wrapped": getattr(shape, "wrapped", None), "shape": shape, "sig": _signature(shape), "root": copy_of or name}
    if _SWEEP:
        return _export_measure(shape, name, source, reference, label, group, copy_of)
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
    if not reference:
        _write_features(name, shape, source)
    size, pb, solids, mesh = geom["size"], geom["print_size"], geom["solids"], geom["mesh"]
    info = {
        "name": name,
        "size": size,
        "print_size": pb,
        "volume_cm3": geom["volume_cm3"],
        "solids": solids,
        **({"volume_was_cm3": geom["volume_was_cm3"]} if geom["volume_was_cm3"] is not None else {}),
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
        "group": group,
        # The first exported part this is a copy of (same solid at another place).
        "instance_of": copy_of,
    }
    if face_params and not reference:
        info["face_params"] = face_params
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
    if not reference:
        try:
            import provenance

            built = any(b["name"] == source and not b["cached"] for b in _built) if source else False
            _run_where[:] = _run_where or [os.getcwd()]
            _run_state[name] = provenance.part_state(shape, _face_owners(shape, source) if source else None, info, built)
        except Exception as error:
            print(f"[changes] {name}: not tracked ({type(error).__name__}: {error})")
    flags = ["reference, not printed"] if reference else []
    if copy_of:
        flags.append(f"copy of {copy_of}")
    if not info["valid"]:
        flags.append("INVALID B-REP")
    if not mesh["watertight"]:
        flags.append("MESH NOT WATERTIGHT")
    if solids != 1:
        flags.append(f"{solids} SOLIDS (expected 1 per part)")
    print(
        f"[export] {name}: {info['size'][0]} x {info['size'][1]} x {info['size'][2]} mm, "
        f"{info['volume_cm3']} cm3, print {pb[0]:.1f} x {pb[1]:.1f} x {pb[2]:.1f}"
        + (" | " + ", ".join(flags) if flags else " | one valid solid, watertight mesh")
    )
    return info


def _face_maps(shape, source):
    """{owners, tags, copies}, each keyed by fingerprint in the exported place, for
    an exported part built by a chain; None for other parts."""
    import provenance

    trace = _traces.get(source)
    if not trace:
        return None
    maps = {k: trace.get(k, {}) for k in ("owners", "tags", "copies")}
    src = _part_shapes.get(source)
    out = {k: {} for k in maps}
    try:
        same = src is not None and shape.wrapped.IsPartner(src.wrapped)
    except Exception:
        same = False
    pairs = zip(src.faces(), shape.faces()) if same else ((f, f) for f in shape.faces())
    # The part itself or a moved copy: faces come in the same order.
    for a, b in pairs:
        fa, fb = provenance.fingerprint(a), provenance.fingerprint(b)
        for k, m in maps.items():
            if fa in m:
                out[k][fb] = m[fa]
    return out


def _face_owners(shape, source):
    """{fingerprint in the exported place: feature} for an exported part built by a chain."""
    maps = _face_maps(shape, source)
    return maps["owners"] if maps else None


def _write_features(name, shape, source):
    """out/features/<name>.json: the part's features (name, lines, params, cached or
    rebuilt this run) and which feature made each face, for the app and the change report."""
    try:
        maps = _face_maps(shape, source)
        if maps is None:
            return
        trace = _traces[source]
        os.makedirs(os.path.join(OUT, "features"), exist_ok=True)
        with open(os.path.join(OUT, "features", f"{name}.json"), "w") as f:
            json.dump({"part": source, "file": trace["file"], "features": trace["features"], "faces": maps["owners"],
                       "tags": maps["tags"], "copies": maps["copies"]}, f, indent=1)
    except Exception as error:  # never fail an export over the trace
        print(f"[features] {name}: trace skipped ({type(error).__name__}: {error})")


class StopBuild(BaseException):
    """Raised by export() when PANDA_STOP_AFTER names the part just exported: the
    app's face-drag probe needs that one part, not the rest of model.py."""

    def __init__(self, shape):
        super().__init__("stop")
        self.shape = shape


def _export_measure(shape, name, source, reference, label, group=None, copy_of=None):
    """Sweep mode: what the checks need, without meshing or writing files."""
    _shapes[name] = shape
    if os.environ.get("PANDA_STOP_AFTER") == name:
        raise StopBuild(shape)
    box = shape.bounding_box()
    size = box.size
    info = {
        "bounds": [*box.min, *box.max],
        "name": name, "size": [round(size.X, 2), round(size.Y, 2), round(size.Z, 2)],
        "volume_cm3": round(shape.volume / 1000, 3), "solids": len(shape.solids()), "valid": bool(shape.is_valid),
        "reference": bool(reference), "label": label, "source": source,
        "group": group, "instance_of": copy_of,
    }
    _manifest.append(info)
    with open(os.path.join(OUT, "manifest.json"), "w") as f:
        json.dump(_manifest, f, indent=1)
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
    volume, before = round(shape.volume / 1000, 3), round(exact_volume.fixed_sample_volume(shape) / 1000, 3)
    return {
        "size": [round(size.X, 2), round(size.Y, 2), round(size.Z, 2)],
        "print_size": [round(pb.X, 2), round(pb.Y, 2), round(pb.Z, 2)],
        "volume_cm3": volume,
        # What older versions reported, so a part's revision does not move on for a better number.
        "volume_was_cm3": before if before != volume else None,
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


# ---------------------------------------------------------------------------
# Tolerances, fits, GD&T and stack-ups: out/tolerances.json, drawn on each part's sheet
# ---------------------------------------------------------------------------

_tol = {"general": "ISO 2768-m", "features": [], "stackups": []}

# Characteristic -> the symbol drawn in the feature control frame.
GDT = {
    "flatness": "⏥", "straightness": "—", "circularity": "○", "cylindricity": "/○/",
    "perpendicularity": "⊥", "parallelism": "∥", "angularity": "∠",
    "position": "⊕", "concentricity": "◎", "symmetry": "≡",
    "profile": "◠", "line profile": "⌒", "runout": "↗", "total runout": "↗↗",
}


def _write_tol():
    _begin()
    with open(os.path.join(OUT, "tolerances.json"), "w") as f:
        json.dump(_tol, f, indent=1)


def _add_feature(entry):
    key = (entry["part"], entry["feature"], entry["kind"])
    _tol["features"][:] = [e for e in _tol["features"] if (e["part"], e["feature"], e["kind"]) != key] + [entry]
    _write_tol()


def general_tolerance(cls="m"):
    """The ISO 2768 class for every dimension without its own tolerance: "f" fine,
    "m" medium (the default), "c" coarse, "v" very coarse. Shown on every drawing."""
    cls = str(cls).strip().lower()[-1:]
    if cls not in "fmcv":
        raise ValueError('general_tolerance takes "f", "m", "c" or "v"')
    _tol["general"] = f"ISO 2768-{cls}"
    _write_tol()


def tolerance(part, feature, nominal, upper, lower=None, unit="mm"):
    """A toleranced size on a part's drawing, with signed deviations as ISO writes
    them: tolerance("bracket", "slot width", 6, 0.1) is 6 ±0.1;
    tolerance("bracket", "boss height", 12, 0, -0.05) is 12 +0/−0.05.
    lower defaults to -upper. Returns the (low, high) limits."""
    upper = float(upper)
    lower = -abs(upper) if lower is None else float(lower)
    if lower > upper:
        upper, lower = lower, upper
    nominal = float(nominal)
    lo, hi = nominal + lower, nominal + upper
    _add_feature({"part": part, "feature": str(feature)[:40], "kind": "size", "nominal": nominal,
                  "upper": upper, "lower": lower, "limits": [round(lo, 4), round(hi, 4)], "unit": unit})
    return lo, hi


def fit(spec, size, hole=None, shaft=None):
    """An ISO 286 fit between a hole and a shaft: fit("H7/g6", 8, hole=("frame", "pin bore"),
    shaft=("pin", "pin")). Each side gets its limits on its own drawing. Returns
    standards.fit(spec, size): hole and shaft limits, clearance range and kind."""
    from standards import fit as _iso_fit

    info = _iso_fit(spec, size)
    hole_code, shaft_code = spec.split("/")
    for side, where, code in (("hole", hole, hole_code), ("shaft", shaft, shaft_code)):
        if where:
            part, feature = where
            lo, hi = info[side]
            _add_feature({"part": part, "feature": str(feature)[:40], "kind": "fit", "nominal": float(size), "code": code,
                          "fit": spec, "side": side, "limits": [lo, hi], "unit": "mm", "fit_kind": info["kind"]})
    print(f"[fit] Ø{size} {spec}: {info['kind']}, clearance {info['min_clearance']:+.4f} to {info['max_clearance']:+.4f} mm")
    return info


def datum(part, letter, feature):
    """Name a datum feature on a part's drawing: datum("frame", "A", "bottom face")."""
    letter = str(letter).strip().upper()[:2]
    _add_feature({"part": part, "feature": str(feature)[:40], "kind": "datum", "letter": letter})


def gdt(part, feature, characteristic, value, datums="", diameter=False):
    """A geometric tolerance (feature control frame) on a part's drawing:
    gdt("frame", "pin bore", "position", 0.05, "A B", diameter=True)
    gdt("plate", "top face", "flatness", 0.1). characteristic is one of GDT."""
    kind = str(characteristic).lower().strip()
    if kind not in GDT:
        raise ValueError(f"characteristic must be one of {sorted(GDT)}")
    datums = " ".join(str(datums).replace(",", " ").upper().split())
    _add_feature({"part": part, "feature": str(feature)[:40], "kind": "gdt:" + kind, "characteristic": kind,
                  "symbol": GDT[kind], "value": float(value), "diameter": bool(diameter), "datums": datums})


def stackup(name, dims, min=None, max=None, unit="mm"):
    """Tolerance stack-up of a gap or length made of several dimensions, checked
    worst case (and given statistically, RSS). dims is a list of
    (label, nominal, upper, lower, direction): signed deviations as in tolerance()
    (lower defaults to -upper), direction +1 adds to the gap and -1 takes from it
    (default +1). A fit's limits go in as they are: ("Pin", 8, -0.005, -0.014, -1).
        stackup("Lid side gap", [("Box inside", 60, 0.1), ("Lid plug", 59.4, 0.1, -0.1, -1)], min=0.1)
    Recorded as a requirement on the worst case. Returns the result."""
    rows = []
    nominal = wc_lo = wc_hi = mid = var = 0.0
    for d in dims:
        d = list(d) + [None] * (5 - len(d))
        label, n, upper, lower, sign = d[:5]
        upper = float(upper or 0)
        lower = -abs(upper) if lower is None else float(lower)
        if lower > upper:
            upper, lower = lower, upper
        sign = -1 if (sign is not None and float(sign) < 0) else 1
        n = float(n)
        lo, hi = n + lower, n + upper
        nominal += sign * n
        wc_lo += lo if sign > 0 else -hi
        wc_hi += hi if sign > 0 else -lo
        mid += sign * (lo + hi) / 2
        var += ((hi - lo) / 2) ** 2
        rows.append({"label": str(label)[:40], "nominal": n, "upper": upper, "lower": lower, "direction": sign})
    rss = var ** 0.5
    wc_lo, wc_hi = round(wc_lo, 6), round(wc_hi, 6)
    out = {"name": str(name)[:60], "dims": rows, "nominal": round(nominal, 4), "worst": [round(wc_lo, 4), round(wc_hi, 4)],
           "rss": [round(mid - rss, 4), round(mid + rss, 4)], "min": min, "max": max, "unit": unit}
    print(f"[stackup] {name}: nominal {nominal:.3f} {unit}, worst case {wc_lo:.3f} to {wc_hi:.3f}, RSS {mid - rss:.3f} to {mid + rss:.3f}")
    if min is not None and max is not None:
        worst = wc_lo if wc_lo < min else wc_hi if wc_hi > max else wc_lo
        out["passed"] = requirement(f"{name} (worst case)", worst, "between", (min, max), unit, "stack-up")
    elif min is not None:
        out["passed"] = requirement(f"{name} (worst case)", wc_lo, ">=", min, unit, "stack-up")
    elif max is not None:
        out["passed"] = requirement(f"{name} (worst case)", wc_hi, "<=", max, unit, "stack-up")
    _tol["stackups"][:] = [x for x in _tol["stackups"] if x["name"] != out["name"]] + [out]
    _write_tol()
    return out


_dfm = {}


def dfm(name, process="cnc", strict=False, **options):
    """Check an exported part can be made by process: "cnc" (3-axis milling),
    "sheet" (sheet metal) or "molding" (injection moulding). Options override
    dfm.PROCESSES, such as dfm("bracket", "cnc", tool_radius=1.5) or
    dfm("cover", "molding", pull=(0, 0, 1), draft=1.5). Prints each finding,
    writes out/dfm.json and records a requirement that fails on errors (and on
    warnings too with strict=True). Returns the report."""
    import dfm as _dfm_mod

    if name not in _shapes:
        raise KeyError(f"dfm: export {name!r} first")
    started = time.time()
    report = _dfm_mod.check(_shapes[name], process, **options)
    report["seconds"] = round(time.time() - started, 2)
    _dfm[name] = report
    with open(os.path.join(OUT, "dfm.json"), "w") as f:
        json.dump(_dfm, f, indent=1)
    errors = sum(f["severity"] == "error" for f in report["findings"])
    warns = len(report["findings"]) - errors
    for f in report["findings"]:
        print(f"[dfm] {name} {f['severity'].upper()} {f['check']}: {f['message']}" + (f" (at {f['at']})" if f.get("at") else ""))
    ok = not errors and not (strict and warns)
    summary = "no issues" if not report["findings"] else f"{errors} error{'s' if errors != 1 else ''}, {warns} warning{'s' if warns != 1 else ''}"
    requirement(f"{name} makeable by {report['process']} ({summary})", ok, "is", True, "", "dfm")
    return report


def _check(name, value, op, target, unit="", source=""):
    """Record one requirement check. Returns whether it passed and the line to print."""
    _begin()
    number = not isinstance(value, str) and type(value).__name__ not in ("bool", "bool_")
    if op in ("is", "==") and (op == "is" or not number):
        if not number and not isinstance(value, str):  # yes/no: a target in words just describes it
            value = bool(value)
            ok = value == bool(target) if type(target).__name__ in ("bool", "bool_") else value
        elif number and not isinstance(target, (str, type(None), bool)):
            ok = abs(float(value) - float(target)) <= 1e-6
        elif target is None or isinstance(target, bool):
            ok = bool(value) == (target is not False)
        else:
            ok = str(value) == str(target)
    else:
        if op not in _OPS:
            raise ValueError(f"op must be one of {list(_OPS)} or 'is'")
        if isinstance(value, str):
            raise ValueError(f"requirement({name!r}): {value!r} is text, so compare it with op 'is'")
        ok = bool(_OPS[op](float(value), target))
    shown = value if isinstance(value, (str, bool)) else round(float(value), 3)
    entry = {"name": str(name)[:80], "value": shown, "op": op, "target": target, "unit": unit, "source": str(source)[:40], "passed": ok}
    _requirements[:] = [r for r in _requirements if r["name"] != entry["name"]] + [entry]
    with open(os.path.join(OUT, "requirements.json"), "w") as f:
        json.dump(_requirements, f, indent=1)
    tgt = f"{target[0]} to {target[1]}" if op == "between" else target
    rule = (f" (== {target})" if isinstance(target, str) and not isinstance(shown, bool) else "") if op == "is" else f" ({op} {tgt} {unit})".replace(" )", ")")
    return ok, (f"[requirement] {'PASS' if ok else 'FAIL'} {name}: {shown}{' ' + unit if unit and op != 'is' else ''}{rule}")


def requirement(name, value, op, target, unit="", source=""):
    """Record and print one requirement check, such as
    requirement("Fits printer bed X", size.X, "<=", 220, "mm", "user").
    op is <=, <, >=, >, == or "between" (target=(lo, hi)). value=True/False with
    op="is" records a yes/no check; with text it compares names (material). Returns whether it passed."""
    ok, line = _check(name, value, op, target, unit, source)
    print(line)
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
    _print_holes(merged)
    return merged


_holes_shown = set()


def _print_holes(found):
    """One line per kind, size and direction. The caller has every entry; a model with
    many rounded edges or a call per check would otherwise print hundreds of lines."""
    groups = {}
    for h in found:
        axis = [abs(v) for v in h["axis"]]
        way = "XYZ"[axis.index(max(axis))] if max(axis) > 0.9999 else str(h["axis"])
        groups.setdefault((h["kind"] != "hole", h["d"], way), []).append(h["at"])
    for (boss, d, way), at in sorted(groups.items(), key=lambda g: (g[0][0], g[0][1], g[0][2])):
        shown = at[:4 if boss else 8]
        line = (f"[holes] {'boss' if boss else 'hole'} d{d}" + (f" x{len(at)}" if len(at) > 1 else "") + f" along {way} at "
                + ", ".join("(" + ", ".join(f"{v + 0:g}" for v in p) + ")" for p in shown) + (f" +{len(at) - len(shown)} more" if len(at) > len(shown) else ""))
        if line not in _holes_shown:
            _holes_shown.add(line)
            print(line)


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
    import shape_distance

    d = _memo("distance", _digest(*sorted([shape_key(a), shape_key(b)])), lambda: shape_distance.distance(a, b))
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


def _skin(sections, ts):
    """A solid through closed sections: sections[i] is the (n, 3) points of the section
    at ts[i], all starting at the same place and evenly spaced around their outline.

    Every section is a periodic cubic with the same parameters, so one set of knots
    serves them all, and an interpolating cubic along ts passes through each one.
    OpenCascade's loft does neither: it merges the knots of separately fitted sections
    (1555 x 76 control points for a rod that needs 67 x 74, which made every later
    boolean and distance slow), and it only approximates the sections, sometimes
    missing by most of a millimetre without saying so."""
    import numpy as np
    from build123d import Edge, Face, Shell, Solid, Wire
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.collections import Array1_double, Array1_int, Array2_gp_Pnt
    from OCP.Geom import Geom_BSplineSurface
    from OCP.gp import gp_Pnt
    from scipy.interpolate import make_interp_spline

    n = len(sections[0])
    around = [i / n for i in range(n + 1)]
    rows = []
    for pts in sections:
        edge = Edge.make_spline([tuple(p) for p in pts], periodic=True, parameters=around)
        curve = BRep_Tool.Curve_s(edge.wrapped, 0.0, 1.0)
        curve.SetNotPeriodic()
        curve.Segment(0.0, 1.0)  # drop the knots that run past the ends
        rows.append([(q.X(), q.Y(), q.Z()) for q in (curve.Pole(i) for i in range(1, curve.NbPoles() + 1))])
    along = make_interp_spline(np.asarray(ts, float), np.array(rows), k=3)

    def array(kind, values):
        out = kind(1, len(values))
        for i, v in enumerate(values, 1):
            out.SetValue(i, v)
        return out

    poles = Array2_gp_Pnt(1, along.c.shape[1], 1, along.c.shape[0])
    for v, row in enumerate(along.c, 1):
        for u, xyz in enumerate(row, 1):
            poles.SetValue(u, v, gp_Pnt(*map(float, xyz)))
    knots, mults = np.unique(along.t, return_counts=True)
    around_n = range(1, curve.NbKnots() + 1)
    surface = Geom_BSplineSurface(
        poles,
        array(Array1_double, [curve.Knot(i) for i in around_n]), array(Array1_double, [float(k) for k in knots]),
        array(Array1_int, [curve.Multiplicity(i) for i in around_n]), array(Array1_int, [int(m) for m in mults]),
        curve.Degree(), 3)
    side = Face(BRepBuilderAPI_MakeFace(surface, 1e-6).Face())
    ends = [e for e in side.edges() if e.is_closed]
    solid = Solid(Shell([side, *(Face(Wire([e])) for e in ends)]))
    if solid.volume < 0:
        solid = Solid(solid.wrapped.Reversed())
    return solid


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

    import numpy as np

    keys = sorted(((float(t), p) for t, p in profiles), key=lambda k: k[0])
    if len(keys) < 1:
        raise ValueError("sweep_morph: give at least one (t, profile)")
    rings = [(t, _ring(p, samples)) for t, p in keys]
    n = max(4, int(math.ceil(path.length / step)))
    fixed = {0.0, 1.0} | {t for t, _ in rings if 0 <= t <= 1}
    # A regular section right beside a key adds nothing, and fitting through both can ripple.
    ts = sorted(fixed | {i / n for i in range(1, n) if min(abs(i / n - t) for t in fixed) > 0.1 / n})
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
        o, x, y = (np.array(tuple(v)) for v in (o, x, y))
        sections.append(o + pts[:, :1] * x + pts[:, 1:] * y)
    if changing:
        bent = [t for t in changing if (path % max(0.0, t - 0.002) - path % min(1.0, t + 0.002)).length > 0.005]
        if bent:
            print(f"[sweep_morph] warning: section changes shape on a bend (t {min(bent):.2f}-{max(bent):.2f}); "
                  "move that key onto a straight run to avoid a dent")
    solid = _skin(sections, ts)
    if not solid.is_valid:
        print("[sweep_morph] warning: result is not a valid solid; lengthen the transition or raise step")
    return solid


def _seam_edges(a, b, u, tol=1e-3):
    """The edges of u = a + b whose midpoints lie on the surfaces of both a and b."""
    import shape_distance

    # Ask the quicker surface first: most edges are on only one of them.
    first, second = sorted((shape_distance.Surface(a, tol), shape_distance.Surface(b, tol)), key=lambda s: s.cost)
    out = []
    for e in u.edges():
        try:
            c = e.center()
            p = (c.X, c.Y, c.Z)
            if first.near(p) and second.near(p):
                out.append(e)
        except Exception:
            pass
    return out


def _measure(base):
    """What _sane compares a result against: base's solid count, bounding box,
    volume and faces (None when OCC cannot measure it). Measure once, check many
    attempts."""
    try:
        return len(base.solids()), base.bounding_box(), base.volume, set(base.faces())
    except Exception:
        return None


def _sane(res, base, measured=None):
    """A fillet result we trust: valid, same solid count, a small volume change and
    no growth outside the original bounds (OCC sometimes returns junk). measured is
    _measure(base), when the caller checks several results against one base."""
    try:
        ref = measured if measured is not None else _measure(base)
        if ref is None:
            return False
        solids, b, volume, faces = ref
        if res is None or not res.is_valid or len(res.solids()) != solids:
            return False
        # The volume first: it is quicker than the box and rules out most junk.
        if not abs(res.volume - volume) < 0.15 * volume:
            return False
        # A shape's box is the union of its faces' boxes, and the faces res shares
        # with base lie in base's box: only the faces the fillet made can grow it.
        new = [f for f in res.faces() if f not in faces]
        if len(res.edges()) != len({e for f in res.faces() for e in f.edges()}):
            new = [res]  # free edges outside the faces: box all of it
        return all(exact_box.inside(f.wrapped, (*b.min, *b.max), 0.01) for f in new)
    except Exception:
        return False


def _try_fillet(base, edges, radius, min_radius, measured=None):
    r = radius
    measured = measured if measured is not None else _measure(base)
    while r >= min_radius - 1e-9:
        try:
            res = base.fillet(r, edges)
            if _sane(res, base, measured):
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
    measured = _measure(u)
    res, r = _try_fillet(u, seams, radius, min_radius, measured)
    if res is not None:
        print(f"[blend] rounded all {len(seams)} joint edges, r={r:g}")
        return res.clean()
    # Greedy: keep each edge that still rounds together with those already kept.
    kept, best, best_r = [], None, None
    for e in sorted(seams, key=lambda e: -e.length)[:40]:
        res, r = _try_fillet(u, kept + [e], best_r or radius, min_radius, measured)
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


def _guarded(fn):
    """fn() in a forked child, so a crash inside OpenCascade (hard fillets can
    segfault it) fails only that attempt instead of the whole build. The result
    comes back pickled; a crash raises RuntimeError like any other failure."""
    if os.environ.get("PANDA_UNGUARDED") == "1" or not hasattr(os, "fork"):
        return fn()
    import pickle

    r, w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(r)
        try:
            data = pickle.dumps(("ok", fn()))
        except BaseException as exc:  # noqa: BLE001
            data = pickle.dumps(("err", f"{type(exc).__name__}: {exc}"))
        with os.fdopen(w, "wb") as f:
            f.write(data)
        os._exit(0)
    os.close(w)
    import select

    data, deadline = b"", time.time() + float(os.environ.get("PANDA_GUARD_SECONDS") or 120)
    with os.fdopen(r, "rb", buffering=0) as f:
        while True:
            ready, _, _ = select.select([f], [], [], max(0.0, deadline - time.time()))
            if not ready:  # hung: give up on this attempt
                os.kill(pid, 9)
                os.waitpid(pid, 0)
                raise RuntimeError("OpenCascade crashed (hung past the time limit)")
            chunk = f.read(1 << 20)
            if not chunk:
                break
            data += chunk
    _, status = os.waitpid(pid, 0)
    if not data:
        raise RuntimeError(f"OpenCascade crashed (wait status {status})")
    kind, value = pickle.loads(data)
    if kind == "err":
        raise RuntimeError(value)
    return value


def _round(shape, edges, size, minimum, what, op):
    shape = getattr(shape, "part", shape)
    picked = _edge_list(shape, edges)
    if not picked:
        warn(f"{what}: no edges selected, left as is")
        return shape
    minimum = size / 4 if minimum is None else minimum
    s = size
    crashed = 0
    measured = _measure(shape)
    while s >= minimum - 1e-9:
        try:
            res = _guarded(lambda: op(shape, s, picked))
            if _sane(res, shape, measured):
                if s < size - 1e-9:
                    warn(f"{what}: {size:g} mm did not fit, used {s:g} mm on {len(picked)} edge(s)")
                return res
        except Exception as exc:
            crashed += "crashed" in str(exc)
        s = round(s * 0.7, 3)
    # Edge by edge, keeping every edge that still rounds at the smallest size.
    kept, best = [], None
    for e in sorted(picked, key=lambda e: -e.length)[:60]:
        try:
            res = _guarded(lambda: op(shape, minimum, kept + [e]))
            if _sane(res, shape, measured):
                kept, best = kept + [e], res
        except Exception as exc:
            crashed += "crashed" in str(exc)
    if crashed:
        print(f"[{what}] OpenCascade crashed on {crashed} attempt(s); those were skipped")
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


from provenance import chain, edges_between, edges_of, faces_of, feature, sharp_edges, state, tag  # noqa: E402,F401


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


def joint(name, parent, child, kind="revolute", origin=(0, 0, 0), axis=(0, 0, 1), range=(0, 90), rest=0.0, label=None,
          follows=None, ratio=1.0):
    """Record how an exported part moves relative to another, so the viewer can
    move it and motion_check can sweep it. kind: "revolute" (range in degrees,
    about axis through origin) or "slider" (range in mm along axis). rest is the
    joint value the parts were exported at. Children of child move with it.
    follows="other_joint", ratio=r: this joint is driven by another (meshing gears:
    ratio = -teeth_driver / teeth_driven; rack and pinion: mm per degree); it moves
    when that one does and has no slider of its own."""
    if kind not in ("revolute", "slider"):
        raise ValueError('kind must be "revolute" or "slider"')
    lo, hi = float(range[0]), float(range[1])
    if not lo <= float(rest) <= hi:
        raise ValueError(f"joint {name}: rest {rest} is outside range {range}")
    if follows is not None and not any(j["name"] == follows for j in _assembly["joints"]):
        raise ValueError(f"joint {name}: follows {follows!r}, which is not a joint yet; declare the driving joint first")
    entry = {
        "name": str(name), "label": str(label or name), "parent": str(parent), "child": str(child), "kind": kind,
        "origin": [float(v) for v in origin], "axis": [float(v) for v in axis], "range": [lo, hi], "rest": float(rest),
        "follows": str(follows) if follows else None, "ratio": float(ratio),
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


def _driven(name, value):
    """Joint values when joint `name` is at value: it, and every joint that follows it."""
    values = {name: value}
    changed = True
    while changed:
        changed = False
        for j in _assembly["joints"]:
            if j.get("follows") in values and j["name"] not in values:
                lead = next(k for k in _assembly["joints"] if k["name"] == j["follows"])
                values[j["name"]] = j["rest"] + j.get("ratio", 1.0) * (values[lead["name"]] - lead["rest"])
                changed = True
    return values


def _pose(part, values):
    """An exported part moved by the joints above it (nearest first), at these joint values."""
    shape = _shapes[part]
    name, seen = part, set()
    while name not in seen:
        seen.add(name)
        j = next((j for j in _assembly["joints"] if j["child"] == name), None)
        if j is None:
            break
        if j["name"] in values:
            shape = _posed(shape, j, values[j["name"]])
        name = j["parent"]
    return shape


_MESHES = {}


def _manifold(shape):
    """A watertight mesh of a shape for fast motion checks (None when it is not one)."""
    import numpy as np

    key = shape_key(shape)
    if key not in _MESHES:
        try:
            import manifold3d

            verts, tris = shape.tessellate(0.05, 0.2)
            # OCC meshes face by face; weld the shared edges so the mesh is closed.
            tm = trimesh.Trimesh(np.array([(v.X, v.Y, v.Z) for v in verts]), np.array(tris), process=True)
            tm.merge_vertices(digits_vertex=4)
            mesh = manifold3d.Mesh(vert_properties=np.asarray(tm.vertices, dtype=np.float32), tri_verts=np.asarray(tm.faces, dtype=np.uint32))
            m = manifold3d.Manifold(mesh)
            _MESHES[key] = m if str(m.status()).replace(" ", "").lower().endswith("noerror") and not m.is_empty() else None
        except Exception:
            _MESHES[key] = None
    return _MESHES[key]


def _joint_matrix(j, value):
    import numpy as np

    delta = value - j["rest"]
    m = np.eye(4)
    axis = np.array(j["axis"], float)
    axis /= np.linalg.norm(axis)
    if j["kind"] == "slider":
        m[:3, 3] = axis * delta
        return m
    t = np.radians(delta)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    r = np.eye(3) + np.sin(t) * k + (1 - np.cos(t)) * k @ k
    o = np.array(j["origin"], float)
    m[:3, :3] = r
    m[:3, 3] = o - r @ o
    return m


def _pose_matrix(part, values):
    import numpy as np

    m, name, seen = np.eye(4), part, set()
    while name not in seen:
        seen.add(name)
        j = next((j for j in _assembly["joints"] if j["child"] == name), None)
        if j is None:
            break
        if j["name"] in values:
            m = _joint_matrix(j, values[j["name"]]) @ m
        name = j["parent"]
    return m


def motion_check(name, steps=12, ignore=(), tolerance=0.5, refine=3):
    """Sweep a joint through its range and report where moving parts overlap the
    rest of the assembly, or each other (overlap above tolerance mm3). Joints that
    follow it move too. It samples finely on meshes, looks again between samples
    wherever parts come within 0.3 mm, narrows each clash's ends, and records the
    closest approach. Returns {"clear": bool, "clashes": [{"from", "to", "part",
    "other", "worst_mm3"}], "min_gap": mm}, saves them for the viewer's slider, and
    prints a summary.
        r = motion_check("lid_hinge")
        requirement("Lid opens fully without hitting the base", r["clear"], "is", True)"""
    j = next((j for j in _assembly["joints"] if j["name"] == name), None)
    if j is None:
        raise ValueError(f"motion_check: no joint named {name}; call joint() first")
    driven = list(_driven(name, j["rest"]))
    moving = []
    for k in _assembly["joints"]:
        if k["name"] in driven:
            moving += [n for n in _moving(k["child"]) if n in _shapes and n not in moving]
    still = [n for n in _shapes if n not in moving and n not in ignore]
    if not moving:
        raise ValueError(f"motion_check: export {j['child']} before checking its motion")
    linked = lambda a, b: any({k["child"], k["parent"]} == {a, b} for k in _assembly["joints"])
    pairs = [(m, o) for m in moving for o in still] + [
        (a, b) for i, a in enumerate(moving) for b in moving[i + 1:] if not linked(a, b)]
    meshes = {n: _manifold(_shapes[n]) for n in moving + still}
    exact = any(meshes[n] is None for pair in pairs for n in pair)
    lo, hi = j["range"]
    probe = {}

    def at(v):
        """({pair: overlap mm3}, {pair: gap mm} for pairs that do not overlap) at joint value v."""
        v = round(v, 6)
        if v in probe:
            return probe[v]
        values = _driven(name, v)
        found, gaps = {}, {}
        if exact:
            # Not every part meshes cleanly: fall back to B-rep booleans (slower, no gaps).
            posed = {n: _pose(n, values) for n in moving}
            for a, b in pairs:
                sa, sb = posed.get(a, _shapes[a]), posed.get(b, _shapes[b])
                vol = _overlap(sa, sb)
                if vol is not None and vol > tolerance:
                    found[(a, b)] = vol
        else:
            placed = {n: meshes[n].transform(_pose_matrix(n, values)[:3, :]) if n in moving else meshes[n] for n in moving + still}
            for a, b in pairs:
                vol = (placed[a] ^ placed[b]).volume()
                if vol > tolerance:
                    found[(a, b)] = vol
                else:
                    gaps[(a, b)] = placed[a].min_gap(placed[b], 2.0)
        probe[v] = (found, gaps)
        return probe[v]

    # Pairs that touch where the parts were exported (a lid resting on its box,
    # knuckles around a pin) are in contact by design: closeness there is no news.
    resting = {p for p, g in at(j["rest"])[1].items() if g < 0.05} | set(at(j["rest"])[0])

    rest_gap = at(j["rest"])[1]

    def gap(v):
        return min((g for p, g in at(v)[1].items() if p not in resting), default=float("inf"))

    def closing(v):
        """The smallest gap that is tighter than at rest: parts coming together.
        A knuckle turning around its pin keeps its gap and is not news."""
        return min((g for p, g in at(v)[1].items() if p not in resting and g < rest_gap.get(p, float("inf")) - 0.05),
                   default=float("inf"))

    n = max(1, steps) * (1 if exact else 4)
    values = [lo + (hi - lo) * i / n for i in range(n + 1)]
    for v in values:
        at(v)

    def refine_between(a, b, depth):
        if depth <= 0:
            return
        mid = (a + b) / 2
        if len(probe) > 400:
            return
        if closing(mid) < 0.3 or set(at(mid)[0]) - resting:
            refine_between(a, mid, depth - 1)
            refine_between(mid, b, depth - 1)

    if not exact:
        for a, b in zip(values, values[1:]):
            if min(closing(a), closing(b)) < 0.3:
                refine_between(a, b, refine)
    for _ in range(4):
        known = sorted(probe)
        for a, b in zip(known, known[1:]):
            if set(at(a)[0]) != set(at(b)[0]) and b - a > (hi - lo) / 1000:
                at((a + b) / 2)
    known = sorted(probe)
    clashes = []
    for pair in {p for v in known for p in at(v)[0]}:
        run = None
        for v in known + [None]:
            vol = at(v)[0].get(pair) if v is not None else None
            if vol is not None:
                run = [v, v, vol] if run is None else [run[0], v, max(run[2], vol)]
            elif run is not None:
                clashes.append({"from": round(run[0], 3), "to": round(run[1], 3), "part": pair[0], "other": pair[1], "worst_mm3": round(run[2], 2)})
                run = None
    clashes.sort(key=lambda c: (c["from"], c["part"]))
    gaps = [(gap(v), v) for v in known if gap(v) != float("inf")]
    closest = min(gaps) if gaps else None
    j["clashes"] = clashes
    j["min_gap"] = None if closest is None or closest[0] >= 2.0 else {"mm": round(closest[0], 3), "at": round(closest[1], 3)}
    for k in _assembly["joints"]:
        if k.get("follows") and k["name"] in driven and k["name"] != name:
            k["clashes"] = []
    _save_assembly()
    unit = "deg" if j["kind"] == "revolute" else "mm"
    if not clashes:
        near = f", closest {closest[0]:.2f} mm at {closest[1]:g} {unit}" if j["min_gap"] else ""
        print(f"[motion] {name}: clear over {lo:g} to {hi:g} {unit} ({len(known)} positions{near})")
    for c in clashes:
        print(f"[motion] {name}: CLASH {c['part']} / {c['other']} from {c['from']:g} to {c['to']:g} {unit}, up to {c['worst_mm3']} mm3")
    return {"clear": not clashes, "clashes": clashes, "min_gap": j["min_gap"]["mm"] if j["min_gap"] else None}


def _hardware_dimensions(description):
    """Nominal dimensions for previews. Never use a screw length as a pitch."""
    import standards
    sizes = {}
    if re.search(r"bearing", description, re.I):
        for code in re.findall(r"\b(?:LM)?\d{3,5}(?:-?2RS|ZZ|RS|Z|UU)?\b", description, re.I):
            try:
                b = standards.bearing(code)
                return dict(bore=b.bore, diameter=b.od, width=b.width)
            except ValueError:
                continue
    thread = re.search(r"\bM(\d+(?:\.\d+)?)", description, re.I)
    if thread:
        try:
            t = standards.metric("M" + thread[1])
        except ValueError:
            return sizes
        sizes.update(thread=t.d, pitch=t.pitch)
        if re.search(r"washer", description, re.I) and t.washer:
            sizes.update(bore=t.washer["inner"], diameter=t.washer["outer"], width=t.washer["thickness"])
        elif re.search(r"\bnut", description, re.I) and t.nut:
            sizes.update(flats=t.nut["across_flats"], width=t.nut["height"])
        elif re.search(r"countersunk|10642", description, re.I) and t.countersink:
            sizes.update(head=round(t.countersink["d"] - 0.4, 3))
        elif re.search(r"socket|4762", description, re.I) and t.head:
            sizes.update(head=t.head["d"], height=t.head["height"], key=t.head["hex_key"])
    return sizes


def hardware(name, qty=1, spec=None, note=None, *, parts=(), points=(), dimensions=None, fit=None):
    """Declare hardware by catalog ID, e.g. hardware("screw.socket_head.M3x12", 4).
    For an uncatalogued part include all technical specifications in name/spec.
    parts lists exported names. points are mounting centres in assembled mm,
    relative to the first part's motion. dimensions overrides preview sizes in mm.
    For measured checks pass fit={"depth": mm} after exporting the mating part.
    Repeating a name and spec updates that line. Supply its total quantity once."""
    if int(qty) != qty or qty < 1:
        raise ValueError("hardware qty must be a positive integer")
    entry = {"qty": int(qty), "note": str(note)[:120] if note else None}
    if re.match(r"^[a-z_]+\.[a-z_]+\.", str(name)):
        import catalog
        entry.update(catalog.get(name))
        if spec:
            entry["spec"] += " · " + str(spec)[:100]
        if dimensions:
            raise ValueError("Use the catalog size fields for dimensions, or a custom hardware name")
    else:
        entry.update(name=str(name)[:80], spec=str(spec)[:160] if spec else None,
                     dimensions=_hardware_dimensions(f"{name} {spec or ''}"))
    entry["parts"] = [parts] if isinstance(parts, str) else list(parts)
    entry["points"] = [[float(v) for v in p] for p in points]
    if any(len(p) != 3 or not all(map(math.isfinite, p)) for p in entry["points"]):
        raise ValueError("hardware points must be finite XYZ triples")
    sizes = entry["dimensions"]
    for key, value in (dimensions or {}).items():
        if not math.isfinite(value) or value <= 0:
            raise ValueError("hardware dimensions must be positive mm")
        sizes[key] = float(value)

    def identity(h):
        return h.get("catalog_id", h["name"]), h["spec"]

    previous = next((h for h in _assembly["hardware"] if identity(h) == identity(entry)), None)
    if fit is not None and ("catalog_id" not in entry or not isinstance(fit, dict)):
        raise ValueError("fit requires a catalog ID and a dictionary of fit dimensions")
    if "catalog_id" in entry:
        import hardware_fit
        owner = entry["parts"][0] if entry["parts"] else None
        results = hardware_fit.checks(entry, _shapes.get(owner), _overlap, **(fit or {}))
        if entry["points"]:
            results["mount count"] = len(set(map(tuple, entry["points"]))) == len(entry["points"]) == entry["qty"]
        # A replacement must not leave obsolete checks in the requirements
        # report. Use an ordinal so parameter sweeps keep matching a changed ID.
        number = previous["line"] if previous else 1 + max((h.get("line",0) for h in _assembly["hardware"]), default=0)
        entry["line"] = number
        prefix = f"Hardware {number} · "
        if previous:
            _requirements[:] = [r for r in _requirements if not r["name"].startswith(prefix)]
            if not results:
                with open(os.path.join(OUT,"requirements.json"),"w") as f:
                    json.dump(_requirements,f,indent=1)
        lines = {label: _check(prefix + entry["name"] + " · " + label, passed, "is", True, source=entry["catalog_id"]) for label, passed in results.items()}
        fine = [label for label, (ok, _) in lines.items() if ok]
        if fine:
            print(f"[requirement] PASS {prefix}{entry['name']} · {', '.join(fine)}: True")
        for ok, line in lines.values():
            if not ok:
                print(line)
    _assembly["hardware"] = [h for h in _assembly["hardware"] if identity(h) != identity(entry)] + [entry]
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
