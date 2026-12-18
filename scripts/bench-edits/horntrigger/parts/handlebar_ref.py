"""Reference 38 mm handlebar and adjacent left switch housing for fit visualization."""

from build123d import *
from params import (
    ARM_X_RIGHT,
    BAR_D,
    SWITCH_D,
    SWITCH_GAP_X,
    SWITCH_H,
    SWITCH_W,
)


def build():
    # 38 mm handlebar centered at Y=0, Z=0
    bar_x_c = ARM_X_RIGHT + SWITCH_W / 2
    bar = Pos(bar_x_c - 15.0, 0, 0) * Rot(0, 90, 0) * Cylinder(BAR_D / 2, 130.0)
    # Approximate switch housing on the contact finger side of the collar
    sw_x = -(ARM_X_RIGHT + SWITCH_GAP_X + SWITCH_W / 2)
    sw = Pos(sw_x, 8.0, 0) * Box(SWITCH_W, SWITCH_D, SWITCH_H)
    sw = fillet(sw.edges(), 4.0)
    return bar + sw
