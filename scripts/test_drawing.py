"""Run with runtime/py/bin/python scripts/test_drawing.py."""
from contextlib import chdir
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from build123d import Axis, Box, Cylinder, Pos, export_step, fillet
import pymupdf as fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/lib"))
import drawing


class DrawingTests(unittest.TestCase):
    def test_section_uses_bore_position(self):
        plate = Box(70, 40, 8) - Pos(12, 6, 0) * Cylinder(4, 12)
        holes = drawing.round_features(plate)
        profiles, source, pos = drawing.cut_profile(plate, holes)
        self.assertEqual(source, "top")
        self.assertAlmostEqual(pos, 6)
        self.assertEqual(len(profiles), 2)
        self.assertAlmostEqual(holes[0]["length"], 8)

    def test_stepped_hole_and_fillet(self):
        plate = Box(70, 40, 8)
        plate = fillet(plate.edges().filter_by(Axis.Z), 3)
        plate -= Cylinder(2, 12)
        plate -= Pos(0, 0, 3) * Cylinder(4, 2)
        holes, groups, surfaces, *_ = drawing.feature_data(plate)
        self.assertEqual(len(holes), 2)
        self.assertEqual(groups["Z", 8][0]["steps"], [(8, 2), (4, 6)])
        self.assertIn(("R3", "Z", "8", 4), surfaces)

    def test_rectangular_pocket_offsets(self):
        block = Box(70, 40, 8) - Pos(5, 3, 4) * Box(18, 12, 6)
        sheet, _, _ = drawing.draw_part({"name": "block"}, block, "Pocket", [], 1, 1)
        try:
            labels = {text.get_text() for text in sheet.ax.texts}
            self.assertTrue({"31", "18", "21", "17", "12", "11"} <= labels)
        finally:
            drawing.plt.close(sheet.fig)

    def test_assembly_and_filtered_export(self):
        with TemporaryDirectory() as tmp, chdir(tmp):
            root = Path("out")
            (root / "step").mkdir(parents=True)
            export_step(Box(44, 26, 5), "out/step/plate.step")
            export_step(Pos(0, 0, 10) * Cylinder(6, 15), "out/step/pin.step")
            (root / "manifest.json").write_text(json.dumps([
                {"name": "plate", "material": "Aluminium"},
                {"name": "context", "reference": True},
                {"name": "pin"},
            ]))
            drawing.main(["--colors", "#cc2200,#22cc00", "--title", "Support"])
            folder = root / "drawings"
            with fitz.open(folder / "drawings.pdf") as doc:
                self.assertEqual(len(doc), 3)
                cover = doc[0].get_text()
                for term in ["EXPLODED VIEW", "BILL OF MATERIALS", "Aluminium", "pin"]:
                    self.assertIn(term, cover)
                self.assertNotIn("context", cover)
                self.assertIn("SECTION A", doc[2].get_text())
                self.assertTrue(any("Figtree" in font[3] for font in doc[1].get_fonts()))
                self.assertGreater(len(doc[1].get_images()), 0)
            self.assertTrue((folder / "pin.dxf").exists())
            drawing.main(["--parts", "pin", "--colors", "#cc2200,#22cc00"])
            with fitz.open(folder / "drawings.pdf") as doc:
                self.assertEqual(len(doc), 1)
                self.assertNotIn("EXPLODED VIEW", doc[0].get_text())
                image = fitz.Pixmap(doc, doc[0].get_images()[0][0])
                red, green, *_ = image.pixel(image.width // 2, image.height // 2)
                self.assertGreater(green, red)


if __name__ == "__main__":
    unittest.main()
