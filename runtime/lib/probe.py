"""Which parameters move a face, and how fast: the app's drag-a-face editing.

    python -m probe '{"part": "box", "point": [x, y, z], "normal": [nx, ny, nz]}'

For each editable parameter that shapes the part, it rebuilds the model with
that value nudged (stopping as soon as the part is exported) and measures how far
the surface under the point moved along its normal. Prints one JSON line:
{"candidates": [{"name", "rate"}]}: rate is mm of face movement per unit of the
parameter, strongest first.
"""
import json
import os
import sys
import time


def _surface_offset(shape, point, normal, reach):
    """Signed distance along normal from point to the nearest surface of shape that
    faces the same way (None when the line misses it)."""
    from build123d import Axis, Vector

    p, n = Vector(*point), Vector(*normal).normalized()
    try:
        hits = shape.find_intersection_points(Axis(p - n * reach, n))
    except Exception:
        return None
    best = None
    for item in hits:
        q, qn = (item if isinstance(item, tuple) else (item, None))
        t = (q - p).dot(n)
        if abs(t) > reach:
            continue
        if qn is not None and Vector(qn).normalized().dot(n) < 0.8:
            continue
        if best is None or abs(t) < abs(best):
            best = t
    return best


def _child(spec):
    def run(overrides, out, result_file):
        import io

        os.environ.update({"PANDA_OUT": out, "PANDA_SWEEP": "1", "PANDA_CACHE": os.path.abspath(".cache"),
                           "PANDA_PARAMS": json.dumps(overrides), "PANDA_STOP_AFTER": spec["part"]})
        sys.stdout = sys.stderr = io.StringIO()
        offset, error = None, None
        try:
            import panda

            shape = None
            try:
                if os.path.exists("params.py"):
                    import runpy

                    panda.patched_params(overrides)
                    runpy.run_path("model.py", run_name="__main__")
                else:
                    from params_info import patch_source

                    with open("model.py", encoding="utf-8") as f:
                        source = patch_source(f.read(), overrides)
                    path = os.path.abspath("model.py")
                    exec(compile(source, path, "exec"), {"__name__": "__main__", "__file__": path})
                shape = panda._shapes.get(spec["part"])
            except panda.StopBuild as stop:
                shape = stop.shape
            if shape is None:
                error = "part not exported"
            else:
                offset = _surface_offset(shape, spec["point"], spec["normal"], spec.get("reach", 25.0))
        except BaseException as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {exc}"[:200]
        with open(result_file, "w") as f:
            json.dump({"offset": offset, "error": error}, f)
        os._exit(0)

    return run


def main(arg):
    import params_info
    import sweep

    spec = json.loads(arg)
    path = "params.py" if os.path.isfile("params.py") else "model.py"
    params = params_info.read(path)
    editable = {p["name"]: p for p in params if p["editable"]}
    names = list(editable)
    if path == "params.py":
        usage = params_info.usage(params)
        source = spec.get("source")
        if source and source in usage:
            names = [n for n in usage[source] if n in editable]
    # This is an explicit fallback for an unlinked face. Keep the search serial
    # and bounded, including models that use panda.parts() internally.
    names = [n for n in names if editable[n]["unit"] == "mm"]
    limited = len(names) > 30
    names = names[:30]
    if not names:
        print(json.dumps({"candidates": [], "error": "This part has no editable lengths."}))
        return
    import build123d  # noqa: F401 - shared by the forks

    tasks = [(("base", None), {})]
    for n in names:
        p = editable[n]
        v = p["value"]
        step = 1 if p["integer"] else max(abs(v) * 0.04, 0.2)
        if p["max"] is not None and v + step > p["max"]:
            step = -step
            if p["min"] is not None and v + step < p["min"]:
                step = max((p["min"] - v, p["max"] - v), key=abs)
        if p["integer"]:
            step = int(step)
        if abs(step) < 1e-6:
            continue
        tasks.append(((n, step), {n: (v + step) if not p["integer"] else int(v + step)}))
    started = time.time()
    results = sweep.run(tasks, 1, started + 15, lambda: None, target=_child(spec))
    base = (results.get(("base", None)) or {}).get("offset")
    if base is None:
        print(json.dumps({"error": "Could not match that face in the current model."}))
        return
    out = []
    for (n, step), r in results.items():
        if n == "base" or not r or r.get("offset") is None:
            continue
        rate = (r["offset"] - base) / step
        if abs(rate) > 0.02:
            out.append({"name": n, "rate": round(rate, 4)})
    out.sort(key=lambda c: -abs(c["rate"]))
    report = {"candidates": out, "seconds": round(time.time() - started, 1)}
    if not out:
        if limited or len(results) < len(tasks) or not all(results.values()):
            report["error"] = "Search limit reached. Try editing the dimension in Parameters."
        elif any(r.get("error") for r in results.values()):
            report["error"] = "Some test builds failed. Try Parameters instead."
    print(json.dumps(report))


if __name__ == "__main__":
    sys.path.insert(0, os.getcwd())
    main(sys.argv[1])
