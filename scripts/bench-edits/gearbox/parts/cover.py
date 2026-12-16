from build123d import *
from params import (
    CASE_H, FLANGE_L, FLANGE_WY, FLANGE_R, INNER_L, INNER_W, INNER_CR,
    COVER_T, COVER_LIP_H, COVER_GAP, COVER_EDGE_R, BOLT_D, FILLER_D, FILLER_H, FILLER_HOLE_D,
)
from parts._common import bolt_positions
import panda


@panda.feature
def plate():
    """Flat cover plate matching the flange outline."""
    return Pos(0, 0, CASE_H) * extrude(RectangleRounded(FLANGE_L, FLANGE_WY, FLANGE_R), COVER_T)


@panda.feature
def lip(shape):
    """Locating lip that drops into the cavity."""
    lip_l, lip_w = INNER_L - 2 * COVER_GAP, INNER_W - 2 * COVER_GAP
    return shape + Pos(0, 0, CASE_H - COVER_LIP_H) * extrude(RectangleRounded(lip_l, lip_w, INNER_CR - COVER_GAP), COVER_LIP_H)


@panda.feature
def filler_boss(shape):
    """Raised boss for the oil filler plug."""
    return shape + Pos(0, 0, CASE_H + COVER_T) * Cylinder(FILLER_D / 2, FILLER_H, align=(Align.CENTER, Align.CENTER, Align.MIN))


@panda.feature
def filler_hole(shape):
    """Filler plug hole through boss and plate."""
    return shape - Pos(0, 0, CASE_H - COVER_LIP_H - 1) * Cylinder(FILLER_HOLE_D / 2, COVER_LIP_H + COVER_T + FILLER_H + 2, align=(Align.CENTER, Align.CENTER, Align.MIN))


@panda.feature
def bolt_holes(shape):
    """Clearance holes for the cover bolts."""
    for i, (x, y) in enumerate(bolt_positions()):
        shape -= panda.tag(Pos(x, y, CASE_H - 1) * Cylinder(BOLT_D / 2, COVER_T + 2, align=(Align.CENTER, Align.CENTER, Align.MIN)), f"bolt_{i + 1}")
    return shape


@panda.feature
def top_edge(shape):
    """Round the outer top edge of the cover."""
    top = panda.faces_of(shape, "plate", facing=(0, 0, 1))
    return panda.fillet(shape, top[0].outer_wire().edges(), COVER_EDGE_R)


def build():
    return panda.chain(plate, lip, filler_boss, filler_hole, bolt_holes, top_edge)
