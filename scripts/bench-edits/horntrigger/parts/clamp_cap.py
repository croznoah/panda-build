"""Front half of the standalone 38 mm split handlebar clamp with M4 socket-head counterbores."""

import catalog
from build123d import *
import panda
from params import (
    ARM_X_LEFT,
    BAR_R,
    BOLT_Z,
    CAP_EAR_T,
    CB_DEPTH,
    CLAMP_OUTER_R,
    CLAMP_W,
    EAR_BOX_H,
    EAR_INNER_Z,
    EAR_OUTER_Z,
    EDGE_FILLET_R,
    FRONT_EAR_FACE_Y,
    FRONT_SPLIT_Y,
    HOLE_ALLOWANCE,
    SCREW_L,
)


@panda.feature
def cap_body():
    """Front C-clamp half with top and bottom M4 bolt ears matching the rear clamp."""
    ring_outer = (
        Pos(ARM_X_LEFT, 0, 0)
        * Rot(0, 90, 0)
        * Cylinder(CLAMP_OUTER_R, CLAMP_W, align=(Align.CENTER, Align.CENTER, Align.MIN))
    )
    ring_inner = (
        Pos(ARM_X_LEFT - 1.0, 0, 0)
        * Rot(0, 90, 0)
        * Cylinder(BAR_R, CLAMP_W + 2.0, align=(Align.CENTER, Align.CENTER, Align.MIN))
    )
    half_box = Pos(
        ARM_X_LEFT,
        -(CLAMP_OUTER_R + 4.0),
        -EAR_OUTER_Z,
    ) * Box(
        CLAMP_W,
        CLAMP_OUTER_R + 4.0 + FRONT_SPLIT_Y,
        EAR_OUTER_Z * 2,
        align=(Align.MIN, Align.MIN, Align.MIN),
    )
    ring = (ring_outer - ring_inner) & half_box

    top_ear = Pos(ARM_X_LEFT, FRONT_EAR_FACE_Y, EAR_INNER_Z) * Box(
        CLAMP_W, CAP_EAR_T, EAR_BOX_H, align=(Align.MIN, Align.MIN, Align.MIN)
    )
    bot_ear = Pos(ARM_X_LEFT, FRONT_EAR_FACE_Y, -EAR_OUTER_Z) * Box(
        CLAMP_W, CAP_EAR_T, EAR_BOX_H, align=(Align.MIN, Align.MIN, Align.MIN)
    )
    return (ring + top_ear + bot_ear) - ring_inner


@panda.feature
def cap_bolt_holes(shape):
    """M4 through-clearance holes and front socket-head counterbores."""
    screw_id = f"screw.socket_head.M4x{SCREW_L:g}"
    cb_d = catalog.get(screw_id)["dimensions"]["head"] + HOLE_ALLOWANCE * 3
    for idx, z_pos in enumerate([BOLT_Z, -BOLT_Z]):
        # Rot(90, 0, 0) maps cutter -Z to +Y (cutting rearward from FRONT_EAR_FACE_Y through the cap ear)
        hole = (
            Pos(0, FRONT_EAR_FACE_Y - 0.5, z_pos)
            * Rot(90, 0, 0)
            * catalog.cutter(screw_id, CAP_EAR_T + 1.0, allowance=HOLE_ALLOWANCE)
        )
        # Socket head counterbore from front ear face (-Y)
        cb = (
            Pos(0, FRONT_EAR_FACE_Y + CB_DEPTH / 2 - 0.5, z_pos)
            * Rot(90, 0, 0)
            * Cylinder(cb_d / 2, CB_DEPTH + 1.0)
        )
        shape -= panda.tag(hole, f"cap_hole_{idx + 1}")
        shape -= panda.tag(cb, f"cap_cb_{idx + 1}")
    return shape


@panda.feature
def cap_fillets(shape):
    """Light outer rounding on the clamp cap edges."""
    edges = [e for e in shape.edges().filter_by(Axis.X) if e.length > CLAMP_W / 2]
    return panda.fillet(shape, edges, EDGE_FILLET_R, min_radius=EDGE_FILLET_R / 2)


def build():
    return panda.chain(cap_body, cap_bolt_holes, cap_fillets)
