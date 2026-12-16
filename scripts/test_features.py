"""Run with runtime/py/bin/python scripts/test_features.py.

Each feature must build a valid single solid with the expected size, and the
mating pairs must actually fit (a rod inside its cutter, meshing gears)."""
import math
import os
import tempfile
from pathlib import Path
import sys
import time
import unittest

from build123d import Box, Pos, Rot

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/lib"))
# panda caches checks under ./.cache; keep them out of the repository.
_cache = tempfile.TemporaryDirectory()
os.environ["PANDA_CACHE"] = _cache.name
import features as f  # noqa: E402
import panda  # noqa: E402


def size(shape):
    s = shape.bounding_box().size
    return round(s.X, 2), round(s.Y, 2), round(s.Z, 2)


class FeatureTests(unittest.TestCase):
    def solid(self, shape, n=1):
        self.assertTrue(shape.is_valid, "invalid B-rep")
        self.assertEqual(len(shape.solids()), n)
        self.assertGreater(shape.volume, 0)

    def test_threaded_rod(self):
        start = time.time()
        rod = f.threaded_rod("M8", 20)
        self.solid(rod)
        x, y, z = size(rod)
        self.assertAlmostEqual(z, 20, places=1)
        self.assertTrue(7.7 <= x <= 7.95, x)  # major diameter less the printing clearance
        # More material than the minor-diameter core, less than the full cylinder.
        core = math.pi * (8 / 2 - 5 * 0.866 * 1.25 / 8) ** 2 * 20
        self.assertGreater(rod.volume, core * 1.05)
        self.assertLess(rod.volume, math.pi * 4 ** 2 * 20)
        self.assertLess(time.time() - start, 30)

    def test_rod_turns_freely_in_its_cutter(self):
        rod = f.threaded_rod("M8", 12)
        nut_body = Pos(0, 0, -6) * Box(16, 16, 12) - f.thread_cutter("M8", 12)
        self.solid(nut_body)
        engaged = Pos(0, 0, -12) * rod
        self.assertLess(panda._overlap(nut_body, engaged), 0.01)
        # The threads interlock: a plain 8 mm cylinder would not fit.
        from build123d import Cylinder
        self.assertGreater(panda._overlap(nut_body, Pos(0, 0, -6) * Cylinder(4, 12)), 10)

    def test_screw_hole_heads(self):
        plate = Pos(0, 0, -5) * Box(20, 20, 10)
        for head in ("socket", "countersunk", None):
            cut = plate - f.screw_hole("M4", 10, head=head)
            self.solid(cut)
            self.assertLess(cut.volume, plate.volume)
        socket = f.screw_hole("M4", 10, head="socket")
        self.assertAlmostEqual(size(socket)[0], 8.2, places=1)
        # A real M4 socket screw fits in the hole with its head below the surface.
        self.assertLess(panda._overlap(plate - socket, Pos(0, 0, -4.4) * f.screw("M4", 5.6)), 0.01)

    def test_nut_trap_holds_a_nut(self):
        block = Pos(0, 0, -5) * Box(14, 14, 10)
        trapped = block - f.nut_trap("M3", 3, slot=8)
        self.solid(trapped)
        self.assertLess(panda._overlap(trapped, Pos(0, 0, -2.6) * f.nut("M3")), 0.01)

    def test_insert_boss(self):
        boss, hole = f.insert_boss("M3", 8)
        part = boss - hole
        self.solid(part)
        self.assertAlmostEqual(size(part)[2], 8, places=2)
        self.assertAlmostEqual(size(hole)[0], 4.0, places=2)

    def test_snap_hook(self):
        hook = f.snap_hook(length=14, thickness=1.6, width=8, undercut=1.0)
        self.solid(hook)
        self.assertEqual(size(hook), (8.0, 14.0, 2.6))

    def test_knurl(self):
        k = f.knurl(30, 12)
        self.solid(k)
        self.assertAlmostEqual(size(k)[0], 30, delta=0.1)
        self.assertGreater(len(k.faces()), 100)

    def test_emboss_and_deboss_text(self):
        plate = Pos(0, 0, 1.5) * Box(40, 20, 3)
        raised = f.emboss_text(plate, "OPEN", at=(0, 0, 3), size=6, depth=0.6)
        self.assertTrue(raised.is_valid)
        self.assertGreater(raised.volume, plate.volume)
        self.assertAlmostEqual(size(raised)[2], 3.6, places=2)
        cut = f.emboss_text(plate, "OPEN", at=(0, 10, 1.5), normal=(0, 1, 0), size=2, depth=0.4, cut=True)
        self.assertTrue(cut.is_valid)
        self.assertLess(cut.volume, plate.volume)

    def test_gears_mesh(self):
        a = f.spur_gear(1.5, 20, 6, bore=5)
        b = f.spur_gear(1.5, 12, 6, bore=4)
        self.solid(a)
        self.solid(b)
        self.assertAlmostEqual(size(a)[0], 1.5 * 22, delta=0.2)  # tip diameter m(z+2)
        centre = 1.5 * (20 + 12) / 2
        # Turned half a tooth, b's teeth sit in a's gaps without touching.
        mate = Pos(centre, 0, 0) * Rot(0, 0, 180 / 12) * b
        self.assertLess(panda._overlap(a, mate), 0.01)
        self.assertLess(a.distance_to(mate), 0.4)

    def test_reference_hardware(self):
        for shape in (f.screw("M4", 16), f.screw("M4", 16, head="countersunk"), f.nut("M4"), f.washer("M4"), f.bearing_body("608")):
            self.solid(shape)
        self.assertEqual(size(f.bearing_body("608")), (22.0, 22.0, 7.0))


if __name__ == "__main__":
    unittest.main()
