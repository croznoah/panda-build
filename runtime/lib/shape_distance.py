"""Exact distances between B-rep shapes, without OpenCascade's slow containment pass.

Shape.distance_to (BRepExtrema_DistShapeShape) reports 0 when a vertex of one shape
lies inside the other and that other is a solid, and otherwise the gap between
their surfaces. To find out, it classifies every vertex of the one against the
other; against a large spline face each classification takes a quarter of a
second, so one clearance check took 30 s.

This measures between the shapes' faces (the same pairs, so the same value) and
classifies only when that gap is above zero: one vertex of each connected piece,
since a piece that stays clear of the solid's surface is wholly inside or wholly
outside it. OpenCascade classifies with a 1e-3 mm tolerance; below twice that a
vertex can sit on the surface while another is inside, so close gaps classify
every vertex, as OpenCascade does. scripts/test_shape_distance.py holds the result
to Shape.distance_to.
"""

import numpy as np

CLASSIFY_TOL = 1e-3  # BRepExtrema_DistShapeShape's tolerance for "vertex inside the solid"


def _shape(x):
    x = getattr(x, "part", x)
    if hasattr(x, "wrapped"):
        return x
    from build123d import Vector, Vertex

    v = Vector(x)
    return Vertex(v.X, v.Y, v.Z)


def _faces(shape):
    """The shape's faces as one compound, when they carry all of its edges and
    vertices (a solid, shell or face). Otherwise the shape itself."""
    from build123d import Compound

    faces = shape.faces()
    if not faces:
        return shape.wrapped
    compound = Compound(list(faces))
    if len(compound.edges()) != len(shape.edges()) or len(compound.vertices()) != len(shape.vertices()):
        return shape.wrapped  # free edges or vertices: measure the shape as it is
    return compound.wrapped


def _box(shape, grow):
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib

    box = Bnd_Box()
    BRepBndLib.Add_s(shape.wrapped, box, False)
    if box.IsVoid():
        return np.array([-np.inf] * 3), np.array([np.inf] * 3)
    lo, hi = box.CornerMin(), box.CornerMax()
    return np.array([lo.X(), lo.Y(), lo.Z()]) - grow, np.array([hi.X(), hi.Y(), hi.Z()]) + grow


def _pieces(shape):
    """One vertex of each piece of shape whose vertices are joined by edges."""
    parent = {}

    def root(v):
        while parent[v] != v:
            parent[v] = parent[parent[v]]
            v = parent[v]
        return v

    for v in shape.vertices():
        parent.setdefault(v, v)
    for e in shape.edges():
        ends = e.vertices()
        for v in ends:
            parent.setdefault(v, v)
        for v in ends[1:]:
            parent[root(v)] = root(ends[0])
    seen, out = set(), []
    for v in parent:
        r = root(v)
        if r not in seen:
            seen.add(r)
            out.append(v)
    return out


def _holds(solid, other, every):
    """True when a vertex of other lies inside solid (OpenCascade's test): every
    vertex when every, else one per connected piece."""
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    from OCP.TopAbs import TopAbs_IN

    lo, hi = _box(solid, CLASSIFY_TOL)
    points = [(v.X, v.Y, v.Z) for v in (other.vertices() if every else _pieces(other))]
    points = [p for p in points if np.all(lo <= p) and np.all(np.asarray(p) <= hi)]
    if not points:
        return False
    classifier = BRepClass3d_SolidClassifier(solid.wrapped)
    for p in points:
        classifier.Perform(gp_Pnt(*p), CLASSIFY_TOL)
        if classifier.State() == TopAbs_IN:
            return True
    return False


def distance(a, b):
    """Minimum distance between two shapes (or a shape and a point), mm: the value
    Shape.distance_to gives."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.TopAbs import TopAbs_COMPSOLID, TopAbs_SOLID

    a, b = _shape(a), _shape(b)
    d = BRepExtrema_DistShapeShape()
    d.LoadS1(_faces(a))
    d.LoadS2(_faces(b))
    d.Perform()
    if not d.IsDone():
        raise RuntimeError("OpenCascade could not measure the distance")
    gap = d.Value()
    if gap > 0:
        for solid, other in ((a, b), (b, a)):
            if solid.wrapped.ShapeType() in (TopAbs_SOLID, TopAbs_COMPSOLID) and _holds(solid, other, gap <= 2 * CLASSIFY_TOL):
                return 0.0
    return gap


def _cost(face):
    """Roughly how long measuring to face takes: spline faces by their control
    points (one with 1555 x 76 took a quarter second a point), the rest 1."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_BezierSurface, GeomAbs_BSplineSurface

    s = BRepAdaptor_Surface(face.wrapped)
    if s.GetType() == GeomAbs_BSplineSurface:
        g = s.BSpline()
        return g.NbUPoles() * g.NbVPoles()
    if s.GetType() == GeomAbs_BezierSurface:
        g = s.Bezier()
        return g.NbUPoles() * g.NbVPoles()
    return 1


class Surface:
    """A shape's faces, for asking many times whether points lie on (within tol of)
    them. Unlike distance(), a point deep inside a solid is not near its surface.
    Each face's bounding box, grown by tol, holds every point that close to the
    face, so only the faces whose box holds the point are measured, the quickest
    first. cost (the faces' summed _cost) says which of two surfaces to ask first
    when a point must be near both."""

    def __init__(self, shape, tol):
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib

        self.tol = tol
        faces = _shape(shape).faces()
        costs = [_cost(f) for f in faces]
        order = sorted(range(len(faces)), key=lambda i: costs[i])
        self.faces = [faces[i] for i in order]
        self.cost = sum(costs)
        boxes = []
        for f in self.faces:
            box = Bnd_Box()
            BRepBndLib.Add_s(f.wrapped, box, False)
            if box.IsVoid():  # no box to go by: always measure this face
                boxes.append((-np.inf,) * 3 + (np.inf,) * 3)
                continue
            lo, hi = box.CornerMin(), box.CornerMax()
            boxes.append((lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z()))
        self.boxes = np.array(boxes, float).reshape(-1, 6)

    def near(self, point):
        """True when point is within tol of the surface."""
        from OCP.BRepExtrema import BRepExtrema_DistShapeShape
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCP.gp import gp_Pnt

        p = np.asarray(point, float)
        inside = np.all((self.boxes[:, :3] - self.tol <= p) & (p <= self.boxes[:, 3:] + self.tol), axis=1)
        if not inside.any():
            return False
        vertex = BRepBuilderAPI_MakeVertex(gp_Pnt(*p)).Vertex()
        for i in np.flatnonzero(inside):
            d = BRepExtrema_DistShapeShape()
            d.LoadS1(self.faces[i].wrapped)
            d.LoadS2(vertex)
            d.Perform()
            if d.IsDone() and d.Value() < self.tol:
                return True
        return False
