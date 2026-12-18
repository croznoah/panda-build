"""Volumes and centres of mass that are right on spline shapes.

build123d's Shape.volume calls BRepGProp.VolumeProperties, which uses a fixed number
of sample points per face. That is exact enough for planes, cylinders and the like,
but a plain extrusion of a lobed spline came out 4 % too big. The same call given a
tolerance is worse (53 % too small on that shape). The Gauss-Kronrod version samples
until each result settles: within 0.003 % on every shape in
scripts/test_exact_volume.py, and no slower over the saved designs' parts.

Importing this module makes Shape.volume use it, so a model's own checks and prints
agree with what Panda reports.

The Gauss-Kronrod pass takes seconds on a filleted part, and one model.py run asks
for the same part's volume a dozen times (export, copy detection, mass, checks). So
each answer is kept, keyed by the shape's full B-rep text: in memory for this
process, and in the design's .cache/volume for later runs. Any change to the
geometry or its placement changes the text, so a kept answer is never stale.
"""

import hashlib
import io
import json
import math
import os
import re
from collections import OrderedDict

from build123d import Shape

TOLERANCE = 1e-4  # relative; 1e-5 is 4x slower on a big spline face and reads the same to 0.001 cm3
CACHE_VERSION = 1  # bump when what _compute returns changes

_fixed_samples = Shape.compute_volume
_kept = OrderedDict()  # digest -> (mass, centre or None), most recent last
_KEEP = 256


class _Props:
    """What callers read from GProp_GProps, for an answer that was kept."""

    def __init__(self, mass, centre):
        self._mass, self._centre = mass, centre

    def Mass(self):
        return self._mass

    def CentreOfMass(self):
        from OCP.gp import gp_Pnt

        return gp_Pnt(*self._centre)


def _digest(wrapped, center):
    """The shape's B-rep text (geometry and placement, no triangles), hashed."""
    from OCP.BRepTools import BRepTools
    from OCP.TopTools import TopTools_FormatVersion

    buf = io.BytesIO()
    BRepTools.Write_s(wrapped, buf, False, False, TopTools_FormatVersion.TopTools_FormatVersion_VERSION_1)
    # Status flags (checked, modified) change as OCC works on a shape; the geometry does not.
    text = re.sub(rb"(?m)^[01]{7}\r?\n", b"", buf.getvalue())
    head = f"{CACHE_VERSION} {TOLERANCE} {int(wrapped.Orientation())} {bool(center)}\0".encode()
    return hashlib.sha1(head + text).hexdigest()


def _cache_file(digest):
    """Where a kept answer lives on disk: only inside a design that has a cache already."""
    cache = os.environ.get("PANDA_CACHE") or ".cache"
    return os.path.join(cache, "volume", digest + ".json") if os.path.isdir(cache) else None


def _compute(wrapped, center):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    props = GProp_GProps()
    # The centre is only computed when asked for (CGFlag); without it CentreOfMass() is wrong.
    error = BRepGProp.VolumePropertiesGK_s(wrapped, props, TOLERANCE, False, False, center)
    return props if error >= 0 and math.isfinite(props.Mass()) else None


def _measure(wrapped, center):
    try:
        digest = _digest(wrapped, center)
    except Exception:
        return _compute(wrapped, center)
    if digest in _kept:
        _kept.move_to_end(digest)
        mass, centre = _kept[digest]
        return None if mass is None else _Props(mass, centre)
    path = _cache_file(digest)
    if path and os.path.exists(path):
        try:
            with open(path) as f:
                saved = json.load(f)
            mass, centre = saved["mass"], saved["centre"]
            if (mass is None or math.isfinite(mass)) and (not center or mass is None or len(centre) == 3):
                _keep(digest, mass, centre)
                os.utime(path)  # so cache pruning sees it in use
                return None if mass is None else _Props(mass, centre)
        except Exception:
            pass
    props = _compute(wrapped, center)
    mass = props.Mass() if props is not None else None
    centre = None
    if props is not None and center:
        c = props.CentreOfMass()
        centre = [c.X(), c.Y(), c.Z()]
    _keep(digest, mass, centre)
    if path:
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = f"{path}.{os.getpid()}.tmp"
            with open(tmp, "w") as f:
                json.dump({"mass": mass, "centre": centre}, f)
            os.replace(tmp, path)
        except OSError:
            pass
    return props


def _keep(digest, mass, centre):
    _kept[digest] = (mass, centre)
    while len(_kept) > _KEEP:
        _kept.popitem(last=False)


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
