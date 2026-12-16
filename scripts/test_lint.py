"""Run with runtime/py/bin/python scripts/test_lint.py."""
from contextlib import chdir
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime/lib"))

import lint  # noqa: E402

BAD = """
from build123d import *
import params
from params import BOX_W, BOX_D, WALL, LID_T


def build():
    # Protrusion = 2.0 mm behind the wall
    barrel_len = BOX_W * 0.72
    lid = Box(BOX_W, BOX_D, LID_T)
    inner_w = BOX_W - 2 * WALL - 1
    top = lid.edges().filter_by_position(Axis.Z, LID_T - 0.1, LID_T + 0.1)
    rim = [e for e in lid.edges() if abs(e.bounding_box().center().X) < BOX_W / 2 - 0.5]
    last = lid.edges().sort_by(Axis.Z)[-1]
    return lid
"""

CLEAN = """
from build123d import *
from params import BOX_W, BOX_D, WALL, LID_T, INNER_W, FILLET_R
import panda


@panda.feature
def cap():
    \"\"\"Lid cap.\"\"\"
    return Box(BOX_W, BOX_D, LID_T, align=(Align.CENTER, Align.CENTER, Align.MIN))


@panda.feature
def pocket(shape):
    # Leave the rim the same thickness as the walls.
    return shape - Pos(0, 0, WALL) * Box(INNER_W, BOX_D - 2 * WALL, LID_T)


@panda.feature
def round_rim(shape):
    return panda.fillet(shape, panda.edges_between(shape, "pocket", "cap"), FILLET_R)


def build():
    for i in range(3):
        pass
    return panda.chain(cap, pocket, round_rim)
"""

MODEL = """
import panda
from params import BOX_W, WALL
inner = BOX_W - 2 * WALL - 1
"""


class Lint(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        (self.dir / "parts").mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def lint(self, files, paths, others=()):
        for name, text in files.items():
            (self.dir / name).write_text(textwrap.dedent(text).lstrip())
        with chdir(self.dir):
            return lint.lint_files(paths, others)

    def rules(self, findings):
        return sorted({f["rule"] for f in findings})

    def test_bad_part(self):
        found = self.lint({"parts/lid.py": BAD, "model.py": MODEL}, ["parts/lid.py"], ["model.py"])
        self.assertEqual(self.rules(found), ["fragile-selection", "import-style", "magic-number", "repeated-expression", "stale-comment"])
        fragile = sorted(f["detail"] for f in found if f["rule"] == "fragile-selection")
        self.assertEqual(fragile, ["coordinate filter", "filter_by_position", "sort_by()[i]"])
        magic = [f["detail"] for f in found if f["rule"] == "magic-number"]
        self.assertIn("0.72", magic)
        self.assertNotIn("0.1", magic)  # tolerances inside a flagged selection
        lines = lint.format_lines(found)
        self.assertEqual(len(lines), 5)
        self.assertTrue(all(line.startswith("[lint] ") for line in lines))

    def test_clean_part(self):
        found = self.lint({"parts/lid.py": CLEAN}, ["parts/lid.py"])
        self.assertEqual(found, [])

    def test_long_file_without_features(self):
        body = "\n".join(f"    x{i} = BOX_W" for i in range(90))
        found = self.lint({"parts/big.py": f"from params import BOX_W\n\ndef build():\n{body}\n    return x0\n"}, ["parts/big.py"])
        long = [f for f in found if f["rule"] == "long-function"]
        self.assertEqual(len(long), 1)
        self.assertIn("no features", long[0]["detail"])

    def test_repeated_only_reported_for_files_linted(self):
        found = self.lint({"parts/a.py": MODEL, "parts/b.py": MODEL, "parts/c.py": "x = 1\n"}, ["parts/c.py"], ["parts/a.py", "parts/b.py"])
        self.assertEqual(found, [])

    def test_syntax_error_is_quiet(self):
        self.assertEqual(self.lint({"parts/x.py": "def (:\n"}, ["parts/x.py"]), [])


if __name__ == "__main__":
    unittest.main()
