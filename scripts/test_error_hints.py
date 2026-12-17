"""Errors the agent has run into get a line with the fix under the traceback.
Run: runtime/py/bin/python scripts/test_error_hints.py"""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIB = os.path.join(ROOT, "runtime", "lib")

CASES = [
    ("import panda\npanda.requirement('Length', 140, target=140, tol=0.05)", "requirement(name, value, op, target"),
    ("from panda import min_wall\nmin_wall(1)", "min_wall("),
    ("from build123d import *\nfrom panda import fillet\nb = Box(9, 9, 9)\nfillet(b, b.edges(), 2, radius=1)", "fillet(shape, edges, radius"),
    ("from build123d import *\nb = Box(9, 9, 9)\nfillet(b.edges(), radius=6)", "panda.fillet(part, edges, size)"),
    ("from build123d import *\nb = Box(9, 9, 9)\nchamfer(b.edges(), length=12)", "panda.chamfer(part, edges, size)"),
    ("from build123d import *\nb = Box(9, 9, 9)\nfillet(b.edges().filter_by(GeomType.CIRCLE), radius=1)", "selection is empty"),
    ("from panda import export, printing", "import printing."),
    ("import panda\npanda.countersunk_hole", None),
    ("from panda import snap_hook", "snap_hook is in features."),
    ("from build123d import Box\nBox(1, 2, 3, 4, 5, 6, 7, 8)", "Box(length: float, width: float"),
    ("class A:\n    def f(self, x): pass\ndef go():\n    a = A()\n    a.f()\ngo()", "A.f(x)"),
    ("raise ValueError('something else')", None),
    ("{}['x']", None),
    ("raise TypeError('odd() takes')", None),
]

failed = 0
for code, want in CASES:
    with tempfile.TemporaryDirectory() as d:
        r = subprocess.run([sys.executable, "-W", "ignore", "-c", code], cwd=d, capture_output=True, text=True, env={**os.environ, "PYTHONPATH": LIB})
    hints = [line for line in r.stderr.splitlines() if line.startswith("[hint] ")]
    ok = r.returncode == 1 and "Traceback" in r.stderr and (len(hints) == 1 and want in hints[0] and r.stderr.rstrip().endswith(hints[0]) if want else not hints)
    failed += not ok
    print("ok  " if ok else "FAIL", code.splitlines()[-1][:60], "->", (hints or ["no hint"])[0][:230])
    if not ok:
        print(r.stderr[-600:])
sys.exit(f"{failed} failed" if failed else 0)
