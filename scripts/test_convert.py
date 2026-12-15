"""Neutral-format export and import round trips (python -m unittest scripts/test_convert.py)."""

import os
import tempfile
import unittest
import zipfile
from pathlib import Path

from build123d import Axis, Box, BuildPart, Cylinder, Hole, Locations, Pos, export_brep, export_step, fillet

import convert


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

    def test_unknown_format(self):
        with self.assertRaises(ValueError):
            convert.export_parts("dwg", ["bracket"], [], "x/dwg", "demo")


if __name__ == "__main__":
    unittest.main()
