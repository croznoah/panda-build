"""sweep_morph against the shape it is meant to make. Run with runtime/py/bin/python scripts/test_sweep_morph.py."""

from pathlib import Path
import contextlib
import io
import sys
import unittest

import numpy as np
from scipy.spatial import cKDTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime/lib"))
from build123d import Circle, Ellipse, FilletPolyline, GeomType, Line, RectangleRounded, Shell, Spline
from OCP.BRep import BRep_Tool
import panda

LINE = Line((0, 0, 0), (0, 0, 60))
SQUARE = RectangleRounded(12, 12, 1)


def rod(z, x1, x2):
    """A round rod that bends and flattens into a tab."""
    path = FilletPolyline((-8.95, 0, z), (x1, 0, z), (x2, 0, 2.54), (89.66, 0, 2.54), radius=10.5)
    L = path.length
    tab = RectangleRounded(13.97, 5.08, 1.3)
    return path, [(0, Circle(4.585)), (41 / L, Circle(4.585)), (59.5 / L, RectangleRounded(12.2, 8.6, 3.8)), (74.5 / L, tab), (1, tab)]


CASES = {
    "gate latch striker": rod(20.82, 27.62, 53.32),
    "loft that missed its sections": rod(22.8, 30, 50),  # OpenCascade's loft was 0.83 mm off here
    "circle to square": (LINE, [(0, Circle(6)), (0.3, Circle(6)), (0.7, SQUARE), (1, SQUARE)]),
    "key beside a regular section": (LINE, [(0, Circle(6)), (0.3 + 1e-9, Circle(6)), (0.7, SQUARE), (1, SQUARE)]),
    "curved ellipses": (Spline((0, 0, 0), (20, 0, 10), (40, 10, 0)), [(0, Ellipse(6, 3)), (0.5, Circle(4)), (1, Ellipse(3, 5))]),
    "one profile": (LINE, [(0, RectangleRounded(10, 6, 2))]),
    "keys inside the ends": (LINE, [(0.2, Circle(4)), (0.8, Ellipse(6, 4))]),
    "short path": (Line((0, 0, 0), (0, 0, 2)), [(0, Circle(4)), (1, Circle(5))]),
}


def build(path, profiles):
    with contextlib.redirect_stdout(io.StringIO()):
        return panda.sweep_morph(path, profiles)


def ideal(path, profiles, along=1000, around=512):
    """Points and normals of the exact morph."""
    rings = [(t, panda._ring(p, around)) for t, p in profiles]
    grid = np.empty((along, around, 3))
    for j, t in enumerate(np.linspace(0, 1, along)):
        pts = rings[0][1] if t <= rings[0][0] else rings[-1][1]
        for (ta, a), (tb, b) in zip(rings, rings[1:]):
            if ta <= t <= tb:
                s = (t - ta) / (tb - ta)
                w = s * s * s * (s * (6 * s - 15) + 10)
                pts = (1 - w) * a + w * b
                break
        o, x, y = (np.array(tuple(v)) for v in panda._frame(path, t, (0, 0, 1)))
        grid[j] = o + pts[:, :1] * x + pts[:, 1:] * y
    n = np.cross(np.gradient(grid, axis=0), np.roll(grid, -1, 1) - np.roll(grid, 1, 1))
    n /= np.linalg.norm(n, axis=2, keepdims=True) + 1e-30
    return grid.reshape(-1, 3), n.reshape(-1, 3)


def side(solid):
    return BRep_Tool.Surface_s(next(f for f in solid.faces() if f.geom_type == GeomType.BSPLINE).wrapped)


def sample(surface, around, along):
    u0, u1, v0, v1 = surface.Bounds()
    return np.array([(p.X(), p.Y(), p.Z()) for v in np.linspace(v0, v1, along)
                     for u in np.linspace(u0, u1, around, endpoint=False) for p in [surface.Value(u, v)]])


class SweepMorphTests(unittest.TestCase):
    def test_follows_the_ideal_shape(self):
        for name, (path, profiles) in CASES.items():
            with self.subTest(name):
                points, normals = ideal(path, profiles)
                q = sample(side(build(path, profiles)), 96, 401)
                _, i = cKDTree(points).query(q)
                off = np.abs(((q - points[i]) * normals[i]).sum(axis=1))
                self.assertLess(off.max(), 0.03)

    def test_solid_is_sound_and_compact(self):
        for name, (path, profiles) in CASES.items():
            with self.subTest(name):
                s = build(path, profiles)
                self.assertTrue(s.is_valid)
                self.assertGreater(s.volume, 0)
                self.assertEqual(len(s.faces()), 3)
                # Sections share their knots: no pile-up around the outline.
                self.assertEqual(side(s).NbUPoles(), 67)
                self.assertTrue(s.is_inside(path @ 0.5))

    def test_distance_to_it_is_right(self):
        for name in ("gate latch striker", "loft that missed its sections"):
            s = build(*CASES[name])
            shell = Shell(s.faces())
            for p in sample(side(s), 5, 11):
                with self.subTest(name, point=tuple(p)):
                    self.assertLess(shell.distance_to(tuple(p)), 1e-5)


if __name__ == "__main__":
    unittest.main(verbosity=2)
