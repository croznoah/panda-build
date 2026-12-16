from build123d import *
from params import (
    CASE_L, CASE_W, CASE_H, WALL, CENTER_DIST, SHAFT_Z, CORNER_R, CORNER_CX, FLOOR_T, INNER_R,
    FLANGE_T, FLANGE_L, FLANGE_WY, FLANGE_R, INNER_L, INNER_W, INNER_CR, BOLT_TAP_D,
    BEARING_OD, BOSS_D, BOSS_L, BOSS_R, BORE_CHAMFER,
    RIB_N, RIB_T, RIB_DEPTH, FOOT_L, FOOT_T, FOOT_HOLE_D, FOOT_R,
    DRAIN_BOSS_D, DRAIN_BOSS_L, DRAIN_D, DRAIN_Z,
)
from parts._common import bolt_positions
import panda


def shaft_xs():
    """Input shaft on -X, output shaft on +X."""
    return [("input", -CENTER_DIST / 2), ("output", CENTER_DIST / 2)]


def along_y(radius, length, x, y, z):
    """A cylinder on an axis parallel to Y, starting at y and running `length` along +Y."""
    return Pos(x, y, z) * Rot(-90, 0, 0) * Cylinder(radius, length, align=(Align.CENTER, Align.CENTER, Align.MIN))


def foot_spots():
    """Foot centres (x, side): clear of the rounded corners so the seams are plain edges."""
    x = CORNER_CX - FOOT_L
    return [(sx * x, sy) for sx in (-1, 1) for sy in (-1, 1)]


@panda.feature
def body():
    """Solid outer block with rounded vertical corners."""
    return extrude(RectangleRounded(CASE_L, CASE_W, CORNER_R), CASE_H)


@panda.feature
def flange(shape):
    """Bolting flange around the top opening."""
    ring = Pos(0, 0, CASE_H - FLANGE_T) * extrude(RectangleRounded(FLANGE_L, FLANGE_WY, FLANGE_R), FLANGE_T)
    return shape + ring


@panda.feature
def bearing_bosses(shape):
    """Round bosses on both side walls carrying the bearings of each shaft."""
    total = CASE_W + 2 * BOSS_L
    for name, x in shaft_xs():
        shape += panda.tag(along_y(BOSS_D / 2, total, x, -total / 2, SHAFT_Z), f"{name}_boss")
    return shape


@panda.feature
def end_ribs(shape):
    """Vertical stiffening ribs on both end walls."""
    span = CASE_W - 2 * CORNER_R - RIB_T
    top = CASE_H - FLANGE_T
    for side in (-1, 1):
        for i in range(RIB_N):
            y = -span / 2 + i * span / (RIB_N - 1)
            rib = Pos(side * (CASE_L / 2 + RIB_DEPTH / 2 - WALL / 2), y, 0) * Box(
                RIB_DEPTH + WALL, RIB_T, top, align=(Align.CENTER, Align.CENTER, Align.MIN))
            shape += panda.tag(rib, f"rib_{'left' if side < 0 else 'right'}_{i + 1}")
    return shape


@panda.feature
def feet(shape):
    """Four mounting feet along the long sides."""
    for i, (x, side) in enumerate(foot_spots()):
        tab = Pos(x, side * (CASE_W / 2 + FOOT_L / 2 - WALL / 2), 0) * Box(
            FOOT_L, FOOT_L + WALL, FOOT_T, align=(Align.CENTER, Align.CENTER, Align.MIN))
        shape += panda.tag(tab, f"foot_{i + 1}")
    return shape


@panda.feature
def drain_boss(shape):
    """Boss for the drain plug, low on the front wall."""
    return shape + along_y(DRAIN_BOSS_D / 2, DRAIN_BOSS_L + WALL, 0, -CASE_W / 2 - DRAIN_BOSS_L, DRAIN_Z)


@panda.feature
def cavity(shape):
    """The oil space: everything inside the walls above the floor."""
    pocket = Pos(0, 0, FLOOR_T) * extrude(RectangleRounded(INNER_L, INNER_W, INNER_CR), CASE_H)
    return shape - pocket


@panda.feature
def bearing_bores(shape):
    """Bearing seats through each boss and wall."""
    total = CASE_W + 2 * BOSS_L
    for name, x in shaft_xs():
        shape -= panda.tag(along_y(BEARING_OD / 2, total + 2, x, -total / 2 - 1, SHAFT_Z), f"{name}_bore")
    return shape


@panda.feature
def bolt_holes(shape):
    """Tapped holes for the cover bolts through the flange."""
    for i, (x, y) in enumerate(bolt_positions()):
        hole = Pos(x, y, CASE_H - FLANGE_T - 1) * Cylinder(BOLT_TAP_D / 2, FLANGE_T + 2, align=(Align.CENTER, Align.CENTER, Align.MIN))
        shape -= panda.tag(hole, f"bolt_{i + 1}")
    return shape


@panda.feature
def foot_holes(shape):
    """Clearance holes through the feet."""
    for i, (x, side) in enumerate(foot_spots()):
        y = side * (CASE_W / 2 + FOOT_L / 2)
        shape -= panda.tag(Pos(x, y, -1) * Cylinder(FOOT_HOLE_D / 2, FOOT_T + 2, align=(Align.CENTER, Align.CENTER, Align.MIN)), f"foot_hole_{i + 1}")
    return shape


@panda.feature
def drain_hole(shape):
    """Drain plug hole through the boss and wall."""
    return shape - along_y(DRAIN_D / 2, DRAIN_BOSS_L + WALL + 2, 0, -CASE_W / 2 - DRAIN_BOSS_L - 1, DRAIN_Z)


@panda.feature
def boss_fillets(shape):
    """Round where the bearing bosses meet the walls."""
    return panda.fillet(shape, panda.edges_between(shape, "bearing_bosses", "body", kind="concave"), BOSS_R)


@panda.feature
def foot_fillets(shape):
    """Round where the feet meet the walls."""
    return panda.fillet(shape, panda.edges_between(shape, "feet", "body", kind="concave"), FOOT_R)


@panda.feature
def floor_fillet(shape):
    """Round the inside edge between floor and walls (easier casting and cleaning)."""
    floor = panda.faces_of(shape, "cavity", facing=(0, 0, 1))
    return panda.fillet(shape, floor.edges(), INNER_R)


@panda.feature
def bore_chamfers(shape):
    """Lead-in chamfers on both ends of each bearing bore."""
    return panda.chamfer(shape, panda.edges_of(shape, "bearing_bores").filter_by(GeomType.CIRCLE), BORE_CHAMFER)


def build():
    return panda.chain(
        body, flange, bearing_bosses, end_ribs, feet, drain_boss, cavity, bearing_bores,
        bolt_holes, foot_holes, drain_hole, boss_fillets, foot_fillets, floor_fillet, bore_chamfers,
    )
