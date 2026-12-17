"""Check that a design still builds, and still passes its checks, across the
ranges its parameters claim.

    python -m sweep [--budget 300] [--names A,B]

For each editable parameter with a (min..max) range it builds the model at both
ends into scratch folders (no meshes written; parts and checks come from the
design's cache where they can), then narrows any end that fails to the furthest
value that works. Writes .cache/sweep.json and prints "[sweep] done/total".
"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time

CACHE = os.path.abspath(".cache")
RESULT = os.path.join(CACHE, "sweep.json")


def basis():
    """What the result was computed from: every Python file of the design."""
    h = hashlib.sha1()
    files = [f for f in os.listdir(".") if f.endswith(".py")]
    for root in ("parts",):
        if os.path.isdir(root):
            for dirpath, dirnames, names in os.walk(root):
                dirnames[:] = [d for d in dirnames if not d.startswith((".", "__"))]
                files += [os.path.join(dirpath, n) for n in names if n.endswith(".py")]
    for f in sorted(files):
        with open(f, "rb") as fh:
            h.update(f.replace(os.sep, "/").encode() + b"\0" + fh.read() + b"\0")
    return h.hexdigest()


def _read(path, fallback):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return fallback


def _child(overrides, out, result_file):
    """Runs in a forked process: build the model with these values into out/."""
    import io
    import runpy
    import traceback

    os.environ.update({"PANDA_OUT": out, "PANDA_SWEEP": "1", "PANDA_CACHE": CACHE, "PANDA_PARAMS": json.dumps(overrides)})
    sys.stdout = sys.stderr = io.StringIO()
    error = None
    try:
        if os.path.exists("params.py"):
            import panda

            panda.patched_params(overrides)
            runpy.run_path("model.py", run_name="__main__")
        else:
            from params_info import patch_source

            with open("model.py", encoding="utf-8") as f:
                source = patch_source(f.read(), overrides)
            path = os.path.abspath("model.py")
            exec(compile(source, path, "exec"), {"__name__": "__main__", "__file__": path})
    except BaseException as exc:  # noqa: BLE001 - any failure is the answer
        tb = traceback.extract_tb(exc.__traceback__)
        where = next((f for f in reversed(tb) if f.filename.startswith(os.getcwd()) or f.filename.startswith("/work")), None)
        error = f"{type(exc).__name__}: {str(exc).splitlines()[0][:160] if str(exc) else ''}".strip()
        if where:
            error += f" ({os.path.relpath(where.filename)}, line {where.lineno})"
    result = {
        "error": error,
        "requirements": _read(os.path.join(out, "requirements.json"), []),
        "manifest": _read(os.path.join(out, "manifest.json"), []),
    }
    with open(result_file, "w") as f:
        json.dump(result, f)
    os._exit(0)


def judge(result, baseline):
    """(ok, reason) for one build against how the design does now."""
    if result is None:
        return None, "did not finish in time"
    if result["error"]:
        return False, result["error"]
    for p in result["manifest"]:
        if not p.get("valid", True):
            return False, f"{p.get('label') or p['name']} is not a valid solid"
        if p.get("solids", 1) != 1 and baseline["solids"].get(p["name"], 1) == 1:
            return False, f"{p.get('label') or p['name']} splits into {p['solids']} pieces"
    missing = set(baseline["solids"]) - {p["name"] for p in result["manifest"]}
    if missing:
        return False, f"{', '.join(sorted(missing))} is no longer exported"
    for r in result["requirements"]:
        if r["name"] in baseline["passing"] and not r.get("passed", True):
            target = r["target"] if not isinstance(r["target"], list) else " to ".join(map(str, r["target"]))
            unit = f" {r['unit']}" if r.get("unit") and r.get("op") != "is" else ""
            return False, f"{r['name']}: {r['value']}{unit} (needs {r['op']} {target}{unit})"
    return True, None


def run(tasks, workers, deadline, progress, target=None):
    """tasks: [(key, overrides)] -> {key: result or None}, a few forked builds at a time.
    target(overrides, out, result_file) runs in each fork (default: a full build)."""
    import multiprocessing as mp
    import multiprocessing.connection

    ctx = mp.get_context("fork")
    os.makedirs(os.path.join(CACHE, "sweep"), exist_ok=True)
    pending, active, results = list(tasks), [], {}
    while pending or active:
        while pending and len(active) < workers and time.time() < deadline:
            key, overrides = pending.pop(0)
            out = tempfile.mkdtemp(dir=os.path.join(CACHE, "sweep"))
            proc = ctx.Process(target=target or _child, args=(overrides, out, os.path.join(out, "result.json")))
            proc.start()
            active.append((key, proc, out, time.time()))
        if not active:
            break
        # Wake when a build exits (or to check the time limits).
        mp.connection.wait([proc.sentinel for _key, proc, _out, _started in active], timeout=0.5)
        for item in list(active):
            key, proc, out, started = item
            too_long = time.time() - started > 120 or time.time() > deadline
            if proc.is_alive() and not too_long:
                continue
            if proc.is_alive():
                proc.kill()
            proc.join()
            results[key] = _read(os.path.join(out, "result.json"), None)
            shutil.rmtree(out, ignore_errors=True)
            active.remove(item)
            progress()
        if time.time() > deadline:
            pending.clear()
    return results


def face_links(params, results, state):
    """Reuse successful range builds. The viewer checks the predicted planes
    against the actual STL before offering an inferred dimension."""
    links = {}
    for p in params:
        name = p["name"]
        ends = [state[name][side] for side in ("min", "max")]
        if p["unit"] != "mm" or not all(e["ok"] for e in ends):
            continue
        lo, hi = (e["value"] for e in ends)
        if not lo < p["value"] < hi:
            continue
        by_end = []
        for side, v in (("min", lo), ("max", hi)):
            build = results.get((name, side, v)) or {}
            by_end.append({part["name"]: part["bounds"] for part in build.get("manifest", [])
                           if not part.get("reference") and "bounds" in part})
        for part, a in by_end[0].items():
            b = by_end[1].get(part)
            if not b:
                continue
            for axis, letter in enumerate("xyz"):
                # Ignore a translation of the entire part and changes to unrelated axes.
                low = (b[axis] - a[axis]) / (hi - lo)
                high = (b[axis + 3] - a[axis + 3]) / (hi - lo)
                if abs(high - low) < 0.02:
                    continue
                for sign, rate in (("-", -low), ("+", high)):
                    if abs(rate) < 0.02:
                        continue
                    expected = [round(a[i] + (b[i] - a[i]) * (p["value"] - lo) / (hi - lo), 5)
                                for i in (axis, axis + 3)]
                    links.setdefault(part, {}).setdefault(sign + letter, []).append(
                        {"name": name, "rate": round(rate, 6), "expected": expected})
    return links


def main(argv):
    import params_info

    budget, names = 300.0, None
    # The app reads "[sweep] done/total" lines for its progress bar; in a terminal they are noise.
    quiet = "--progress" not in argv
    if "--budget" in argv:
        budget = float(argv[argv.index("--budget") + 1])
    if "--names" in argv:
        names = set(argv[argv.index("--names") + 1].split(","))
    path = "params.py" if os.path.isfile("params.py") else "model.py"
    params = [p for p in params_info.read(path) if p["editable"] and p["min"] is not None and p["max"] is not None
              and (names is None or p["name"] in names)]
    # The first section is what users change most: check it first.
    params = params[:40]
    start = time.time()
    deadline = start + budget
    stamp = basis()
    manifest = _read("out/manifest.json", [])
    baseline = {
        "passing": {r["name"] for r in _read("out/requirements.json", []) if r.get("passed")},
        "solids": {p["name"]: p.get("solids", 1) for p in manifest},
    }
    import build123d  # noqa: F401 - imported once here, shared by every forked build

    workers = max(1, min(4, (os.cpu_count() or 2) // 2))
    state = {p["name"]: {"value": p["value"], "integer": p["integer"], "min": None, "max": None, "lo": p["value"], "hi": p["value"],
                         "lo_fail": None, "hi_fail": None} for p in params}
    by_name = {p["name"]: p for p in params}
    done = [0]
    total = [0]

    def progress():
        done[0] += 1
        if quiet:
            return
        print(f"[sweep] {done[0]}/{total[0]}", flush=True)

    def nice(p, v):
        return int(round(v)) if p["integer"] else round(v, 3)

    tasks = []
    for p in params:
        for end in ("min", "max"):
            v = nice(p, p[end])
            if v != p["value"]:
                tasks.append(((p["name"], end, v), {p["name"]: v}))
            else:
                state[p["name"]][end] = {"value": v, "ok": True, "reason": None}
    total[0] = len(tasks)
    if not quiet:
        print(f"[sweep] 0/{total[0]}", flush=True)
    results = run(tasks, workers, deadline, progress)
    for (name, end, v), result in results.items():
        ok, reason = judge(result, baseline)
        state[name][end] = {"value": v, "ok": ok, "reason": reason}
        s = state[name]
        if ok:
            s["lo" if end == "min" else "hi"] = v
        elif ok is False:
            s["lo_fail" if end == "min" else "hi_fail"] = v
    for name in state:
        for end in ("min", "max"):
            if state[name][end] is None:
                state[name][end] = {"value": nice(by_name[name], by_name[name][end]), "ok": None, "reason": "not checked in time"}
    # Narrow each failing end to the furthest value that still works.
    for _ in range(3):
        tasks = []
        for name, s in state.items():
            p = by_name[name]
            for side, fail_key, ok_key in (("lo", "lo_fail", "lo"), ("hi", "hi_fail", "hi")):
                if s[fail_key] is None:
                    continue
                mid = nice(p, (s[fail_key] + s[ok_key]) / 2)
                if mid in (s[fail_key], s[ok_key]):
                    continue
                tasks.append(((name, side, mid), {name: mid}))
        if not tasks or time.time() > deadline:
            break
        total[0] += len(tasks)
        for (name, side, v), result in run(tasks, workers, deadline, progress).items():
            ok, _ = judge(result, baseline)
            s = state[name]
            if ok:
                s[side] = v
            elif ok is False:
                s[side + "_fail"] = v
    out = {}
    for name, s in state.items():
        out[name] = {
            "min": s["min"], "max": s["max"],
            # The range that is known to work, when an end fails.
            "safe": [s["lo"], s["hi"]] if (s["min"]["ok"] is False or s["max"]["ok"] is False) else None,
        }
    report = {"basis": stamp, "at": time.time(), "seconds": round(time.time() - start, 1), "complete": time.time() <= deadline,
              "params": out, "face_links": face_links(params, results, state)}
    tmp = RESULT + ".tmp"
    with open(tmp, "w") as f:
        json.dump(report, f, indent=1)
    os.replace(tmp, RESULT)
    failing = [n for n, r in out.items() if r["safe"]]
    print(f"[sweep] checked {len(out)} ranges in {report['seconds']} s" + (f"; fails: {', '.join(failing)}" if failing else "; all hold"), flush=True)
    for n in failing:
        ends = "; ".join(f"at {e['value']}: {e['reason']}" for e in (out[n]["min"], out[n]["max"]) if e["ok"] is False)
        print(f"[sweep] {n} = {by_name[n]['value']} works from {out[n]['safe'][0]} to {out[n]['safe'][1]}; {ends}", flush=True)


if __name__ == "__main__":
    sys.path.insert(0, os.getcwd())
    main(sys.argv[1:])
