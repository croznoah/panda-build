"""Volumes and centres of mass that are right on spline shapes.

build123d's Shape.volume calls BRepGProp.VolumeProperties, which uses a fixed number
of sample points per face. That is exact enough for planes, cylinders and the like,
but a plain extrusion of a lobed spline came out 4 % too big. The same call given a
tolerance is worse (53 % too small on that shape). The Gauss-Kronrod version samples
until each result settles: within 0.003 % on every shape in
scripts/test_exact_volume.py, and no slower over the saved designs' parts.

Importing this module makes Shape.volume use it, so a model's own checks and prints
agree with what Panda reports.
"""

import math

from build123d import Shape

TOLERANCE = 1e-4  # relative; 1e-5 is 4x slower on a big spline face and reads the same to 0.001 cm3

_fixed_samples = Shape.compute_volume


def _measure(wrapped, center):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    # The centre is only computed when asked for (CGFlag); without it CentreOfMass() is wrong.
    error = BRepGProp.VolumePropertiesGK_s(wrapped, props, TOLERANCE, False, False, center)
    return props if error >= 0 and math.isfinite(props.Mass()) else None


def compute_volume(self):
    """Volume in mm3 (Shape.compute_volume, replaced on import)."""
    from OCP.TopAbs import TopAbs_COMPOUND, TopAbs_COMPSOLID, TopAbs_SOLID

    if self and self.wrapped.ShapeType() in (TopAbs_SOLID, TopAbs_COMPOUND, TopAbs_COMPSOLID):
        props = _measure(self.wrapped, False)
        if props is not None:
            return props.Mass()
    return _fixed_samples(self)


def center_of_mass(shape):
    """Centre of mass (x, y, z) in mm of a solid or compound."""
    props = _measure(shape.wrapped, True)
    if props is None:
        from build123d import CenterOf

        c = shape.center(CenterOf.MASS)
        return c.X, c.Y, c.Z
    c = props.CentreOfMass()
    return c.X(), c.Y(), c.Z()


def fixed_sample_volume(shape):
    """The volume as Panda reported it before this module, for matching saved revisions."""
    return sum(_fixed_samples(s) for s in shape.solids())


if getattr(Shape.compute_volume, "__module__", "") != __name__:
    Shape.compute_volume = compute_volume
