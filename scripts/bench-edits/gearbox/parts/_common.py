"""Shared between the housing and the cover: the flange bolt pattern."""
import math

from params import BOLT_RING, CASE_L, CASE_W, CORNER_CX, CORNER_CY, FLANGE_W


def bolt_positions():
    """Flange bolts: one at each corner on the flange midline, two along each long side."""
    cx, cy = CORNER_CX, CORNER_CY
    d = BOLT_RING / math.sqrt(2)
    corners = [(sx * (cx + d), sy * (cy + d)) for sx in (-1, 1) for sy in (-1, 1)]
    y = CASE_W / 2 + FLANGE_W / 2
    sides = [(sx * CASE_L / 4, sy * y) for sx in (-1, 1) for sy in (-1, 1)]
    return corners + sides
