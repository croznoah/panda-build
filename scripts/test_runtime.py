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


def run(cwd, source="model.py", **extra):
    env = {**os.environ, "PYTHONPATH": str(LIB), **extra}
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
    def test_helper_in_the_parts_folder_rebuilds_its_users(self):
        """Also when only the helper changed, or a parameter only the helper reads."""
        for line, call in (("from parts._common import thick", "thick()"), ("from parts import _common", "_common.thick()"), ("import parts._common as c", "c.thick()")):
            with self.subTest(line), TemporaryDirectory() as root:
                write(root, {
                    "params.py": "T = 3.0  # [mm] Thickness\n",
                    "parts/_common.py": "from params import T\ndef thick():\n    return T + 1\n",
                    "parts/plate.py": f"from build123d import Box\nimport panda\n{line}\n@panda.feature\ndef body():\n    return Box(20, 20, {call})\ndef build():\n    return panda.chain(body)\n",
                    "model.py": "import panda\npanda.export(panda.part('plate'), 'plate')\n",
                })
                self.assertIn("20.0 x 20.0 x 4.0 mm", run(root))
                self.assertIn("[part] plate: cached", run(root))
                Path(root, "params.py").write_text("T = 5.0  # [mm] Thickness\n")
                self.assertIn("20.0 x 20.0 x 6.0 mm", run(root))
                Path(root, "parts/_common.py").write_text("from params import T\ndef thick():\n    return T + 4\n")
                self.assertIn("20.0 x 20.0 x 9.0 mm", run(root))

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


class CatalogTests(unittest.TestCase):
    def test_standard_tables_and_named_mounts(self):
        import catalog
        for family, (_, fields, _, _) in catalog.FAMILIES.items():
            for size in catalog.sizes(family):
                with self.subTest(family=family,size=size):
                    code = family + "." + size + ("x20" if fields == "thread length" else "")
                    row = catalog.get(code)
                    self.assertTrue(all(v>0 for v in row["dimensions"].values()))
        self.assertEqual(catalog.get("nut.nyloc.M4")["dimensions"]["width"], 5)
        self.assertEqual(catalog.get("washer.large.M5")["dimensions"]["diameter"],15)
        self.assertEqual(catalog.get("bolt.hex.M6x30")["dimensions"]["flats"],10)
        self.assertAlmostEqual(catalog.get("screw.socket_head.#6-32x1/2in")["dimensions"]["head"],0.226*25.4)
        self.assertEqual(catalog.mounting_points("electric.stepper.SY42STH47-1206A")[0], (-15.5,-15.5))
        self.assertEqual(catalog.mounting_points("electric.servo.HD-1900A"),[(-14,0),(14,0)])
        self.assertEqual(len(catalog.cutter("frame.hinge.GN136-ST-40-40-B",3).solids()),4)
        self.assertEqual(len(catalog.cutter("electric.stepper.SY42STH47-1206A",3).solids()),5)
        self.assertEqual(catalog.get("electric.fan.NF-A4x10-FLX")["dimensions"]["hole"],4.3)
        for invalid in ("motion.rail.50x12x8x25x3.5x4", "frame.square_tube.10x10x80x5",
                        "electric.board.65x30x1.6x64x23x3","screw.low_head.M3x10x5x2x6"):
            with self.assertRaises(ValueError):
                catalog.get(invalid)

    def test_fit_on_exported_solid_and_replacement(self):
        with TemporaryDirectory() as d:
            write(d, {"model.py": """
                from build123d import Box, Pos, Cylinder
                import panda, catalog
                code = "screw.socket_head.M3x10"
                plate = Pos(0,0,-2)*Box(40,40,4) - catalog.cutter(code,4,allowance=0.2)
                plate -= Pos(10,0,-2)*Cylinder(1.1,5)   # smaller than the M3 tap drill
                plate -= Pos(-10,0,-2)*Cylinder(1.3,5)  # an M3 pilot hole for a screw driven into the part
                panda.export(plate,"lid")
                panda.hardware(code, parts=["lid"], points=[(0,0,0)],
                               fit=dict(depth=4,grip=4,thread_depth=8,engagement=5,mate="nut.hex.M3",head=True))
                panda.hardware("screw.socket_head.M3x12", parts="lid", points=[(10,0,0)],
                               fit=dict(depth=4,grip=4,thread_depth=8,mate="nut.hex.M4"))
                panda.hardware("screw.pan_head.M3x8", parts="lid", points=[(10,0,0)])
                panda.hardware("screw.button_head.M3x8", parts="lid", points=[(55,0,0)],fit=dict(depth=4))
                panda.hardware("screw.low_head.M3x10x5x2x2",parts="lid",points=[(0,0,0)],fit=dict(depth=4,grip=12))
                panda.hardware("screw.low_head.M3x10x5x2x2",parts="lid",points=[(0,0,0)])
                panda.hardware("screw.pan_head.M3x10", parts="lid", points=[(-10,0,0)])
                """})
            run(d)
            reqs = json.loads(Path(d, "out/requirements.json").read_text())
            failed = {(r["name"].split(" · ")[0],r["name"].split(" · ")[-1]) for r in reqs if not r["passed"]}
            self.assertEqual(failed, {("Hardware 2","thread match"),("Hardware 2","bottoming margin"),
                ("Hardware 2","cut clear"),("Hardware 3","screw entrance"),("Hardware 4","seat proximity")})
            self.assertEqual(sum(r["name"].startswith("Hardware 1 ·") for r in reqs), 7)
            self.assertIn("Hardware 6 · Pan head screw · screw entrance", {r["name"] for r in reqs if r["passed"]})

    def test_patterns_rotations_recess_and_mates(self):
        from build123d import Box, Pos, Plane
        import catalog, hardware_fit
        def overlap(a,b):
            common = a & b
            return sum(s.volume for s in common.solids()) if common else 0
        item="electric.stepper.SY42STH47-1206A"
        plane=Plane(origin=(0,0,0),z_dir=(1,0,0))
        plate=plane.location*(Pos(0,0,-2)*Box(55,55,4)-catalog.cutter(item,4,allowance=0.1))
        row=dict(catalog.get(item), points=[(0,0,0)])
        self.assertTrue(all(hardware_fit.checks(row,plate,overlap,depth=4,axis=(1,0,0)).values()))
        row["points"]=[(0,1,0)]
        self.assertFalse(hardware_fit.checks(row,plate,overlap,depth=4,axis=(1,0,0))["cut clear"])
        item="bearing.radial.608"
        row=dict(catalog.get(item),points=[(0,0,0)])
        seat=Pos(0,0,-4)*Box(35,35,8)-catalog.cutter(item,5)
        self.assertFalse(hardware_fit.checks(row,seat,overlap,depth=5)["seat depth"])
        self.assertFalse(hardware_fit.checks(row,seat,overlap,depth=7)["cut clear"])
        oversized=Pos(0,0,-4)*Box(35,35,8)-catalog.cutter(item,7,allowance=2)
        self.assertFalse(hardware_fit.checks(row,oversized,overlap,depth=7,max_gap=0.15)["radial gap"])
        self.assertTrue(hardware_fit.checks(row,oversized,overlap,depth=7,max_gap=1)["radial gap"])
        row=dict(catalog.get("motion.shaft.9x25"),points=[])
        self.assertFalse(hardware_fit.checks(row,None,overlap,mate=item)["bore clearance"])
        row=dict(catalog.get("motion.belt.100x2x6x1.4"),points=[])
        self.assertTrue(hardware_fit.checks(row,None,overlap,mate="motion.pulley.20x2x5x6")["belt pitch and width"])
        self.assertFalse(hardware_fit.checks(row,None,overlap,mate="motion.pulley.20x3x5x6")["belt pitch and width"])

    def test_all_mating_profiles(self):
        import catalog
        for family, (_, _, size, _) in catalog.FAMILIES.items():
            with self.subTest(family=family):
                code = family + "." + size
                tool = catalog.cutter(code, 6, groove=(6, 8))
                self.assertTrue(tool.is_valid)
                self.assertGreater(tool.volume, 0)
                self.assertAlmostEqual(tool.bounding_box().max.Z, 0, places=5)
                self.assertAlmostEqual(tool.bounding_box().min.Z, -6, places=5)

    def test_sizes(self):
        import catalog
        m = catalog.get("screw.socket_head.M3x12.0")
        self.assertEqual(m["catalog_id"], "screw.socket_head.M3x12")
        self.assertEqual(m["dimensions"]["head"], 5.5)
        self.assertEqual(m["spec"], "M3 × 12 mm · ISO 4762")
        self.assertAlmostEqual(catalog.cutter(m["catalog_id"], 5, allowance=0.2).bounding_box().size.X, 3.6)
        u = catalog.get("screw.socket_head.#6-32x1/2in")
        self.assertEqual(u["dimensions"]["length"], 12.7)
        self.assertNotIn("ISO", u["spec"])
        self.assertEqual(catalog.get("pin.dowel.1/8inx1in")["dimensions"]["diameter"], 3.175)
        for invalid in ("magnet.ring.5x3x1", "bearing.radial.LM8UU", "spring.compression.3x2x4x3",
                        "insert.heat_set.M3x4x5x7", "pin.dowel.5x0", "nut.fake.M4", "screw.socket_head.M3"):
            with self.assertRaises(ValueError):
                catalog.get(invalid)

    def test_only_declared_hardware_and_rebuild_removal(self):
        with TemporaryDirectory() as d:
            base = """
                import panda, catalog
                from build123d import Box
                catalog.get("bearing.radial.608")
                panda.export(Box(20,20,4), "lid")
                """
            write(d, {"model.py": base + """
                panda.hardware("screw.socket_head.M3x12", 2, parts=["lid"], points=[(0,0,2)])
                panda.hardware("screw.socket_head.M3x16", 4)
                """})
            run(d)
            path = Path(d, "out/assembly.json")
            a, b = json.loads(path.read_text())["hardware"]
            self.assertEqual(a["points"], [[0,0,2]])
            self.assertEqual(b["catalog_id"], "screw.socket_head.M3x16")
            write(d, {"model.py": base})
            run(d)
            self.assertFalse(path.exists())


class AssemblyTests(unittest.TestCase):
    def test_hardware_specs_and_locations(self):
        with TemporaryDirectory() as d:
            write(d, {"model.py": """
                import panda
                panda.hardware("Socket screw", 1, "M3 x 12 ISO 4762")
                panda.hardware("Socket screw", 2, "M3 x 12 ISO 4762", parts="lid",
                               points=[(5, 0, 2), (-5, 0, 2)], dimensions={"length": 12})
                panda.hardware("Socket screw", 4, "M4 x 8 ISO 4762")
                panda.hardware("Bearing", 2, "608-2RS")
                """})
            run(d)
            small, large, bearing = json.loads(Path(d, "out/assembly.json").read_text())["hardware"]
            self.assertEqual(small["qty"], 2)
            self.assertEqual(small["parts"], ["lid"])
            self.assertEqual(small["points"][1], [-5, 0, 2])
            self.assertEqual(small["dimensions"]["length"], 12)
            self.assertEqual(small["dimensions"]["pitch"], 0.5)
            self.assertEqual(large["dimensions"]["thread"], 4)
            self.assertEqual(bearing["dimensions"], {"bore": 8, "diameter": 22, "width": 7})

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


    def test_follower_joint_moves_with_its_leader(self):
        with TemporaryDirectory() as d:
            write(d, {"model.py": """
                from build123d import Box, Pos
                import panda

                panda.export(Pos(0, 0, -2) * Box(80, 40, 4), "frame")
                panda.export(Pos(-10, 0, 3) * Box(4, 4, 6), "a")
                panda.export(Pos(10, 0, 3) * Box(4, 4, 6), "b")
                panda.joint("a", "frame", "a", "slider", axis=(1, 0, 0), range=(0, 15))
                panda.joint("b", "frame", "b", "slider", axis=(1, 0, 0), range=(-15, 0), follows="a", ratio=-1)
                r = panda.motion_check("a", steps=15, ignore=("frame",))
                print("CLEAR", r["clear"])
                """})
            out = run(d)
            # Alone, a stops 1 mm short of b; with b coming the other way they meet at 8 mm.
            self.assertIn("CLEAR False", out)
            joints = {j["name"]: j for j in json.loads(Path(d, "out/assembly.json").read_text())["joints"]}
            self.assertEqual(joints["b"]["follows"], "a")
            self.assertAlmostEqual(joints["a"]["clashes"][0]["from"], 8, delta=0.3)


class ScaleTests(unittest.TestCase):
    def test_copies_and_groups(self):
        with TemporaryDirectory() as d:
            write(d, {"model.py": """
                from build123d import *
                import panda

                foot = Cylinder(5, 8)
                panda.export(foot.moved(Location((-30, 0, 0))), "foot_0", group="Feet")
                panda.export(Pos(30, 0, 0) * Cylinder(5, 8), "foot_1", group="Feet")
                def bracket():
                    return Box(20, 4, 10) + Pos(8, 5, 0) * Box(4, 14, 10) + Pos(-8, 3, 3) * Box(4, 2, 4)
                panda.export(Pos(0, 40, 0) * bracket(), "left")
                panda.export(Pos(40, 40, 0) * Rot(0, 0, 90) * bracket(), "left_2")
                panda.export(Pos(-40, 40, 0) * mirror(bracket(), Plane.YZ), "right")
                """})
            run(d)
            m = {p["name"]: p for p in json.loads(Path(d, "out/manifest.json").read_text())}
            self.assertEqual(m["foot_1"]["instance_of"], "foot_0")
            self.assertEqual(m["foot_0"]["group"], "Feet")
            self.assertEqual(m["left_2"]["instance_of"], "left")
            # A mirror image is the other hand, not a copy.
            self.assertIsNone(m["right"]["instance_of"])


class EngineeringOutputTests(unittest.TestCase):
    def test_fits_tolerances_and_stackups(self):
        with TemporaryDirectory() as d:
            write(d, {"model.py": """
                from build123d import *
                import panda

                panda.export(Box(60, 40, 10) - Cylinder(4, 10), "frame")
                panda.export(Cylinder(4, 30), "pin")
                panda.general_tolerance("f")
                panda.fit("H7/g6", 8, hole=("frame", "pin bore"), shaft=("pin", "pin"))
                panda.tolerance("frame", "height", 10, 0, -0.02)
                panda.gdt("frame", "pin bore", "perpendicularity", 0.01, "A", diameter=True)
                panda.stackup("Pin clearance", [("Bore", 8, 0.015, 0), ("Pin", 8, -0.005, -0.014, -1)], min=0)
                panda.stackup("Lid gap", [("Box", 60, 0.1), ("Lid", 59.4, 0.1, -0.1, -1)], min=0.45)
                """})
            run(d)
            tol = json.loads(Path(d, "out/tolerances.json").read_text())
            self.assertEqual(tol["general"], "ISO 2768-f")
            feats = {(f["part"], f["kind"]): f for f in tol["features"]}
            self.assertEqual(feats[("frame", "fit")]["limits"], [8.0, 8.015])
            self.assertEqual(feats[("pin", "fit")]["limits"], [7.986, 7.995])
            self.assertEqual(feats[("frame", "size")]["limits"], [9.98, 10.0])
            stack = {s["name"]: s for s in tol["stackups"]}
            # Worst case of an H7/g6 pair is the fit's own clearance range.
            self.assertEqual(stack["Pin clearance"]["worst"], [0.005, 0.029])
            self.assertEqual(stack["Lid gap"]["worst"], [0.4, 0.8])
            reqs = {r["name"]: r["passed"] for r in json.loads(Path(d, "out/requirements.json").read_text())}
            self.assertTrue(reqs["Pin clearance (worst case)"])
            self.assertFalse(reqs["Lid gap (worst case)"])

    def test_dfm_finds_what_each_process_cannot_make(self):
        import dfm
        from build123d import Align, Axis, Box, BuildPart, BuildSketch, Cylinder, Pos, RectangleRounded, extrude, fillet, offset

        pocket = Box(60, 40, 20) - Pos(0, 0, 5) * Box(16, 16, 10)
        r = dfm.check(pocket, "cnc")
        self.assertFalse(r["passed"])
        self.assertIn("inside corners", [f["check"] for f in r["findings"]])
        rounded = Box(60, 40, 20) - Pos(0, 0, 5) * fillet(Box(16, 16, 10).edges().filter_by(Axis.Z), 2)
        self.assertTrue(dfm.check(rounded, "cnc")["passed"])

        bent = Box(40, 20, 1.5, align=(Align.MIN, Align.CENTER, Align.MIN)) + Box(1.5, 20, 30, align=(Align.MIN, Align.CENTER, Align.MIN))
        r = dfm.check(bent, "sheet")
        self.assertEqual(r["thickness"], 1.5)
        self.assertIn("bend radius", [f["check"] for f in r["findings"] if f["severity"] == "error"])

        straight = Box(40, 30, 15) - Pos(0, 0, 2) * Box(36, 26, 15)
        self.assertIn("draft", [f["check"] for f in dfm.check(straight, "molding")["findings"]])
        with BuildPart() as cup:
            with BuildSketch():
                RectangleRounded(40, 30, 4)
            extrude(amount=15, taper=2)
            offset(amount=-2, openings=cup.faces().sort_by(Axis.Z)[-1])
        self.assertTrue(dfm.check(cup.part, "molding")["passed"])


class EditingTests(unittest.TestCase):
    def test_drag_metadata_does_not_execute_the_design(self):
        import params_info

        with TemporaryDirectory() as d:
            write(d, {"params.py": "W = 20.0  # [mm] Width\nraise SystemExit(2)\n"})
            params = params_info.read(os.path.join(d, "params.py"), literals_only=True)
            self.assertEqual([(p["name"], p["value"]) for p in params], [("W", 20.0)])

    def test_range_checks_link_only_planes_that_change_size(self):
        with TemporaryDirectory() as d:
            write(d, PROJECT)
            run(d)
            env = {**os.environ, "PYTHONPATH": str(LIB)}
            subprocess.run([sys.executable, "-W", "ignore", "-m", "sweep"], cwd=d, env=env, check=True, capture_output=True, timeout=120)
            report = json.loads(Path(d, ".cache/sweep.json").read_text())
            self.assertEqual(set(report["face_links"]), {"plate"})
            links = report["face_links"]["plate"]
            self.assertEqual(set(links), {"-x", "+x"})
            for name in links:
                self.assertEqual(links[name], [{"name": "PLATE_W", "rate": 0.5, "expected": [-30, 30]}])

    def test_probe_finds_the_parameter_behind_a_face(self):
        with TemporaryDirectory() as d:
            write(d, PROJECT)
            run(d)
            env = {**os.environ, "PYTHONPATH": str(LIB)}
            spec = json.dumps({"part": "plate", "source": "plate", "point": [30, 0, 2.5], "normal": [1, 0, 0]})
            r = subprocess.run([sys.executable, "-W", "ignore", "-m", "probe", spec], cwd=d, env=env, capture_output=True, text=True, timeout=300)
            line = [l for l in r.stdout.splitlines() if l.startswith("{")][-1]
            found = json.loads(line)["candidates"]
            # The plate's end moves half as fast as its (centred) width.
            self.assertEqual(found[0]["name"], "PLATE_W")
            self.assertAlmostEqual(found[0]["rate"], 0.5, places=2)

    def test_patched_params_follow_derived_values(self):
        import params_info

        src = "A = 10.0  # [mm] A (5..20)\nB = A * 2\nN = 3  # [count] N (1..6)\n"
        out = params_info.patch_source(src, {"A": 12.5, "N": 4.4})
        self.assertIn("A = 12.5", out)
        self.assertIn("N = 4", out)
        self.assertIn("B = A * 2", out)


class AgentOutputTests(unittest.TestCase):
    """What the agent reads, so that it needs no look-ups of its own."""

    def test_listed_signatures_match_the_code(self):
        import importlib
        import inspect
        import re

        text = (ROOT / "runtime/skills/structure.md").read_text()
        section = text.split("# Signatures\n", 1)[1].split("\n# ", 1)[0]
        listed = re.findall(r"^(\w+)\.(\w+)(\(.*?\))(?:   #.*)?$", section, re.M)
        self.assertGreater(len(listed), 18)
        for module, name, signature in listed:
            with self.subTest(f"{module}.{name}"):
                real = inspect.signature(getattr(importlib.import_module(module), name))
                self.assertEqual(signature, str(real))

    def test_listed_return_values_match_the_code(self):
        import calcs
        import standards
        from build123d import Box, Cylinder, Pos
        import features
        import panda

        r = calcs.cantilever(50, 60, calcs.rect(20, 6), "PETG")
        self.assertLessEqual({"stress_MPa", "deflection_mm", "safety_factor"}, set(r))
        m = standards.metric("M4")
        self.assertTrue(m.clearance["normal"] and m.head["d"] and m.head["height"] and m.nut["across_corners"] and m.washer["thickness"])
        with TemporaryDirectory() as d, chdir(d):
            self.assertEqual(panda.clearance(Box(10, 10, 10), Pos(4, 0, 0) * Box(10, 10, 10)), 0)
            hole = panda.holes(Box(20, 20, 5) - Cylinder(2, 5))[0]
        self.assertLessEqual({"d", "kind", "axis", "at", "length"}, set(hole))
        for tool in (features.screw_hole("M4", 12), features.nut_trap("M4", 4, through=8)):
            self.assertAlmostEqual(tool.bounding_box().max.Z, 0, delta=0.02)
            self.assertAlmostEqual(tool.bounding_box().min.Z, -12, delta=0.02)

    def test_requirements_take_names_and_yes_no(self):
        import numpy as np
        import panda

        with TemporaryDirectory() as d, chdir(d):
            Path("out").mkdir()
            req = panda.requirement
            self.assertTrue(req("Material", "PETG", "is", "PETG"))
            self.assertTrue(req("Material again", "PETG", "==", "PETG"))
            self.assertFalse(req("Wrong material", "PLA", "is", "PETG"))
            self.assertTrue(req("One solid", np.bool_(True), "is", True))
            self.assertFalse(req("Clears", False, "is", True))
            self.assertFalse(req("Overlaps", True, "is", False))
            self.assertTrue(req("No overlap", False, "is", False))
            self.assertTrue(req("Screws", 4, "is", 4))
            self.assertFalse(req("Too few screws", 3, "is", 4))
            self.assertTrue(req("Width", 60.0, "==", 60))
            with self.assertRaisesRegex(ValueError, "is text"):
                req("Width in words", "wide", ">=", 4)
            saved = {r["name"]: r for r in json.loads(Path("out/requirements.json").read_text())}
            self.assertEqual((saved["Wrong material"]["value"], saved["Wrong material"]["passed"]), ("PLA", False))

    def test_print_report_only_for_the_agent_and_new_shapes(self):
        with TemporaryDirectory() as d:
            write(d, PROJECT)
            self.assertNotIn("[print]", run(d))
            first = run(d, PANDA_AGENT="1")
            self.assertRegex(first, r"\[print\] plate: \d+ mm2 on the bed, 0.0 cm3 of support, thinnest wall \d")
            self.assertIn("one valid solid, watertight mesh", first)
            self.assertNotIn("[print]", run(d, PANDA_AGENT="1"))

    def test_holes_and_hardware_print_one_line_each_kind(self):
        import contextlib
        import io
        from build123d import Box, Cylinder, Pos
        import panda

        with TemporaryDirectory() as d, chdir(d):
            plate = Box(60, 60, 4)
            for x in (-20, 0, 20):
                for y in (-20, 0, 20):
                    plate -= Pos(x, y, 0) * Cylinder(1.7, 4)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(len(panda.holes(plate)), 9)
                self.assertEqual(len(panda.holes(plate)), 9)
            self.assertRegex(out.getvalue(), r"^\[holes\] hole d3\.4 x9 along Z at \(-20, -20, \S+\), .* \+1 more\n$")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                panda.export(plate, "plate")
                panda.hardware("screw.socket_head.M3x8", 2, parts=["plate"], points=[(-20, -20, 2), (20, 20, 2)], fit=dict(depth=4, head=True))
                panda.hardware("screw.socket_head.M3x8", 2, parts=["plate"], points=[(-20, -20, 2), (10, 10, 2)], fit=dict(depth=4))
            lines = [l for l in out.getvalue().splitlines() if l.startswith("[requirement]")]
            self.assertEqual(sum("PASS" in l for l in lines), 2)
            self.assertTrue(any("FAIL" in l and "cut clear" in l for l in lines))
            saved = [r["name"] for r in json.loads(Path("out/requirements.json").read_text())]
            self.assertTrue(len(saved) >= 3 and all(n.count(" · ") == 2 for n in saved), saved)

    def test_sweep_says_where_and_why_a_range_fails(self):
        with TemporaryDirectory() as d:
            write(d, {
                "params.py": "W = 60.0  # [mm] Width (40..120)\n",
                "model.py": """
                    from build123d import Box
                    from params import W
                    import panda
                    panda.export(Box(W, 20, 5), "bar")
                    panda.requirement("Fits the slot", W, "<=", 100, "mm")
                    """,
            })
            run(d)
            r = subprocess.run([sys.executable, "-W", "ignore", "-m", "sweep"], cwd=d, env={**os.environ, "PYTHONPATH": str(LIB)}, check=True, capture_output=True, text=True, timeout=120)
            self.assertRegex(r.stdout, r"\[sweep\] W = 60\.0 works from 40\S* to \d+\S*; at 120\S*: .*Fits the slot")


if __name__ == "__main__":
    unittest.main()
