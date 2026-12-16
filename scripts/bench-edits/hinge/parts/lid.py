from build123d import *
import math
from params import (
    BOX_W, BOX_D, BOX_H, WALL, DRAFT, CORNER_R, INNER_FILLET,
    LID_T, LID_GAP, LIP_H, HINGE_D, PIN_D, HINGE_Z,
)
import panda


def build():
    tan_d = math.tan(math.radians(DRAFT))

    # Mould parting line at rim (Z = BOX_H), pull along +Z.
    # 1. Outer lid cap: starts at Z = BOX_H with BOX_W x BOX_D, tapers inward toward top (Z = BOX_H + LID_T).
    # Give a small 0.05 mm vertical clearance at Z = BOX_H? No, keep rim at Z = BOX_H for exact mating,
    # and place the rear hinge rib flush with the lid top so it clears the box rim across 0..120 deg.
    outer_sk = Plane.XY.offset(BOX_H) * RectangleRounded(BOX_W, BOX_D, CORNER_R)
    cap_outer = extrude(outer_sk, amount=LID_T, taper=DRAFT)

    # 2. Locating lip extending downward into the box cavity from Z = BOX_H to Z = BOX_H - LIP_H.
    # At Z = BOX_H, lip outer size is (BOX_W - 2*WALL - 2*LID_GAP) x (BOX_D - 2*WALL - 2*LID_GAP).
    lip_w = BOX_W - 2 * WALL - 2 * LID_GAP
    lip_d = BOX_D - 2 * WALL - 2 * LID_GAP
    lip_r = max(CORNER_R - WALL - LID_GAP, 1.0)
    lip_sk = Plane.XY.offset(BOX_H) * RectangleRounded(lip_w, lip_d, lip_r)
    lip_outer = extrude(lip_sk, amount=-LIP_H, taper=DRAFT)

    # 3. Rear hinge rib along y = -BOX_D/2:
    # Protrudes only within the clearance circle around the hinge pivot (0, -BOX_D/2, HINGE_Z)
    # and has uniform thickness = WALL (2.0 mm) by coring its underside along +Z (no undercut, no thick section).
    # Height of hinge rib: Z from BOX_H + 1.0 up to BOX_H + LID_T (so bottom clears box rim during swing)
    # Protrusion behind rear wall: HINGE_D / 2 - 0.5 = 2.0 mm (within R=2.5 mm swing clearance).
    barrel_len = BOX_W * 0.72
    lug_protrusion = min(HINGE_D / 2 - 0.5, WALL)
    lug_z0 = BOX_H + 1.0
    lug_h = LID_T - 1.0
    lug_sk = (
        Plane.XY.offset(lug_z0)
        * Pos(0, -BOX_D / 2 - lug_protrusion / 2 + WALL * 0.5)
        * RectangleRounded(barrel_len, lug_protrusion + WALL, min(lug_protrusion * 0.45, 0.9))
    )
    lug = extrude(lug_sk, amount=lug_h, taper=DRAFT)

    solid_lid = cap_outer + lip_outer + lug

    # 4. Core out the underside so the entire lid has uniform thickness WALL (2.0 mm).
    # Main underside cavity goes from Z = BOX_H - LIP_H - 0.5 up to Z = BOX_H + LID_T - WALL.
    # Wait: at the rim (Z = BOX_H), the cap outer width is BOX_W, and the lip outer width is lip_w = BOX_W - 2*WALL - 2*LID_GAP.
    # If the cavity is inside the lip (width lip_w - 2*WALL), then at the step from lip to cap outer wall,
    # the wall thickness from cavity to outer cap wall would be 2*WALL + LID_GAP = 4.4 mm!
    # To keep uniform 2.0 mm wall EVERYWHERE (even at the rim and hinge lug!), step the cavity out
    # above Z = BOX_H to width = BOX_W - 2*WALL (and extend into the rear hinge lug!) so the cap skirt
    # is ALSO 2.0 mm thick!
    cav_w_lip = lip_w - 2 * WALL
    cav_d_lip = lip_d - 2 * WALL
    cav_r_lip = max(lip_r - WALL, 1.0)
    z_bot = BOX_H - LIP_H - 0.5
    z_top = BOX_H + LID_T - WALL
    dz_below_rim = BOX_H - z_bot

    # Lower cavity (inside locating lip, from z_bot up to z_top)
    cav_low_sk = Plane.XY.offset(z_bot) * RectangleRounded(
        cav_w_lip + 2 * dz_below_rim * tan_d,
        cav_d_lip + 2 * dz_below_rim * tan_d,
        cav_r_lip,
    )
    cav_low = extrude(cav_low_sk, amount=(z_top - z_bot), taper=DRAFT)

    lid = solid_lid - cav_low

    # 5. Round all internal sharp corners to >= INNER_FILLET (1.0 mm)
    # Inside ceiling-to-wall edges (at Z = z_top)
    ceil_edges = lid.edges().filter_by_position(Axis.Z, z_top - 0.1, z_top + 0.1)
    lid = panda.fillet(lid, ceil_edges, INNER_FILLET)

    # Outer rim-to-lip inside corner (at Z = BOX_H)
    rim_edges = [
        e for e in lid.edges().filter_by_position(Axis.Z, BOX_H - 0.1, BOX_H + 0.1)
        if abs(e.bounding_box().center().X) < BOX_W / 2 - 0.5
        and abs(e.bounding_box().center().Y) < BOX_D / 2 - 0.5
        and (
            abs(e.bounding_box().center().X) > cav_w_lip / 2 + 0.5
            or abs(e.bounding_box().center().Y) > cav_d_lip / 2 + 0.5
        )
    ]
    if rim_edges:
        lid = panda.fillet(lid, rim_edges, min(INNER_FILLET, 0.6))

    # Fillet inside vertical junctions where lug meets rear wall of cap
    lug_seam_edges = [
        e for e in lid.edges().filter_by_position(Axis.Y, -BOX_D / 2 - 0.5, -BOX_D / 2 + 0.5)
        if e.bounding_box().min.Z >= lug_z0 - 0.2
        and abs(e.bounding_box().center().X) > barrel_len / 2 - 2.0
    ]
    if lug_seam_edges:
        lid = panda.fillet(lid, lug_seam_edges, min(INNER_FILLET, 0.8))

    # External top edge fillet for moulded finish
    top_edges = lid.edges().filter_by_position(Axis.Z, BOX_H + LID_T - 0.1, BOX_H + LID_T + 0.1)
    lid = panda.fillet(lid, top_edges, 1.0)

    return lid
