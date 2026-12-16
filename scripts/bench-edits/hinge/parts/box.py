from build123d import *
import math
from params import BOX_W, BOX_D, BOX_H, WALL, DRAFT, CORNER_R, INNER_FILLET
import panda


def build():
    # Mould parting line at rim (Z = BOX_H), pull along +Z.
    # Outer walls taper inward from rim (Z = BOX_H) down to bottom (Z = 0),
    # so extrude downward (-BOX_H) with positive taper narrows toward Z = 0.
    outer_sk = Plane.XY.offset(BOX_H) * RectangleRounded(BOX_W, BOX_D, CORNER_R)
    outer = extrude(outer_sk, amount=-BOX_H, taper=DRAFT)

    # Inner cavity tapers inward from rim (Z = BOX_H) down to floor (Z = WALL),
    # keeping uniform wall thickness WALL along the drafted sides.
    # At Z = BOX_H, inner opening is (BOX_W - 2*WALL) x (BOX_D - 2*WALL).
    in_w = BOX_W - 2 * WALL
    in_d = BOX_D - 2 * WALL
    in_r = max(CORNER_R - WALL, 1.0)
    cav_depth = BOX_H - WALL
    inner_sk = Plane.XY.offset(BOX_H + 0.5) * RectangleRounded(
        in_w + 2 * 0.5 * math.tan(math.radians(DRAFT)),
        in_d + 2 * 0.5 * math.tan(math.radians(DRAFT)),
        in_r,
    )
    inner = extrude(inner_sk, amount=-(cav_depth + 0.5), taper=DRAFT)

    shell = outer - inner

    # Round all internal floor-to-wall edges (at Z = WALL) to >= 0.5 * WALL
    floor_edges = shell.edges().filter_by_position(Axis.Z, WALL - 0.1, WALL + 0.1)
    shell = panda.fillet(shell, floor_edges, INNER_FILLET)

    # Outer bottom corner radius for clean moulding & uniform wall at bottom corner
    bot_edges = shell.edges().filter_by_position(Axis.Z, -0.1, 0.1)
    shell = panda.fillet(shell, bot_edges, min(INNER_FILLET + WALL * 0.5, 2.0))

    return shell
