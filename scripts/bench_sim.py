"""Times saved simulation studies and shows where the time goes.

Usage: runtime/py/bin/python scripts/bench_sim.py <design dir> [--profile] [--runs N] [--only TYPE]

Copies the design to test-output/bench-sim (the original is never touched), then
re-solves each distinct study in its simulation/history.json with the cache off.
Prints wall time and peak memory per study; --profile adds the top functions.
"""

import argparse
import cProfile
import io
import json
import os
import pstats
import resource
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument("design")
ap.add_argument("--profile", action="store_true")
ap.add_argument("--runs", type=int, default=1)
ap.add_argument("--only")
ap.add_argument("--limit", type=int, default=99)
ap.add_argument("--json", help="write every study's metrics here")
args = ap.parse_args()

src = Path(args.design).expanduser().resolve()
work = ROOT / "test-output" / "bench-sim" / src.name
if work.exists():
    shutil.rmtree(work)
shutil.copytree(src, work, ignore=lambda d, names: [n for n in names if n in ("versions", "builds", "chats.db", "cache", "runs")])
os.chdir(work)
sys.path.insert(0, str(ROOT / "runtime" / "lib"))
sys.argv = ["simulation"]

t0 = time.perf_counter()
import simulation  # noqa: E402

print(f"import simulation: {time.perf_counter() - t0:.2f} s")

history = json.loads(Path("simulation/history.json").read_text())
seen, studies = set(), []
for entry in history:
    study = {k: v for k, v in entry["study"].items() if k not in ("title", "description")}
    key = json.dumps(study, sort_keys=True)
    if key in seen or (args.only and study.get("type") != args.only):
        continue
    seen.add(key)
    studies.append(study)

results = []
for study in studies[: args.limit]:
    study = dict(study, cache=False)
    label = f"{study.get('type')} {study.get('mesh')} order {study.get('order', '')} {study.get('part') or study.get('parts')}"
    times = []
    for _ in range(args.runs):
        prof = cProfile.Profile() if args.profile else None
        t = time.perf_counter()
        if prof:
            prof.enable()
        try:
            summary = simulation.run(study)
        except Exception as e:  # noqa: BLE001
            print(f"{label}: failed: {e}")
            break
        finally:
            if prof:
                prof.disable()
        times.append(time.perf_counter() - t)
    if not times:
        continue
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024
    metrics = summary.get("metrics", {})
    print(f"{label}: {min(times):.2f} s (runs {', '.join(f'{x:.2f}' for x in times)}), peak RSS {rss:.0f} MB, "
          f"stress {metrics.get('Peak stress MPa', float('nan')):.4f}, disp {metrics.get('Displacement mm', float('nan')):.5f}")
    results.append(dict(label=label, seconds=min(times), rss=rss, metrics=metrics))
    if prof:
        for sort in ("cumulative", "tottime"):
            s = io.StringIO()
            pstats.Stats(prof, stream=s).sort_stats(sort).print_stats(22)
            print("\n".join(line for line in s.getvalue().splitlines() if line.strip())[-2600:])

if args.json:
    Path(args.json).write_text(json.dumps(results, indent=1, default=float))
