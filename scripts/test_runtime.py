"""Run with runtime/py/bin/python scripts/test_runtime.py.

Builds small designs in a temporary project the way the sandbox runs model.py
(a fresh Python process per run) and checks the runtime's caching, part files,
robust details, assemblies and checks."""
from contextlib import chdir
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import textwrap
import unittest

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "runtime/lib"
sys.path.insert(0, str(LIB))


def run(cwd, source="model.py"):
    env = {**os.environ, "PYTHONPATH": str(LIB)}
    r = subprocess.run([sys.executable, source], cwd=cwd, env=env, capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise AssertionError(f"{source} failed:\n{r.stdout}\n{r.stderr}")
    return r.stdout


def write(root, files):
    for name, text in files.items():
        path = Path(root, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text).lstrip())


PROJECT = {
    "params.py": """
        # == Main ==
        PLATE_W = 60.0  # [mm] Plate width (40..120)
        PLATE_T = 5.0  # [mm] Plate thickness
        # == Boss ==
        BOSS_D = 12.0  # [mm] Boss diameter
        BOSS_H = 10.0  # [mm] Boss height
        """,
    "parts/plate.py": """
        from build123d import Box, Pos
        from params import *

        def build():
            return Pos(0, 0, PLATE_T / 2) * Box(PLATE_W, 40, PLATE_T)
        """,
    "parts/boss.py": """
        from build123d import Cylinder, Pos
        from params import *

        def build():
            return Pos(0, 0, BOSS_H / 2) * Cylinder(BOSS_D / 2, BOSS_H)
        """,
    "model.py": """
        from build123d import Pos
        import panda
        from params import *

        p = panda.parts("plate", "boss")
        panda.export(p["plate"], "plate")
        panda.export(Pos(0, 0, PLATE_T) * p["boss"], "boss")
        print("CLEARANCE", round(panda.clearance(p["plate"], Pos(0, 0, PLATE_T + 3) * p["boss"]), 3))
        """,
}


class PartCacheTests(unittest.TestCase):
    def test_only_changed_parts_rebuild(self):
        with TemporaryDirectory() as d:
            write(d, PROJECT)
            first = run(d)
            self.assertIn("[part] plate: built", first)
            self.assertIn("[part] boss: built", first)
            self.assertIn("CLEARANCE 3.0", first)
            second = run(d)
            self.assertIn("[part] plate: cached", second)
            self.assertIn("[part] boss: cached", second)
            # A boss parameter rebuilds the boss only.
            params = Path(d, "params.py")
            params.write_text(params.read_text().replace("BOSS_H = 10.0", "BOSS_H = 14.0"))
            third = run(d)
            self.assertIn("[part] plate: cached", third)
            self.assertIn("[part] boss: built", third)
            built = {b["name"]: b for b in json.loads(Path(d, "out/parts.json").read_text())}
            self.assertEqual(built["plate"]["params"], ["PLATE_T", "PLATE_W"])
            self.assertEqual(built["boss"]["params"], ["BOSS_D", "BOSS_H"])
            manifest = {m["name"]: m for m in json.loads(Path(d, "out/manifest.json").read_text())}
            self.assertEqual(manifest["boss"]["source"], "boss")
            self.assertEqual(manifest["plate"]["source"], "plate")
            self.assertAlmostEqual(manifest["boss"]["size"][2], 14.0, places=2)

    def test_cached_export_matches_fresh_export(self):
        with TemporaryDirectory() as d:
            write(d, PROJECT)
            run(d)
            fresh = Path(d, "out/boss.stl").read_bytes(), Path(d, "out/manifest.json").read_text()
            run(d)
            self.assertEqual(Path(d, "out/boss.stl").read_bytes(), fresh[0])
            self.assertEqual(Path(d, "out/manifest.json").read_text(), fresh[1])

    def test_helper_module_change_rebuilds_its_users(self):
        with TemporaryDirectory() as d:
            write(d, {**PROJECT, "shapes.py": "SCALE = 1.0\n", "parts/boss.py": """
                from build123d import Cylinder
                from params import *
                import shapes

                def build():
                    return Cylinder(BOSS_D / 2 * shapes.SCALE, BOSS_H)
                """})
            run(d)
            Path(d, "shapes.py").write_text("SCALE = 1.5\n")
            out = run(d)
            self.assertIn("[part] boss: built", out)
            self.assertIn("[part] plate: cached", out)


class DetailTests(unittest.TestCase):
    def test_fillet_falls_back_instead_of_failing(self):
        with TemporaryDirectory() as d:
            write(d, {"model.py": """
                from build123d import Box, Cylinder, Pos
                import panda

                plate = Box(40, 40, 4)
                boss = Pos(0, 0, 6) * Cylinder(5, 10)
                merged = plate + boss
                seam = panda.new_edges(merged, plate, boss)
                print("SEAM", len(seam), round(sum(e.length for e in seam), 2))
                rounded = panda.fillet(merged, seam, 8)
                print("GREW", rounded.volume > merged.volume)
                none = panda.fillet(merged, [], 1)
                print("SAME", none is merged)
                thin = panda.chamfer(Box(10, 10, 1), None, 3)
                print("VALID", thin.is_valid)
                print("UP", len(panda.faces_facing(merged, (0, 0, 1))))
                print("NEAR", len(panda.edges_near(merged, (0, 5, 11), 0.1)))
                big = panda.fillet(merged, seam, 50)
                print("SHARP", big is merged)
                """})
            out = run(d)
            self.assertIn("SEAM 1 31.42", out)
            self.assertIn("GREW True", out)
            self.assertIn("SAME True", out)
            self.assertIn("VALID True", out)
            self.assertIn("UP 2", out)
            self.assertIn("NEAR 1", out)
            self.assertIn("SHARP True", out)
            self.assertIn("[warning] fillet: could not apply 50 mm", out)
            self.assertIn("[warning] fillet: no edges selected", out)


class AssemblyTests(unittest.TestCase):
    def test_motion_check_finds_the_clash_range(self):
        with TemporaryDirectory() as d:
            write(d, {"model.py": """
                from build123d import Box, Pos
                import panda

                base = Pos(0, 0, -5) * Box(60, 20, 10)
                post = Pos(-45, 0, 10) * Box(4, 4, 20)
                lid = Pos(0, 0, 1) * Box(40, 20, 2)
                panda.export(base, "base")
                panda.export(post, "post")
                panda.export(lid, "lid")
                panda.joint("hinge", "base", "lid", "revolute", origin=(-20, 0, 0), axis=(0, -1, 0), range=(0, 180))
                r = panda.motion_check("hinge", steps=18, ignore=("base",))
                print("CLEAR", r["clear"])
                panda.hardware("Hinge pin 3 x 20", 1, "ISO 2338")
                print("WALL", round(panda.min_wall("lid", 1.5), 2))
                """})
            out = run(d)
            self.assertIn("CLEAR False", out)
            assembly = json.loads(Path(d, "out/assembly.json").read_text())
            clash = assembly["joints"][0]["clashes"]
            self.assertEqual({(c["part"], c["other"]) for c in clash}, {("lid", "post")})
            # The lid only reaches the post near the end of its swing.
            self.assertGreater(clash[0]["from"], 100)
            self.assertEqual(assembly["hardware"][0]["qty"], 1)
            self.assertIn("WALL 2.0", out)
            reqs = json.loads(Path(d, "out/requirements.json").read_text())
            self.assertTrue(reqs[0]["passed"])


if __name__ == "__main__":
    unittest.main()
