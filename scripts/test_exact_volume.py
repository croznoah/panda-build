"""Volumes and centres of mass against shapes whose answers are known. Run with
runtime/py/bin/python scripts/test_exact_volume.py."""

from pathlib import Path
import contextlib
import io
import math
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/lib"))
from build123d import Box, Circle, Compound, GeomType, Line, Pos, RectangleRounded, Rot, Solid, Sphere, Spline, Torus, extrude, make_face
from OCP.BRep import BRep_Tool
from OCP.gp import gp_Pnt, gp_Vec
import calcs
import exact_volume
import panda

X, W = np.polynomial.legendre.leggauss(5)


def curve_moments(curve):
    """Area, and first moments in x and y, inside a closed cubic spline in an XY
    plane: exact, as each span's integrand is a polynomial Gauss points integrate."""
    lo, hi = curve.FirstParameter(), curve.LastParameter()
    knots = [k for k in (curve.Knot(i) for i in range(1, curve.NbKnots() + 1)) if lo - 1e-12 <= k <= hi + 1e-12]
    out = np.zeros(3)
    for a, b in zip(knots, knots[1:]):
        for x, w in zip(X, W):
            p, d = gp_Pnt(), gp_Vec()
            curve.D1((a + b) / 2 + x * (b - a) / 2, p, d)
            out += w * (b - a) / 2 * np.array([(p.X() * d.Y() - p.Y() * d.X()) / 2, p.X() ** 2 * d.Y() / 2, -p.Y() ** 2 * d.X() / 2])
    return out * np.sign(out[0])


def lobes(r=6, depth=1.5, n=5):
    a = np.linspace(0, 2 * np.pi, 40, endpoint=False)
    return Spline(*[((r + depth * np.cos(n * t)) * np.cos(t) + 2, (r + depth * np.cos(n * t)) * np.sin(t)) for t in a], periodic=True)


def morph(profiles):
    """A 60 mm sweep_morph along +Z with its true volume and centre height."""
    with contextlib.redirect_stdout(io.StringIO()):
        s = panda.sweep_morph(Line((0, 0, 0), (0, 0, 60)), profiles)
    g = BRep_Tool.Surface_s(next(f for f in s.faces() if f.geom_type == GeomType.BSPLINE).wrapped)
    knots = [g.VKnot(i) for i in range(1, g.NbVKnots() + 1)]
    v = z = 0
    for a, b in zip(knots, knots[1:]):
        for x, w in zip(X, W):
            t = (a + b) / 2 + x * (b - a) / 2
            slab = w * (b - a) / 2 * 60 * curve_moments(g.VIso(t))[0]
            v, z = v + slab, z + slab * 60 * t
    return s, v, (0, 0, z / v)


def known():
    outline = lobes()
    area, mx, my = curve_moments(BRep_Tool.Curve_s(outline.edges()[0].wrapped, 0.0, 1.0))
    square, thin = RectangleRounded(12, 12, 1), RectangleRounded(24, 3, 0.5)
    return {
        "box": (Box(20, 12, 8), 1920, (0, 0, 0)),
        "sphere": (Sphere(5), 4 / 3 * math.pi * 125, (0, 0, 0)),
        "torus": (Torus(6, 1.5), 2 * math.pi**2 * 6 * 2.25, (0, 0, 0)),
        "lobed extrusion": (extrude(make_face(outline), 10), area * 10, (mx / area, my / area, 5)),  # was 4 % high
        "one profile": morph([(0, RectangleRounded(10, 6, 2))]),
        "circle to square": morph([(0, Circle(6)), (0.3, Circle(6)), (0.7, square), (1, square)]),
        "circle to blade": morph([(0, Circle(5)), (0.3, Circle(5)), (0.7, thin), (1, thin)]),  # was 1.2 % high
    }


class VolumeTests(unittest.TestCase):
    def test_known_volumes(self):
        for name, (shape, volume, _) in known().items():
            for where, s in (("in place", shape), ("moved", Pos(1000, 2000, 500) * Rot(20, 30, 40) * shape)):
                with self.subTest(name, where=where):
                    self.assertLess(abs(s.volume / volume - 1), 5e-5)

    def test_centre_of_mass(self):
        for name, (shape, _, center) in known().items():
            with self.subTest(name):
                np.testing.assert_allclose(exact_volume.center_of_mass(shape), center, atol=5e-3)

    def test_reported_mass(self):
        shape, volume, center = known()["lobed extrusion"]
        with contextlib.redirect_stdout(io.StringIO()):
            m = calcs.mass_properties(shape, "PLA")
        from standards import material
        self.assertAlmostEqual(m["volume_cm3"], volume / 1000, delta=1e-3)
        self.assertAlmostEqual(m["mass_g"], volume / 1000 * material("PLA").density, delta=0.051)
        np.testing.assert_allclose(m["center_of_mass"], center, atol=0.011)

    def test_odd_shapes_behave_as_before(self):
        one = Box(2, 3, 4).solids()[0]
        self.assertAlmostEqual(Solid(one.wrapped.Reversed()).volume, -24)  # sign says inside out
        self.assertAlmostEqual(Compound([Box(2, 2, 2), Pos(5, 0, 0) * Box(2, 2, 2)]).volume, 16)
        self.assertAlmostEqual((Box(6, 6, 6) - Box(2, 2, 2)).volume, 208)
        self.assertEqual(Box(2, 2, 2).faces()[0].volume, 0)
        self.assertEqual(Box(2, 2, 2).edges()[0].volume, 0)


class KeptAnswerTests(unittest.TestCase):
    """Answers are kept by B-rep text: the same shape is measured once, and any
    change to it (moved, turned inside out, reshaped) is measured afresh."""

    def setUp(self):
        exact_volume._kept.clear()

    def test_kept_answers_match_fresh_ones(self):
        shape, volume, center = known()["lobed extrusion"]
        moved = Pos(30, -4, 7) * shape
        for s, c in ((shape, center), (moved, np.add(center, (30, -4, 7))), (shape, center)):
            fresh = exact_volume._compute(s.wrapped, True)
            self.assertEqual(s.volume, fresh.Mass())
            np.testing.assert_allclose(exact_volume.center_of_mass(s), c, atol=5e-3)
        flipped = Solid(shape.solids()[0].wrapped.Reversed())
        self.assertAlmostEqual(flipped.volume, -volume, delta=volume * 5e-5)
        self.assertAlmostEqual(shape.volume, volume, delta=volume * 5e-5)

    def test_reused_from_disk_in_a_design_cache(self):
        import os
        import tempfile

        shape = Box(4, 5, 6) - Pos(1, 1, 1) * Sphere(1.5)
        with tempfile.TemporaryDirectory() as cache:
            os.environ["PANDA_CACHE"] = cache
            try:
                first = shape.volume
                self.assertEqual(len(os.listdir(os.path.join(cache, "volume"))), 1)
                exact_volume._kept.clear()
                calls = []
                real = exact_volume._compute
                exact_volume._compute = lambda *a: calls.append(a) or real(*a)
                try:
                    self.assertEqual(shape.volume, first)
                finally:
                    exact_volume._compute = real
                self.assertEqual(calls, [])
            finally:
                del os.environ["PANDA_CACHE"]


if __name__ == "__main__":
    unittest.main(verbosity=2)
