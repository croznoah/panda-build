"""Standalone single-piece HornTrigger: 38 mm front-pinch collar + compliant lever arm, contact finger, and thumb paddle."""

import math
import catalog
from build123d import *
import panda
from params import (
    ARM_LOWER_Z,
    ARM_MID_HALF_Z,
    ARM_NECK_Y,
    ARM_NECK_Z,
    ARM_REAR_Y,
    ARM_T,
    ARM_UPPER_Z,
    ARM_X_LEFT,
    ARM_X_RIGHT,
    BAR_R,
    BOLT_Y,
    CB_DEPTH,
    CLAMP_OUTER_R,
    CLAMP_W,
    EAR_BOT_Z,
    EAR_DEPTH,
    EAR_OUTER_Y,
    EAR_TOP_Z,
    EAR_Z_T,
    EDGE_FILLET_R,
    FINGER_PIN_D,
    FINGER_PIN_H,
    FINGER_PIN_X,
    FINGER_ROOT_H,
    FINGER_TIP_R,
    FINGER_TIP_X,
    FINGER_Y_FRONT,
    GRIP_BUMP_D,
    HOLE_ALLOWANCE,
    NUT_DEPTH,
    PINCH_GAP,
    SCREW_L,
    SPRING_CROWN_RISE,
    SPRING_ROOT_ANGLE,
    THUMB_ARC_CX,
    THUMB_BOTTOM_Z,
    THUMB_CENTER_Z,
    THUMB_CORNER_R,
    THUMB_FRONT_Y,
    THUMB_R,
    THUMB_TIP_T,
    THUMB_X_LEFT,
)


def _arm_spline_points(shoulder_lag=1.5, entry_lag=0.2, elbow_inset=0.9, tip_bias=0.75):
    """Centerline (Y, Z): pinch-side root, over-collar spring, and tucked paddle."""
    half_t = ARM_T / 2
    y_rear_mid = ARM_REAR_Y - half_t
    ring_r_mid = (BAR_R + CLAMP_OUTER_R) / 2
    root_angle = math.radians(SPRING_ROOT_ANGLE)
    y_root = ring_r_mid * math.sin(root_angle)
    z_root = ring_r_mid * math.cos(root_angle)
    crown_z = CLAMP_OUTER_R + SPRING_CROWN_RISE
    z_neck = ARM_NECK_Z
    return [
        (y_root, z_root),
        (y_root / 2, crown_z - half_t),
        (half_t, crown_z),
        (CLAMP_OUTER_R - half_t, crown_z - half_t / 2),
        (y_rear_mid - half_t * shoulder_lag, ARM_UPPER_Z),
        (y_rear_mid - half_t * entry_lag, ARM_MID_HALF_Z + half_t),
        (y_rear_mid, ARM_MID_HALF_Z),
        (y_rear_mid, 0.0),
        (y_rear_mid - half_t * 0.25, -ARM_MID_HALF_Z),
        (y_rear_mid - ARM_T * elbow_inset, ARM_LOWER_Z),
        (ARM_NECK_Y, z_neck),
        (THUMB_FRONT_Y + THUMB_TIP_T, (z_neck + THUMB_CENTER_Z) / 2),
        (THUMB_FRONT_Y + THUMB_TIP_T / 2, THUMB_CENTER_Z - THUMB_TIP_T / 2),
        (THUMB_FRONT_Y + THUMB_TIP_T * tip_bias, THUMB_BOTTOM_Z + THUMB_TIP_T / 2),
    ]


@panda.feature
def pinch_collar():
    """Single-piece 38 mm slip-on collar with front horizontal pinch slot and M4 clamping ears."""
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
    # Front pinch ear block extending forward (-Y) from the ring
    ear_y_span = EAR_DEPTH + CLAMP_OUTER_R - BAR_R + 2.0
    ear_block = Pos(ARM_X_LEFT, EAR_OUTER_Y, EAR_BOT_Z) * Box(
        CLAMP_W, ear_y_span, EAR_TOP_Z - EAR_BOT_Z, align=(Align.MIN, Align.MIN, Align.MIN)
    )
    # Cut the pinch slot through the front ears and into the bore.
    slot = Pos(ARM_X_LEFT - 1.0, EAR_OUTER_Y - 1.0, -PINCH_GAP / 2) * Box(
        CLAMP_W + 2.0, ear_y_span + 4.0, PINCH_GAP, align=(Align.MIN, Align.MIN, Align.MIN)
    )
    collar = (ring_outer + ear_block) - ring_inner - slot
    return collar


def _lever_front_profile():
    """Arm, rounded horn finger and lobed paddle silhouette in XZ."""
    cx = THUMB_ARC_CX
    cz = THUMB_CENTER_Z
    r = THUMB_R
    z_top = CLAMP_OUTER_R + SPRING_CROWN_RISE + ARM_T
    z_bot = THUMB_BOTTOM_Z
    dz_bot = abs(z_bot - cz)
    dx_bot = math.sqrt(max(0.5, r**2 - dz_bot**2)) if dz_bot < r else 0.5
    dx_arm = cx - ARM_X_LEFT
    z_arc_top = min(cz + r - THUMB_CORNER_R * 2, cz + math.sqrt(max(1.0, r**2 - dx_arm**2)))
    x_arc_top = cx - math.sqrt(max(1.0, r**2 - (z_arc_top - cz) ** 2))

    x_tip_c = FINGER_TIP_X + FINGER_TIP_R
    h_root = FINGER_ROOT_H / 2
    r_tip = FINGER_TIP_R

    with BuildSketch(Plane.XZ) as sk_front:
        with BuildLine():
            p_tr = (ARM_X_RIGHT, z_top)
            p_tl = (ARM_X_LEFT, z_top)
            p_neck = (ARM_X_LEFT, z_arc_top + THUMB_CORNER_R)
            p_at = (x_arc_top, z_arc_top)
            p_al = (cx - r, cz)
            p_ab = (cx - dx_bot, z_bot)
            p_br = (ARM_X_RIGHT, z_bot)
            p_fb = (ARM_X_LEFT, -h_root)
            p_ftb = (x_tip_c, -r_tip)
            p_ftip = (FINGER_TIP_X, 0)
            p_ftt = (x_tip_c, r_tip)
            p_ft = (ARM_X_LEFT, h_root)

            Line(p_tr, p_tl)
            Line(p_tl, p_ft)
            Line(p_ft, p_ftt)
            ThreePointArc(p_ftt, p_ftip, p_ftb)
            Line(p_ftb, p_fb)
            Line(p_fb, p_neck)
            Line(p_neck, p_at)
            ThreePointArc(p_at, p_al, p_ab)
            Line(p_ab, p_br)
            Line(p_br, p_tr)
        make_face()
        fillet(sk_front.vertices(), THUMB_CORNER_R)
    return sk_front.sketch


@panda.feature
def compliant_lever(shape):
    """Unified spring arm, horn-button finger and thumb paddle."""
    s = Spline(*_arm_spline_points())
    w_side = offset(s, amount=ARM_T / 2, side=Side.BOTH, kind=Kind.ARC, closed=False)
    f_side = Plane.YZ * make_face(w_side)
    x_min = min(THUMB_X_LEFT, FINGER_TIP_X) - ARM_T / 2
    x_span_full = ARM_X_RIGHT + ARM_T / 2 - x_min
    side_solid = Pos(x_min, 0, 0) * extrude(f_side, amount=x_span_full)
    y_profile_min = min(-CLAMP_OUTER_R, THUMB_FRONT_Y) - ARM_T
    y_depth_span = ARM_REAR_Y + ARM_T - y_profile_min
    front_solid = Pos(0, y_profile_min, 0) * extrude(_lever_front_profile(), amount=-y_depth_span)
    lever = side_solid & front_solid
    # Restore the full bore after burying the spring root in the collar.
    bore_clear = (
        Pos(ARM_X_LEFT - 1.0, 0, 0)
        * Rot(0, 90, 0)
        * Cylinder(BAR_R, CLAMP_W + 2.0, align=(Align.CENTER, Align.CENTER, Align.MIN))
    )
    return panda.blend(shape, lever, EDGE_FILLET_R) - bore_clear


@panda.feature
def contact_pin(shape):
    """Locating pin on the forward face of the contact finger tip for the sensitivity spacer."""
    pin_embed = FINGER_PIN_H / 2
    pin = (
        Pos(FINGER_PIN_X, FINGER_Y_FRONT - (FINGER_PIN_H - pin_embed) / 2, 0)
        * Rot(90, 0, 0)
        * Cylinder(FINGER_PIN_D / 2, FINGER_PIN_H + pin_embed)
    )
    return shape + pin


@panda.feature
def pinch_bolt_hole(shape):
    """Single vertical M4 through-hole with top socket-head counterbore and bottom captive hex-nut pocket."""
    screw_id = f"screw.socket_head.M4x{SCREW_L:g}"
    cb_d = catalog.get(screw_id)["dimensions"]["head"] + HOLE_ALLOWANCE * 3
    total_z = EAR_TOP_Z - EAR_BOT_Z
    # Vertical M4 clearance hole cutting down (-Z) from EAR_TOP_Z through both pinch ears
    hole = Pos(0, BOLT_Y, EAR_TOP_Z + 0.5) * catalog.cutter(
        screw_id, total_z + 1.0, allowance=HOLE_ALLOWANCE
    )
    # Top socket-head counterbore recessed into upper ear (+Z face)
    cb = Pos(0, BOLT_Y, EAR_TOP_Z - CB_DEPTH / 2 + 0.5) * Cylinder(cb_d / 2, CB_DEPTH + 1.0)
    # Bottom captive M4 hex nut pocket recessed into lower ear (-Z face, cutting upward +Z)
    nut = (
        Pos(0, BOLT_Y, EAR_BOT_Z - 0.5)
        * Rot(180, 0, 0)
        * catalog.cutter("nut.hex.M4", NUT_DEPTH + 0.5, allowance=HOLE_ALLOWANCE)
    )
    shape -= panda.tag(hole, "pinch_hole")
    shape -= panda.tag(cb, "pinch_cb")
    shape -= panda.tag(nut, "pinch_nut")
    return shape


def _grip_sites(rows=((1.5, 9), (3.2, 6)), arc_start=120.0, arc_sweep=120.0):
    for inset, count in rows:
        rad = THUMB_R - GRIP_BUMP_D * inset
        for i in range(count):
            ang = math.radians(arc_start + i * arc_sweep / (count - 1))
            yield THUMB_ARC_CX + rad * math.cos(ang), THUMB_CENTER_Z + rad * math.sin(ang)


@panda.feature
def thumb_grip_bumps(shape):
    """Seat each raised grip bump on the actual rear face of the curved paddle."""
    bump_r = GRIP_BUMP_D / 2
    bump_list = []
    for x, z in _grip_sites():
        hits = shape.find_intersection_points(Axis((x, 0, z), (0, 1, 0)))
        if hits:
            point, normal = max(hits, key=lambda hit: hit[0].Y)
            center = point - normal.normalized() * (bump_r / 3)
            bump_list.append(Pos(center) * Sphere(bump_r))
    return shape.fuse(*bump_list) if bump_list else shape


def build():
    return panda.chain(
        pinch_collar,
        compliant_lever,
        contact_pin,
        pinch_bolt_hole,
        thumb_grip_bumps,
    )
