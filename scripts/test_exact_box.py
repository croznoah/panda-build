"""exact_box against OpenCascade's own exact bounding boxes (AddOptimal). Run with
runtime/py/bin/python scripts/test_exact_box.py."""

from pathlib import Path
import math
import random
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/lib"))
from build123d import (Axis, Box, Compound, Cone, Cylinder, Edge, Location, Plane, Pos, Rectangle, Rot, Solid,
                       Sphere, Torus, Vertex, Wire, export_stl, import_stl, offset)
import exact_box

NEAR = 2e-7  # OpenCascade stops its own search within 1e-7 mm


def spline_solid():
    """A loft through changing sections: B-spline faces, as sweep_morph makes."""
    sections = []
    for i in range(6):
        w = Wire.make_ellipse(4 + i % 3, 2.5 + 0.3 * i)
        sections.append(Pos(0.8 * i, 0, 6 * i) * Rot(0, 4 * i, 10 * i) * w)
    return Solid.make_loft(sections)


def shapes():
    box = Box(20, 12, 8)
    pipe = Solid.sweep(Pos(0, 0, 0) * Wire.make_circle(1.5), Edge.make_spline([(0, 0, 0), (3, 2, 8), (-2, 6, 15)], tangents=[(0, 0, 1), (0, 0, 1)]))
    return {
        "box": box,
        "rounded box": box.fillet(2, box.edges()),
        "tilted rounded box": Rot(20, 35, 50) * box.fillet(1.5, box.edges()),
        "half rounded box": Rot(33, 0, 12) * box.fillet(3, box.edges().filter_by(Axis.Z)),
        "chamfered box": box.chamfer(1, 2, box.edges()),
        "sphere": Pos(3, 4, 5) * Sphere(5),
        "tilted sphere": Rot(10, 20, 30) * Sphere(5),
        "part sphere": Rot(40, 10, 5) * Sphere(6, -30, 50, 200),
        "cut sphere": Rot(15, 70, 0) * (Sphere(7) - Pos(3, 2, 1) * Box(8, 8, 8)),
        "torus": Torus(10, 3),
        "tilted torus": Pos(1, 2, 3) * Rot(70, 25, 10) * Torus(10, 3),
        "part torus": Rot(15, 35, 60) * Torus(10, 3, 20, 200, 250),
        "spindle torus": Rot(15, 35, 60) * Solid.make_torus(3, 2.9),
        "cut torus": Rot(5, 50, 0) * (Torus(10, 3) - Pos(6, 5, 0) * Box(12, 9, 8)),
        "tilted cylinder": Rot(30, 40, 0) * Cylinder(4, 15),
        "part cylinder": Rot(30, 40, 0) * Cylinder(4, 15, 130),
        "cone": Rot(30, 40, 0) * Cone(6, 2, 9),
        "spline loft": spline_solid(),
        "tilted loft": Pos(4, 5, 6) * Rot(50, 30, 10) * spline_solid(),
        "loft on a plate": spline_solid() + Pos(2, 0, 10) * Box(60, 60, 3),
        "pipe": Rot(0, 60, 20) * pipe,
        "shelled": Rot(20, 10, 0) * offset(box.fillet(2, box.edges().filter_by(Axis.Z)), -1, openings=box.faces().sort_by(Axis.Z)[-1:]),
        "mirrored": (Rot(20, 35, 50) * (Torus(8, 2) + Pos(8, 0, 0) * Sphere(3))).mirror(Plane.YZ),
        "two solids": Compound([Pos(0, 40, 0) * Box(3, 3, 3), Pos(60, 0, 0) * Sphere(2)]),
        "face": Pos(0, 0, 9) * Rot(10, 20, 0) * Rectangle(5, 5).faces()[0],
        "edge": Edge.make_line((30, -30, 0), (40, -10, 20)),
        "arc": Edge.make_three_point_arc((0, 0, 0), (3, 2, 1), (5, 0, 4)),
        "vertex": Vertex(1, 2, 3),
        "wire": Pos(0, 0, 30) * Rot(20, 30, 0) * Wire.make_circle(4),
        "free edge and vertex": Compound([Pos(-30, 0, 0) * Box(3, 3, 3), Edge.make_line((-40, 0, 0), (-35, 5, 0)), Vertex(0, 90, 0)]),
    }


def values(box):
    return (*box.min, *box.max)


def reach(shape, box):
    """box, grown to hold a fine grid of points on the shape's spheres and tori (whole
    patches: they fill their range of parameters)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools

    lo, hi = list(box[:3]), list(box[3:])
    for face in shape.faces():
        if face.geom_type.name not in ("SPHERE", "TORUS"):
            continue
        surface = BRepAdaptor_Surface(face.wrapped)
        u0, u1, v0, v1 = BRepTools.UVBounds_s(face.wrapped)
        for i in range(401):
            for j in range(201):
                p = surface.Value(u0 + (u1 - u0) * i / 400, v0 + (v1 - v0) * j / 200)
                for k, v in enumerate((p.X(), p.Y(), p.Z())):
                    lo[k], hi[k] = min(lo[k], v), max(hi[k], v)
    return (*lo, *hi)


class BoxTests(unittest.TestCase):
    def same(self, shape, missed_by_occt=False):
        exact_box._boxes.clear()
        ours, theirs = values(shape.bounding_box()), values(exact_box._search(shape))
        if missed_by_occt:
            # OpenCascade's search now and then stops short of the extreme (3 of 3000
            # random patches, by up to 0.03 mm). Points on the surface settle it.
            theirs = reach(shape, theirs)
            for a, b in zip(ours, theirs):
                self.assertAlmostEqual(a, b, delta=2e-4)
            return ours
        for a, b in zip(ours, theirs):
            self.assertAlmostEqual(a, b, delta=NEAR)
        return ours

    def test_shapes(self):
        for name, shape in shapes().items():
            with self.subTest(name):
                self.same(shape)
                if len(shape.faces()) > 1:
                    for face in shape.faces():
                        self.same(face)

    def test_random_round_faces(self):
        rng = random.Random(4)
        for i in range(150):
            turn = Rot(*(rng.uniform(0, 360) for _ in range(3)))
            at = Pos(*(rng.uniform(-50, 50) for _ in range(3)))
            if i % 2:
                big = rng.uniform(4, 12)
                a = rng.uniform(0, 300)
                solid = Torus(big, rng.uniform(0.5, big * 0.9), a, a + rng.uniform(20, 359), rng.uniform(10, 360))
            else:
                a = rng.uniform(-89, 60)
                solid = Sphere(rng.uniform(1, 9), a, rng.uniform(a + 5, 90), rng.uniform(10, 360))
            with self.subTest(i):
                self.same(at * turn * solid, missed_by_occt=i == 78)

    def test_known_sizes(self):
        a = self.same(Pos(1, 2, 3) * Rot(12, 34, 56) * Sphere(5))
        for v, want in zip(a, (-4, -3, -2, 6, 7, 8)):
            self.assertAlmostEqual(v, want, delta=NEAR)
        # A torus tilted by t about X: 10 sin t + 3 up, 10 cos t + 3 across.
        t = math.radians(25)
        a = self.same(Rot(25, 0, 0) * Torus(10, 3))
        for v, want in zip(a[3:], (13, 10 * math.cos(t) + 3, 10 * math.sin(t) + 3)):
            self.assertAlmostEqual(v, want, delta=NEAR)

    def test_remembers_by_place(self):
        shape = Rot(10, 20, 30) * Torus(8, 2)
        first = values(shape.bounding_box())
        self.assertEqual(values(shape.bounding_box()), first)
        moved = shape.moved(Location((100, 0, 0)))
        self.assertAlmostEqual(values(moved.bounding_box())[0], first[0] + 100, delta=NEAR)
        turned = shape.moved(Location((0, 0, 0), (0, 0, 45)))
        self.assertEqual(values(shape.bounding_box()), first)
        self.same(turned)

    def test_memory_is_bounded(self):
        keep, exact_box.KEEP = exact_box.KEEP, 20
        try:
            exact_box._boxes.clear()
            for i in range(30):
                (Pos(i, 0, 0) * Box(1, 1, 1)).bounding_box()
            self.assertLessEqual(len(exact_box._boxes), 20)
            self.assertAlmostEqual((Pos(3, 0, 0) * Box(1, 1, 1)).bounding_box().max.X, 3.5, delta=NEAR)
        finally:
            exact_box.KEEP = keep

    def test_a_coarse_mesh_does_not_change_the_box(self):
        shape = Rot(20, 30, 0) * Sphere(10)
        want = self.same(shape)
        with tempfile.TemporaryDirectory() as tmp:
            export_stl(shape, f"{tmp}/a.stl", tolerance=2, angular_tolerance=1)
            exact_box._boxes.clear()
            self.assertEqual(values(shape.bounding_box()), want)
            self.assertFalse(any(has_mesh(f) for f in shape.faces()))  # dropped, as build123d does
            export_stl(Box(10, 20, 30), f"{tmp}/b.stl")
            self.same(import_stl(f"{tmp}/b.stl"))  # a face with a mesh and no surface

    def test_empty_and_loose(self):
        self.assertTrue(Compound([]).bounding_box().is_empty)
        self.assertEqual(values(Sphere(3).bounding_box(optimal=False)), values(exact_box._search(Sphere(3), None, False)))

    def test_inside_agrees_with_the_box(self):
        outer = (-12, -12, -12, 12, 12, 12)
        for name, shape in shapes().items():
            for face in shape.faces():
                b = values(exact_box._search(face))
                want = all(v >= -12.01 for v in b[:3]) and all(v <= 12.01 for v in b[3:])
                with self.subTest(name):
                    self.assertEqual(exact_box.inside(face.wrapped, outer, 0.01), want)

    def test_hull_holds_every_spline_face(self):
        seen = 0
        for shape in shapes().values():
            for face in shape.faces():
                hull = exact_box._hull(face.wrapped)
                if hull is not None:
                    seen += 1
                    b = values(exact_box._search(face))
                    self.assertTrue(all(h <= v + NEAR for h, v in zip(hull[:3], b[:3])) and all(h >= v - NEAR for h, v in zip(hull[3:], b[3:])))
        self.assertGreaterEqual(seen, 5)

    def test_quicker_on_round_parts(self):
        base = Box(30, 20, 10)
        box = Rot(10, 20, 30) * base.fillet(2, base.edges())
        exact_box._boxes.clear()
        t = time.perf_counter()
        box.bounding_box()
        ours = time.perf_counter() - t
        t = time.perf_counter()
        exact_box._search(box)
        self.assertLess(ours, time.perf_counter() - t)


def has_mesh(face):
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location

    return BRep_Tool.Triangulation_s(face.wrapped, TopLoc_Location()) is not None


if __name__ == "__main__":
    unittest.main()
