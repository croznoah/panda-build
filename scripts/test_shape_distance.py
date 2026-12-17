"""shape_distance against build123d's Shape.distance_to, and the blend and fillet
checks built on it against the slower ways they replaced. Run with
runtime/py/bin/python scripts/test_shape_distance.py."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/lib"))
from build123d import Axis, Box, Compound, Cylinder, Edge, Pos, Rectangle, Rot, Shell, Solid, Sphere, Torus, Vertex, Wire
import panda
import shape_distance


def spline_solid():
    """A loft through changing sections: B-spline faces, as sweep_morph makes."""
    sections = []
    for i in range(6):
        w = Wire.make_ellipse(4 + i % 3, 2.5 + 0.3 * i)
        sections.append(Pos(0.8 * i, 0, 6 * i) * Rot(0, 4 * i, 10 * i) * w)
    return Solid.make_loft(sections)


def shapes():
    box = Box(20, 12, 8)
    rounded = box.fillet(2, box.edges().filter_by(Axis.Z))
    loft = spline_solid()
    return {
        "box": box,
        "solid box": Pos(-3, -40, 2) * Solid(Box(6, 6, 6).solids()[0].wrapped),
        "in rounded box": Pos(1, 1, 0) * Solid(Box(2, 2, 2).solids()[0].wrapped),
        "rounded box": rounded,
        "cylinder": Pos(30, 2, 1) * Rot(20, 10, 0) * Cylinder(4, 15),
        "sphere": Pos(-5, 25, 3) * Sphere(5),
        "torus": Pos(8, -20, 4) * Rot(70, 0, 0) * Torus(6, 1.5),
        "spline loft": Pos(40, 30, -10) * loft,
        "moved loft": Pos(1, 1, -20) * Rot(0, 30, 10) * loft,
        "two solids": Compound([Pos(0, 40, 0) * Box(3, 3, 3), Pos(60, 0, 0) * Sphere(2)]),
        "inside box": Box(2, 2, 2),
        "crossing box": Pos(9, 0, 0) * Box(4, 4, 4),
        "touching box": Pos(12, 0, 0) * Box(4, 4, 4),
        "face": Pos(0, 0, 9) * Rectangle(5, 5).faces()[0],
        "edge": Edge.make_line((30, -30, 0), (40, -10, 20)),
        "wire": Pos(0, 0, 30) * Wire.make_circle(4),
        "with free edge": Compound([Pos(-30, 0, 0) * Box(3, 3, 3), Edge.make_line((-40, 0, 0), (-35, 5, 0))]),
    }


class DistanceTests(unittest.TestCase):
    def test_same_value_as_distance_to(self):
        named = shapes()
        names = list(named)
        for i, n in enumerate(names):
            for m in names[i + 1:]:
                a, b = named[n], named[m]
                with self.subTest(a=n, b=m):
                    self.assertEqual(shape_distance.distance(a, b), a.distance_to(b))
                    self.assertEqual(shape_distance.distance(b, a), b.distance_to(a))

    def test_containment(self):
        # 0 when a vertex of one lies inside the other and that other is a solid;
        # otherwise (a compound of solids, a shell) the gap between the surfaces.
        big, small = Box(20, 20, 20), Box(2, 2, 2)
        solid, inner = Solid(big.solids()[0].wrapped), Solid(small.solids()[0].wrapped)
        two = Compound([Pos(3, 3, 3) * inner, Pos(40, 0, 0) * inner])  # one piece inside, one outside
        cases = [(big, small), (solid, small), (small, solid), (solid, inner), (Compound([solid]), inner),
                 (solid, two), (two, solid), (Shell(solid.faces()), inner), (solid, Edge.make_line((0, 0, 0), (1, 1, 1))),
                 (solid, Pos(0, 0, 0.5) * Wire.make_circle(2))]
        for depth in (1e-2, 2.5e-3, 2e-3, 1.5e-3, 1.1e-3, 1e-3, 9e-4, 5e-4, 1e-6, 0):
            cases += [(solid, Vertex(10 - depth, 0, 0)), (Vertex(10 + depth, 3, 1), solid),
                      (solid, Pos(9 - depth, 0, 0) * inner), (solid, Pos(11 + depth, 0, 0) * inner)]
        for a, b in cases:
            with self.subTest(a=type(a).__name__, b=type(b).__name__, at=b.center() if hasattr(b, "center") else b):
                self.assertEqual(shape_distance.distance(a, b), a.distance_to(b))
                self.assertEqual(shape_distance.distance(b, a), b.distance_to(a))

    def test_points(self):
        named = shapes()
        for p in [(0, 0, 0), (25, 3, 1), (40, 30, 5), (-5, 25, 9), (100, 100, 100)]:
            for n, s in named.items():
                with self.subTest(shape=n, point=p):
                    self.assertEqual(shape_distance.distance(s, p), s.distance_to(Vertex(*p)))

    def test_surface_near_matches_distance(self):
        # Surface.near asks whether a point is on the surface. For points on or just
        # off it (all that blend's seam search asks about) that is distance_to < tol;
        # deep inside a solid distance_to says 0 and near says no.
        named = shapes()
        tol = 1e-3
        for n in ["rounded box", "spline loft", "torus", "two solids"]:
            s = named[n]
            surface = shape_distance.Surface(s, tol)
            points = [e.center() for e in s.edges()] + [e @ 0.3 for e in s.edges()] + [f.center() for f in s.faces()]
            near = [p + (0.0005, 0, 0) for p in points[:8]] + [p + (0, 0.002, 0) for p in points[:8]]
            for p in points + near:
                with self.subTest(shape=n, point=tuple(p)):
                    on_faces = min(f.distance_to(Vertex(p.X, p.Y, p.Z)) for f in s.faces()) < tol
                    self.assertEqual(surface.near((p.X, p.Y, p.Z)), on_faces)
                    if any(f.distance_to(Vertex(p.X, p.Y, p.Z)) < 1e-9 for f in s.faces()):
                        self.assertTrue(s.distance_to(Vertex(p.X, p.Y, p.Z)) < tol)
            self.assertFalse(surface.near(tuple(s.center())) and min(f.distance_to(s.center()) for f in s.faces()) >= tol)


def old_seams(a, b, u, tol=1e-3):
    """blend's seam search as it was: Shape.distance_to from each edge midpoint."""
    out = []
    for e in u.edges():
        c = e.center()
        p = Vertex(c.X, c.Y, c.Z)
        if a.distance_to(p) < tol and b.distance_to(p) < tol:
            out.append(e)
    return out


def old_sane(res, base):
    """panda._sane as it was: whole-shape boxes, base measured each time."""
    try:
        if res is None or not res.is_valid or len(res.solids()) != len(base.solids()):
            return False
        a, b = res.bounding_box(), base.bounding_box()
        if (a.min.X < b.min.X - 0.01 or a.min.Y < b.min.Y - 0.01 or a.min.Z < b.min.Z - 0.01
                or a.max.X > b.max.X + 0.01 or a.max.Y > b.max.Y + 0.01 or a.max.Z > b.max.Z + 0.01):
            return False
        return abs(res.volume - base.volume) < 0.15 * base.volume
    except Exception:
        return False


class BlendTests(unittest.TestCase):
    def joints(self):
        plate = Box(30, 20, 4)
        return [
            (plate, Pos(0, 0, 5) * Cylinder(4, 8)),
            (plate, Pos(8, 3, 2) * Rot(20, 0, 0) * Box(6, 6, 10)),
            (plate, Pos(0, 0, 1) * spline_solid()),
            (Pos(40, 0, 0) * plate, Pos(0, 0, 5) * Cylinder(4, 8)),  # apart: no seams
        ]

    def test_seams_match_the_old_search(self):
        for i, (a, b) in enumerate(self.joints()):
            u = (a + b).clean()
            with self.subTest(joint=i):
                new, old = panda._seam_edges(a, b, u), old_seams(a, b, u)
                self.assertEqual(len(new), len(old))
                self.assertTrue(all(x.is_same(y) for x, y in zip(new, old)))
        self.assertTrue(panda._seam_edges(*self.joints()[0], (self.joints()[0][0] + self.joints()[0][1]).clean()))

    def test_fillet_check_matches_the_old_check(self):
        for i, (a, b) in enumerate(self.joints()[:3]):
            u = (a + b).clean()
            seams = panda._seam_edges(a, b, u)
            measured = panda._measure(u)
            results = [u, None, Pos(0.5, 0, 0) * u, Pos(0, 0, 0.005) * u, u.scale(1.3), a, Compound([u, Pos(50, 0, 0) * Box(1, 1, 1)])]
            for r in (0.3, 1, 2, 4):
                try:
                    results.append(u.fillet(r, seams))
                except Exception:
                    pass
            grown = Pos(0, 0, 0) * u + Pos(0, 0, -2.5) * Box(30, 20, 1)  # sticks out of the bottom
            results.append(grown)
            for k, res in enumerate(results):
                with self.subTest(joint=i, result=k):
                    self.assertEqual(panda._sane(res, u, measured), old_sane(res, u))
                    self.assertEqual(panda._sane(res, u), old_sane(res, u))


if __name__ == "__main__":
    unittest.main(verbosity=2)
