"""Removable sensitivity spacer that mounts on the HornTrigger contact finger."""

from build123d import *
import panda
from params import (
    EDGE_FILLET_R,
    FINGER_PIN_D,
    FINGER_PIN_H,
    FINGER_TIP_R,
    FINGER_PIN_X,
    FINGER_Y_FRONT,
    SPACER_FIT_CLEARANCE,
    SPACER_THICKNESS,
)


@panda.feature
def spacer_body():
    """Rounded standoff block with press-fit locating bore for the contact finger pin."""
    x_center = FINGER_PIN_X
    w = FINGER_TIP_R * 2.0
    h = FINGER_TIP_R * 2.0
    # Body extends forward (-Y) from the curved contact finger forward face with axial clearance
    y_rear = FINGER_Y_FRONT - SPACER_FIT_CLEARANCE * 2
    with BuildSketch(Plane.XZ) as sk:
        RectangleRounded(w, h, EDGE_FILLET_R * 2)
    block = Pos(x_center, y_rear - SPACER_THICKNESS, 0) * extrude(
        sk.sketch, amount=-SPACER_THICKNESS
    )
    # Bore from the rear (+Y) face to receive the locating pin with axial and radial clearance
    bore_d = FINGER_PIN_D + 2 * SPACER_FIT_CLEARANCE
    bore_depth = FINGER_PIN_H + SPACER_FIT_CLEARANCE * 2
    bore = (
        Pos(x_center, y_rear - bore_depth / 2 + SPACER_FIT_CLEARANCE, 0)
        * Rot(90, 0, 0)
        * Cylinder(bore_d / 2, bore_depth + SPACER_FIT_CLEARANCE * 2)
    )
    block = block - bore
    return block


@panda.feature
def spacer_chamfer(shape):
    """Light edge rounding on the spacer outer edges."""
    r = EDGE_FILLET_R / 2
    return panda.fillet(shape, shape.edges(), r, min_radius=r / 2)


def build():
    return panda.chain(spacer_body, spacer_chamfer)
