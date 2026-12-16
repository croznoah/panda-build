"""Neutral-format export and import round trips. Run with runtime/py/bin/python scripts/test_convert.py."""

import os
import tempfile
import unittest
import zipfile
from pathlib import Path

import sys

from build123d import Axis, Box, BuildPart, Cylinder, Hole, Locations, Pos, export_brep, export_step, fillet

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/lib"))
import convert  # noqa: E402


class ConvertTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cwd = os.getcwd()
        os.chdir(cls.tmp.name)
        Path("out/step").mkdir(parents=True)
        with BuildPart() as p:
            Box(40, 20, 10)
            with Locations((10, 0, 5)):
                Hole(3)
            fillet(p.edges().filter_by(Axis.Z), 2)
        cls.bracket = p.part
        export_step(cls.bracket, "out/step/bracket.step")
        export_step(Pos(60, 0, 0) * Cylinder(8, 15), "out/step/pin.step")

    @classmethod
    def tearDownClass(cls):
        os.chdir(cls.cwd)
        cls.tmp.cleanup()

    def export(self, fmt):
        return convert.export_parts(fmt, ["bracket", "pin"], ["#e07a5f", "#3d85c6"], f"x/{fmt}", "demo")

    def test_exact_formats_round_trip(self):
        # IGES and BREP keep the exact solid: same volume back, still one closed solid per part.
        from build123d import import_step

        for fmt in ("iges", "brep"):
            files = self.export(fmt)
            self.assertEqual(len(files), 2)
            r = convert.import_file(next(f for f in files if "bracket" in f))
            self.assertEqual(r["kind"], "solid")
            back = import_step(r["file"])
            self.assertEqual(len(back.solids()), 1, fmt)
            self.assertAlmostEqual(back.volume / self.bracket.volume, 1, delta=1e-4, msg=fmt)

    def test_mesh_formats_round_trip(self):
        # Meshes come back watertight at true size in mm (glTF is written in metres and read back).
        for fmt, count in (("3mf", 1), ("glb", 1), ("obj", 2), ("ply", 2)):
            files = self.export(fmt)
            self.assertEqual(len(files), count, fmt)
            r = convert.import_file(files[0])
            self.assertEqual(r["kind"], "mesh")
            self.assertNotIn("not watertight", r["summary"], fmt)
            size = "88.0 x 20.0 x 15.0" if count == 1 else "40.0 x 20.0 x 10.0"
            self.assertIn(size, r["summary"], fmt)

    def test_freecad_document(self):
        # A FreeCAD file is a zip of XML plus one BREP per object; only visible objects count.
        export_brep(self.bracket, "body.brp")
        export_brep(Box(5, 5, 5), "hidden.brp")
        doc = ('<Document><Objects/><ObjectData>'
               '<Object name="Body"><Properties><Property name="Shape" type="Part::PropertyPartShape"><Part file="PartShape.brp"/></Property></Properties></Object>'
               '<Object name="Pad"><Properties><Property name="Shape" type="Part::PropertyPartShape"><Part file="PartShape1.brp"/></Property></Properties></Object>'
               '</ObjectData></Document>')
        gui = ('<Document><ViewProviderData>'
               '<ViewProvider name="Body"><Properties><Property name="Visibility" type="App::PropertyBool"><Bool value="true"/></Property></Properties></ViewProvider>'
               '<ViewProvider name="Pad"><Properties><Property name="Visibility" type="App::PropertyBool"><Bool value="false"/></Property></Properties></ViewProvider>'
               '</ViewProviderData></Document>')
        with zipfile.ZipFile("part.FCStd", "w") as z:
            z.writestr("Document.xml", doc)
            z.writestr("GuiDocument.xml", gui)
            z.write("body.brp", "PartShape.brp")
            z.write("hidden.brp", "PartShape1.brp")
        r = convert.import_file("part.FCStd")
        self.assertEqual(r["kind"], "solid")
        self.assertIn("1 solid,", r["summary"])
        self.assertIn("40.0 x 20.0 x 10.0", r["summary"])

    def test_design_from_files(self):
        # The home page's Import: each file becomes parts (an assembly splits by its own part
        # names, a mesh becomes a solid), a broken file is skipped, and model.py rebuilds the same.
        import json
        import subprocess
        import sys

        import trimesh
        from build123d import Compound

        here = os.getcwd()
        Path("design/refs").mkdir(parents=True)
        os.chdir("design")
        try:
            base, pin = Pos(0, 0, 0) * self.bracket, Pos(60, 0, 0) * Cylinder(8, 15)
            base.label, pin.label = "base_plate", "Locating pin"
            export_step(Compound(children=[base, pin]), "refs/fixture.step")
            export_brep(self.bracket, "refs/bracket.brep")
            trimesh.creation.icosphere(3, radius=10).export("refs/ball.obj")
            Path("refs/broken.stl").write_text("solid nothing\nendsolid nothing\n")
            r = convert.import_design(["refs/fixture.step", "refs/bracket.brep", "refs/ball.obj", "refs/broken.stl"])
            self.assertTrue(r["ok"])
            self.assertEqual(r["parts"], ["base_plate", "locating_pin", "bracket", "ball"])
            self.assertEqual([s["file"] for s in r["skipped"]], ["broken.stl"])
            first = {p["name"]: p for p in json.loads(Path("out/manifest.json").read_text())}
            self.assertEqual(first["locating_pin"]["label"], "Locating pin")
            self.assertAlmostEqual(first["bracket"]["volume_cm3"], self.bracket.volume / 1000, delta=1e-3)
            self.assertTrue(first["ball"]["valid"] and first["ball"]["watertight"])
            self.assertAlmostEqual(first["ball"]["volume_cm3"], trimesh.load("refs/ball.obj").volume / 1000, delta=1e-3)
            env = {**os.environ, "PYTHONPATH": os.pathsep.join(sys.path)}
            subprocess.run([sys.executable, "-W", "ignore", "model.py"], check=True, capture_output=True, env=env)
            again = {p["name"]: p for p in json.loads(Path("out/manifest.json").read_text())}
            self.assertEqual({k: (v["label"], v["size"]) for k, v in again.items()}, {k: (v["label"], v["size"]) for k, v in first.items()})
        finally:
            os.chdir(here)

    def test_unknown_format(self):
        with self.assertRaises(ValueError):
            convert.export_parts("dwg", ["bracket"], [], "x/dwg", "demo")


if __name__ == "__main__":
    unittest.main()
