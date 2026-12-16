"""Tested features for detailed parts, so models reuse working code instead of
re-deriving it. Every function returns a build123d solid in millimetres.

    from features import *

    rod = threaded_rod("M8", 30)                    # printable external thread
    body -= thread_cutter("M8", 12)                 # matching internal thread
    body -= screw_hole("M4", 10, head="countersunk")  # clearance hole + head recess
    body -= nut_trap("M3", 3)                       # hex pocket for a nut
    boss, hole = insert_boss("M3", 8)               # heat-set insert boss
    clip = snap_hook(length=14, thickness=1.6, width=8, undercut=1.0)
    grip = knurl(30, 12)                            # straight-knurled cylinder
    lid = emboss_text(lid, "OPEN", at=(0, 0, 3))    # raised (or cut=True) text
    gear = spur_gear(module=1.5, teeth=20, thickness=8, bore=5)

Reference hardware for assemblies (simplified, no threads):
    screw("M4", 16, head="socket"), nut("M4"), washer("M4"), bearing_body("608")

Placement: tools and features are made at the origin, pointing along +Z (holes go
down from z=0 into the part, rods and bosses go up from z=0). Move them with
Pos(...) / Rot(...) or Location. Printed fits: clearances default to values that
work on a 0.4 mm nozzle; pass clearance= to tune.
"""
import math

from build123d import (
    Align, Axis, Box, Cone, Cylinder, Face, Helix, Location, Plane, Polyline, Pos,
    RegularPolygon, Solid, Text, Vector, Wire, extrude, make_face, sweep,
)

import standards


def _fuzzy(kind, a, b, tol=1e-4):
    """A boolean with a fuzzy tolerance: helical thread faces defeat OCC's exact
    booleans (an invalid solid), while a 0.1 micron tolerance makes them reliable."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse

    op = {"fuse": BRepAlgoAPI_Fuse, "cut": BRepAlgoAPI_Cut, "common": BRepAlgoAPI_Common}[kind]()
    op.SetFuzzyValue(tol)
    out = a._bool_op((a,), (b,), op)
    solids = out.solids()
    return solids[0] if len(solids) == 1 else out


def _spec(spec):
    return standards.metric(spec) if not hasattr(spec, "pitch") else spec


# ---------------------------------------------------------------------------
# Threads
# ---------------------------------------------------------------------------

def _thread_ridge(major_r, pitch, length, depth, overlap=0.1):
    """A helical ISO-profile ridge (60 degree flanks, flat crest p/8, root 3p/4)
    from radius major_r - depth to major_r, running past both ends by one pitch."""
    root_r = major_r - depth - overlap
    crest = pitch / 8
    root = 0.75 * pitch
    # Profile in the XZ plane at the start of the helix (x radial, z axial).
    pts = [
        (root_r, -root / 2), (major_r - depth, -root / 2), (major_r, -crest / 2),
        (major_r, crest / 2), (major_r - depth, root / 2), (root_r, root / 2),
    ]
    start = -pitch
    profile = make_face(Polyline(*[(x, 0, z + start) for x, z in pts], close=True))
    path = Helix(pitch, length + 2 * pitch, root_r, center=(0, 0, start))
    return sweep(profile, path=path, is_frenet=True)


def _clip(solid, radius, length, chamfer):
    """Trim a threaded solid to z 0..length, with 45 degree lead-in chamfers."""
    keep = Pos(0, 0, length / 2) * Cylinder(radius + 1, length)
    out = _fuzzy("common", solid, keep)
    if chamfer > 0:
        top = Pos(0, 0, length - chamfer) * Cone(radius + 1, radius - chamfer, chamfer + 1, align=(Align.CENTER, Align.CENTER, Align.MIN))
        bottom = Pos(0, 0, chamfer) * Cone(radius + 1, radius - chamfer, chamfer + 1, align=(Align.CENTER, Align.CENTER, Align.MIN)).rotate(Axis.X, 180)
        # Each cone keeps everything inside the 45 degree line near its end.
        out = _fuzzy("common", out, Pos(0, 0, length / 2) * Cylinder(radius + 1, length - 2 * chamfer) + top + bottom)
    return out


def threaded_rod(spec, length, clearance=0.1, chamfer=None):
    """External thread (a bolt's shank, a bottle neck): solid from z=0 to length.
    spec: "M8", "M10x1" or a standards.metric() result. clearance (mm, on the
    diameter) shrinks it for a printed fit; use 0 for a model of a real bolt."""
    t = _spec(spec)
    p = t.pitch
    depth = 5 * 0.8660254 * p / 8
    major_r = t.d / 2 - clearance / 2
    core = Pos(0, 0, length / 2) * Cylinder(major_r - depth, length)
    ridge = _thread_ridge(major_r, p, length, depth)
    chamfer = min(depth, length / 4) if chamfer is None else chamfer
    return _clip(_fuzzy("fuse", core, ridge), major_r, length, chamfer)


def thread_cutter(spec, length, clearance=0.25, chamfer=None):
    """Tool for an internal thread (a nut, a threaded cap): subtract it from the
    body. Goes from z=0 down to -length. clearance (mm, on the diameter) opens it
    up so a printed or real screw turns freely; 0.2-0.3 suits FDM."""
    t = _spec(spec)
    p = t.pitch
    depth = 5 * 0.8660254 * p / 8
    major_r = t.d / 2 + clearance / 2
    core = Pos(0, 0, length / 2) * Cylinder(major_r - depth, length)
    ridge = _thread_ridge(major_r, p, length, depth)
    tool = _clip(_fuzzy("fuse", core, ridge), major_r, length, 0)
    chamfer = depth if chamfer is None else chamfer
    if chamfer > 0:
        # A countersink at the mouth so the thread starts cleanly.
        tool = tool + Pos(0, 0, length - chamfer) * Cone(major_r - depth, major_r + chamfer, chamfer + 0.01, align=(Align.CENTER, Align.CENTER, Align.MIN))
    return tool.moved(Location((0, 0, -length)))


# ---------------------------------------------------------------------------
# Holes for hardware
# ---------------------------------------------------------------------------

def screw_hole(spec, depth, head="socket", fit="normal", printed=True, head_depth=None):
    """Clearance hole for a screw, from z=0 down to -depth, with a recess for its
    head at the top: head="socket" (counterbore, ISO 4762), "countersunk" (90
    degree, ISO 10642) or None. fit: "close", "normal" or "loose" (ISO 273).
    printed adds 0.2 mm because printed holes come out small."""
    t = _spec(spec)
    extra = 0.2 if printed else 0.0
    d = t.clearance[fit] + extra
    tool = Pos(0, 0, -depth / 2) * Cylinder(d / 2, depth)
    if head == "socket":
        cd = t.counterbore["d"] + extra
        ch = head_depth if head_depth is not None else t.counterbore["depth"]
        tool = tool + Pos(0, 0, -ch / 2 + 0.005) * Cylinder(cd / 2, ch + 0.01)
    elif head == "countersunk":
        cd = t.countersink["d"] + extra
        h = (cd - d) / 2  # 90 degrees: as deep as it is wide on each side
        tool = tool + Pos(0, 0, -h) * Cone(d / 2, cd / 2, h + 0.01, align=(Align.CENTER, Align.CENTER, Align.MIN))
    elif head is not None:
        raise ValueError('head must be "socket", "countersunk" or None')
    return tool


def nut_trap(spec, depth, clearance=0.2, slot=0.0, axis_hole=True, through=10.0):
    """Hex pocket for an ISO 4032 nut, from z=0 down to -depth (flats along Y).
    slot > 0 extends it sideways along +X by that length so the nut slides in from
    the side. axis_hole adds the screw's clearance hole below it (through mm)."""
    t = _spec(spec)
    af = t.nut["across_flats"] + clearance
    r = af / 2 / math.cos(math.pi / 6)
    tool = extrude(Plane.XY * RegularPolygon(r, 6, major_radius=True), amount=-depth)
    if slot > 0:
        tool = tool + Pos(slot / 2, 0, -depth / 2) * Box(slot, af, depth)
    if axis_hole:
        d = t.clearance["normal"] + 0.2
        tool = tool + Pos(0, 0, -depth - through / 2 + 0.005) * Cylinder(d / 2, through + 0.01)
    return tool


# Heat-set inserts (common short M2-M6 sizes): hole diameter and insert length.
_INSERTS = {2: (3.2, 3.0), 2.5: (3.6, 4.0), 3: (4.0, 5.7), 4: (5.6, 8.1), 5: (6.4, 9.5), 6: (8.0, 12.7)}


def insert_boss(spec, height, wall=None):
    """A cylindrical boss for a heat-set insert, from z=0 up to height, and the
    hole to subtract: boss, hole = insert_boss("M3", 8). The hole is one insert
    length plus 1 mm deep, from the top of the boss."""
    t = _spec(spec)
    d = int(t.d) if float(t.d).is_integer() else t.d
    if d not in _INSERTS:
        raise ValueError(f"No heat-set insert size for M{d}. Sizes: " + ", ".join(f"M{k}" for k in _INSERTS))
    hole_d, insert_len = _INSERTS[d]
    wall = max(1.6, hole_d * 0.5) if wall is None else wall
    boss = Pos(0, 0, height / 2) * Cylinder(hole_d / 2 + wall, height)
    deep = min(height, insert_len + 1)
    hole = Pos(0, 0, height - deep / 2 + 0.005) * Cylinder(hole_d / 2, deep + 0.01)
    return boss, hole


# ---------------------------------------------------------------------------
# Flexures and grips
# ---------------------------------------------------------------------------

def snap_hook(length, thickness, width, undercut, lead_angle=30, return_angle=90, tip=None):
    """Cantilever snap-fit hook: the beam runs from y=0 (its root, attach it to
    your part there) to y=length, thickness along Z (z=0..thickness), width along
    X. The catch sticks up +Z by undercut at the tip. lead_angle eases it in;
    return_angle 90 holds for good, lower values let it pull out. Size the beam
    with printing.snap_fit()."""
    tip = tip if tip is not None else undercut / math.tan(math.radians(lead_angle)) + thickness * 0.5
    back = 0 if return_angle >= 89.9 else undercut / math.tan(math.radians(return_angle))
    t, u = thickness, undercut
    pts = [
        (0, 0), (length, 0), (length, t), (length - 0.2, t + u * 0.02),
        (length - tip, t + u), (length - tip - back, t), (0, t),
    ]
    # Profile in the YZ plane, extruded along X.
    face = make_face(Polyline(*[(0, y, z) for y, z in pts], close=True))
    return Pos(-width / 2, 0, 0) * extrude(face, amount=width, dir=(1, 0, 0))


def knurl(diameter, height, pitch=1.6, depth=0.5):
    """A cylinder from z=0 to height with straight knurl ridges (V grooves every
    pitch mm around the circumference) for a grippable knob or cap."""
    r = diameter / 2
    n = max(8, round(math.pi * diameter / pitch))
    pts = []
    for i in range(n):
        a0 = 2 * math.pi * i / n
        a1 = 2 * math.pi * (i + 0.5) / n
        pts.append((r * math.cos(a0), r * math.sin(a0)))
        pts.append(((r - depth) * math.cos(a1), (r - depth) * math.sin(a1)))
    face = make_face(Polyline(*pts, close=True))
    return extrude(face, amount=height)


def emboss_text(shape, text, at, normal=(0, 0, 1), size=6.0, depth=0.6, cut=False, font="Arial", rotation=0.0):
    """Raised (or with cut=True, recessed) text on a flat face: at is a point on
    that face and normal its outward direction. size is the letter height in mm.
    rotation turns the text in the face's plane (degrees)."""
    from build123d import Rot

    n = Vector(*normal).normalized()
    # Text reads along the face's own X: world X unless the face points along X.
    x_dir = Vector(1, 0, 0) if abs(n.X) < 0.9 else Vector(0, 1, 0)
    plane = Plane(origin=Vector(*at), x_dir=x_dir - n * x_dir.dot(n), z_dir=n)
    letters = Text(text, font_size=size, font=font, align=(Align.CENTER, Align.CENTER))
    if rotation:
        letters = Rot(0, 0, rotation) * letters
    if cut:
        return shape - extrude(plane * letters, amount=-depth)
    return shape + extrude(plane * letters, amount=depth)


# ---------------------------------------------------------------------------
# Gears
# ---------------------------------------------------------------------------

def _involute(rb, t):
    return rb * (math.cos(t) + t * math.sin(t)), rb * (math.sin(t) - t * math.cos(t))


def spur_gear(module, teeth, thickness, bore=0.0, pressure_angle=20.0, backlash=0.1, samples=8):
    """Involute spur gear centred on the origin, from z=0 to thickness.
    Pitch diameter = module x teeth; two gears mesh at a centre distance of
    module x (teeth_a + teeth_b) / 2. backlash (mm) thins each tooth for printing."""
    m, z = module, teeth
    rp = m * z / 2
    ra = rp + m
    rf = max(rp - 1.25 * m, 0.5)
    rb = rp * math.cos(math.radians(pressure_angle))
    # Tooth half-angle at the pitch circle, less backlash.
    inv = lambda a: math.tan(a) - a  # noqa: E731
    half = math.pi / (2 * z) - backlash / (2 * rp) + inv(math.radians(pressure_angle))
    t_max = math.sqrt(max(ra ** 2 / rb ** 2 - 1, 0))
    t_min = math.sqrt(max(rf ** 2 / rb ** 2 - 1, 0)) if rf > rb else 0.0
    flank = []
    for i in range(samples + 1):
        t = t_min + (t_max - t_min) * i / samples
        x, y = _involute(rb, t)
        r, a = math.hypot(x, y), math.atan2(y, x)
        flank.append((r, a))
    pts = []
    for k in range(z):
        c = 2 * math.pi * k / z
        # Root, up one flank, across the tip, down the other.
        start = c - half
        if rf < rb:
            pts.append((rf * math.cos(start), rf * math.sin(start)))
        pts += [(r * math.cos(start + a), r * math.sin(start + a)) for r, a in flank]
        pts += [(r * math.cos(c + half - a), r * math.sin(c + half - a)) for r, a in reversed(flank)]
        if rf < rb:
            pts.append((rf * math.cos(c + half), rf * math.sin(c + half)))
    gear = extrude(make_face(Polyline(*pts, close=True)), amount=thickness)
    if bore > 0:
        gear = gear - Pos(0, 0, thickness / 2) * Cylinder(bore / 2, thickness + 1)
    return gear


# ---------------------------------------------------------------------------
# Reference hardware (simplified, for assemblies and clearance checks)
# ---------------------------------------------------------------------------

def screw(spec, length, head="socket"):
    """A screw with its head on z=0 and shank going down to -length (head above
    for socket heads, sunk below z=0 for countersunk)."""
    t = _spec(spec)
    shank = Pos(0, 0, -length / 2) * Cylinder(t.d / 2, length)
    if head == "socket":
        k = t.head["height"]
        cap = Pos(0, 0, k / 2) * Cylinder(t.head["d"] / 2, k)
        key = Pos(0, 0, k - t.head["hex_key"] * 0.3) * extrude(RegularPolygon(t.head["hex_key"] / 2 / math.cos(math.pi / 6), 6), amount=t.head["hex_key"] * 0.6)
        return shank + cap - key
    if head == "countersunk":
        dk = t.countersink["d"] - 0.4
        h = (dk - t.d) / 2
        cone = Pos(0, 0, -h) * Cone(t.d / 2, dk / 2, h, align=(Align.CENTER, Align.CENTER, Align.MIN))
        return shank + cone
    raise ValueError('head must be "socket" or "countersunk"')


def nut(spec):
    """An ISO 4032 hex nut from z=0 up to its height, flats along Y."""
    t = _spec(spec)
    r = t.nut["across_flats"] / 2 / math.cos(math.pi / 6)
    body = extrude(RegularPolygon(r, 6), amount=t.nut["height"])
    return body - Pos(0, 0, t.nut["height"] / 2) * Cylinder(t.d / 2, t.nut["height"] + 1)


def washer(spec):
    """An ISO 7089 flat washer from z=0 up to its thickness."""
    w = _spec(spec).washer
    h = w["thickness"]
    return Pos(0, 0, h / 2) * (Cylinder(w["outer"] / 2, h) - Cylinder(w["inner"] / 2, h + 1))


def bearing_body(spec):
    """A ball bearing as a plain ring (bore, OD, width) from z=0 up to its width."""
    b = standards.bearing(spec)
    return Pos(0, 0, b.width / 2) * (Cylinder(b.od / 2, b.width) - Cylinder(b.bore / 2, b.width + 1))


__all__ = [
    "threaded_rod", "thread_cutter", "screw_hole", "nut_trap", "insert_boss", "snap_hook", "knurl",
    "emboss_text", "spur_gear", "screw", "nut", "washer", "bearing_body",
]
