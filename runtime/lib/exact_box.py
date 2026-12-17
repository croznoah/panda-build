"""Exact bounding boxes, without OpenCascade's numerical search on round faces.

Shape.bounding_box (BRepBndLib.AddOptimal) boxes a shape face by face. Planes,
cylinders and cones go by their edges and take microseconds, but every sphere and
torus patch, so nearly every fillet, is searched numerically for its extremes: up
to 10 ms a face, and a fifth of the time of a cold build. Those extremes have a
closed form. They are the points whose normal is parallel to an axis (where they
lie on the face) and the face's edges, which OpenCascade boxes quickly.

A spline face has no closed form, but it lies within the box of its poles, which
takes microseconds. Where that is inside the box of the other faces, the face cannot
change the result and is not searched at all.

Boxes are kept per face. Most faces pass unchanged from one operation to the next,
so a box after a fillet or a cut measures only the faces that are new.
scripts/test_exact_box.py holds the result to AddOptimal within 2e-7 mm, the
tolerance of OpenCascade's own search. (That search now and then stops 0.01-0.03 mm
short on a round patch; this does not.)

Importing this module makes Shape.bounding_box use it.
"""

import math
from collections import OrderedDict

from build123d import BoundBox, Shape

KEEP = 4096  # faces remembered; each one holds on to its geometry
_TURN = 2 * math.pi
_boxes = OrderedDict()  # (shape hash, n) -> (TopoDS shape, box or None)

_search = Shape.bounding_box


def _optimal(shape, boxes):
    """Append OpenCascade's box of shape (lo x, y, z, hi x, y, z), unless it is empty."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    b = Bnd_Box()
    # The mesh is ignored: a box from triangles is only as good as the mesh.
    BRepBndLib.AddOptimal_s(shape, b, False, False)
    if not b.IsVoid():
        boxes.append((b.GetXMin(), b.GetYMin(), b.GetZMin(), b.GetXMax(), b.GetYMax(), b.GetZMax()))


def _extremes(face, surface, torus):
    """The points of a sphere or torus face, away from its edges, where the surface
    turns back along X, Y or Z."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt2d
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON

    position = (surface.Torus() if torus else surface.Sphere()).Position()
    frame = (position.XDirection(), position.YDirection(), position.Direction())
    u_min, _, v_min, _ = BRepTools.UVBounds_s(face)
    for axis in ("X", "Y", "Z"):
        x, y, z = (getattr(d, axis)() for d in frame)
        h, around = math.hypot(x, y), math.atan2(y, x)
        # The normal at (u, v) is cos v (cos u, sin u, 0) + sin v (0, 0, 1) in the frame.
        # It is parallel to the axis on the side facing it and on the opposite side; on a
        # sphere the second v of each pair is past the pole and repeats the other side.
        for u, c in ((around, h), (around + math.pi, -h)):
            for v in (math.atan2(z, c), math.atan2(-z, -c)):
                if not torus and abs(v) > math.pi / 2 + 1e-9:
                    continue
                # Faces may start anywhere on a periodic surface: use the turn this one is on.
                u = u_min + (u - u_min) % _TURN
                if torus:
                    v = v_min + (v - v_min) % _TURN
                if BRepClass_FaceClassifier(face, gp_Pnt2d(u, v), 1e-9).State() in (TopAbs_IN, TopAbs_ON):
                    yield surface.Value(u, v)


def _hull(face):
    """A box that surely holds a spline face (its poles'), or None for another face."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_BSplineSurface

    s = BRepAdaptor_Surface(face, False)
    if s.GetType() != GeomAbs_BSplineSurface:
        return None
    # Past the ends of the knots OpenCascade samples the surface instead.
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    if u0 < s.FirstUParameter() or u1 > s.LastUParameter() or v0 < s.FirstVParameter() or v1 > s.LastVParameter():
        return None
    b = Bnd_Box()
    BRepBndLib.Add_s(face, b, False)
    if b.IsVoid():
        return None
    return b.GetXMin(), b.GetYMin(), b.GetZMin(), b.GetXMax(), b.GetYMax(), b.GetZMax()


def _within(box, outer):
    return all(a >= b for a, b in zip(box[:3], outer[:3])) and all(a <= b for a, b in zip(box[3:], outer[3:]))


def _face_box(face):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Sphere, GeomAbs_Torus
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer

    boxes = []
    surface = BRepAdaptor_Surface(face, False)
    kind = surface.GetType()
    if kind not in (GeomAbs_Sphere, GeomAbs_Torus):
        _optimal(face, boxes)
        return _union(boxes)
    edges = TopExp_Explorer(face, TopAbs_EDGE)
    while edges.More():
        _optimal(edges.Current(), boxes)
        edges.Next()
    if not boxes:  # a face without edges: nothing to bound it but the search
        _optimal(face, boxes)
        return _union(boxes)
    for p in _extremes(face, surface, kind == GeomAbs_Torus):
        boxes.append((p.X(), p.Y(), p.Z()) * 2)
    return _union(boxes)


def _union(boxes):
    if not boxes:
        return None
    columns = list(zip(*boxes))
    return tuple(min(c) for c in columns[:3]) + tuple(max(c) for c in columns[3:])


def _find(shape):
    """The key shape is remembered under, or the next free one."""
    key, n = hash(shape), 0
    while (key, n) in _boxes and not _boxes[key, n][0].IsSame(shape):
        n += 1
    return key, n


def _kept(shape, measure):
    """measure(shape), remembered for this face, edge or vertex at this place."""
    key = _find(shape)
    if key in _boxes:
        _boxes.move_to_end(key)
        return _boxes[key][1]
    box = measure(shape)
    _boxes[key] = (shape, box)
    if len(_boxes) > KEEP:
        _boxes.popitem(last=False)
    return box


def _free_box(shape):
    boxes = []
    _optimal(shape, boxes)
    return _union(boxes)


def extents(wrapped):
    """(x min, y min, z min, x max, y max, z max) of a TopoDS shape, or None when it is empty."""
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHAPE, TopAbs_VERTEX
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    boxes, splines = [], []
    # As OpenCascade does: the faces, then edges in no face, then vertices on no edge.
    for kind, inside in ((TopAbs_FACE, TopAbs_SHAPE), (TopAbs_EDGE, TopAbs_FACE), (TopAbs_VERTEX, TopAbs_EDGE)):
        found = TopExp_Explorer(wrapped, kind, inside)
        while found.More():
            item = found.Current()
            found.Next()
            if kind != TopAbs_FACE:
                boxes.append(_kept(item, _free_box))
                continue
            face = TopoDS.Face(item)
            hull = None if _find(face) in _boxes else _hull(face)
            if hull is None:
                boxes.append(_kept(face, _face_box))
            else:
                splines.append((face, hull))
    total = _union([b for b in boxes if b is not None])
    for face, hull in splines:
        if total is None or not _within(hull, total):
            box = _kept(face, _face_box)
            if box is not None:
                total = box if total is None else _union([total, box])
    return total


def inside(wrapped, box, slack=0.0):
    """True when a TopoDS shape lies within box (six numbers, as extents gives), give
    or take slack. Quicker than extents: a spline face is searched only if it is close."""
    from OCP.TopAbs import TopAbs_FACE

    outer = tuple(v - slack for v in box[:3]) + tuple(v + slack for v in box[3:])
    if wrapped.ShapeType() == TopAbs_FACE:
        from OCP.TopoDS import TopoDS

        hull = _hull(TopoDS.Face(wrapped))
        if hull is not None and _within(hull, outer):
            return True
    own = extents(wrapped)
    return own is None or _within(own, outer)


def bounding_box(self, tolerance=None, optimal=True):
    """Shape.bounding_box, replaced on import. Like the original it drops the shape's
    mesh, so an export after it meshes afresh."""
    if not optimal or not self:
        return _search(self, tolerance, optimal)
    from OCP.Bnd import Bnd_Box
    from OCP.BRepTools import BRepTools

    BRepTools.Clean_s(self.wrapped)
    box = extents(self.wrapped)
    if box is None or not all(map(math.isfinite, box)):
        return _search(self, tolerance, optimal)
    b = Bnd_Box()
    b.Update(*box)
    return BoundBox(b)


if getattr(Shape.bounding_box, "__module__", "") != __name__:
    Shape.bounding_box = bounding_box
