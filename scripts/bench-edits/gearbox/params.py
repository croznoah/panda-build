"""Two-shaft gearbox housing with a bolted cover. Cast aluminium, machined bores."""
# == Main ==
CASE_L = 140.0  # [mm] Case length (110..200)
CASE_W = 90.0  # [mm] Case width (76..140)
CASE_H = 80.0  # [mm] Case height (70..120)
WALL = 4.0  # [mm] Wall thickness (3..6) casting
CENTER_DIST = 60.0  # [mm] Shaft centre distance (50..80)
SHAFT_Z = 45.0  # [mm] Shaft height (40..55)

# == Body ==
CORNER_R = 10.0  # [mm] Outer corner radius (6..14)
FLOOR_T = 6.0  # [mm] Floor thickness (4..8)
INNER_R = 2.0  # [mm] Inside floor fillet (1..3)

# == Flange ==
FLANGE_W = 10.0  # [mm] Flange width (8..14)
FLANGE_T = 8.0  # [mm] Flange thickness (6..12)
BOLT_TAP_D = 3.3  # [mm] Flange tap drill (M4) (2.5..5)
BOLT_D = 4.5  # [mm] Cover bolt clearance (M4) (3.4..6.6)

# == Bearings ==
BEARING_OD = 35.0  # [mm] Bearing outer diameter (6202) (30..40) ISO 15
BEARING_W = 11.0  # [mm] Bearing width (6202) ISO 15
BOSS_D = 46.0  # [mm] Bearing boss diameter (44..52)
BOSS_L = 8.0  # [mm] Boss beyond the wall (7..14)
BOSS_R = 2.0  # [mm] Boss seam fillet (1..3)
BORE_CHAMFER = 0.8  # [mm] Bore chamfer (0.5..1.2)

# == Ribs and feet ==
RIB_N = 3  # [count] Ribs per end wall (2..5)
RIB_T = 4.0  # [mm] Rib thickness (3..6)
RIB_DEPTH = 8.0  # [mm] Rib depth (5..12)
FOOT_L = 20.0  # [mm] Foot size (16..28)
FOOT_T = 8.0  # [mm] Foot thickness (6..12)
FOOT_HOLE_D = 9.0  # [mm] Foot bolt clearance (M8) (6.6..11)
FOOT_R = 2.0  # [mm] Foot seam fillet (1..3)

# == Drain ==
DRAIN_BOSS_D = 16.0  # [mm] Drain boss diameter (14..20)
DRAIN_BOSS_L = 6.0  # [mm] Drain boss beyond the wall (4..10)
DRAIN_D = 10.0  # [mm] Drain hole (G1/8 tap) (8..12)
DRAIN_Z = 14.0  # [mm] Drain height (13..16)

# == Cover ==
COVER_T = 6.0  # [mm] Cover thickness (4..10)
COVER_LIP_H = 4.0  # [mm] Cover lip depth (2..8)
COVER_GAP = 0.3  # [mm] Lip clearance per side (0.2..0.6)
COVER_EDGE_R = 2.0  # [mm] Cover top edge round (1..3)
FILLER_D = 24.0  # [mm] Filler boss diameter (20..30)
FILLER_H = 8.0  # [mm] Filler boss height (5..12)
FILLER_HOLE_D = 14.0  # [mm] Filler hole (M14) (12..18)

# == Interfaces ==
FLANGE_L = CASE_L + 2 * FLANGE_W  # [mm] Flange outer length
FLANGE_WY = CASE_W + 2 * FLANGE_W  # [mm] Flange outer width
FLANGE_R = CORNER_R + FLANGE_W  # [mm] Flange corner radius
INNER_L = CASE_L - 2 * WALL  # [mm] Cavity length
INNER_W = CASE_W - 2 * WALL  # [mm] Cavity width
INNER_CR = CORNER_R - WALL  # [mm] Cavity corner radius
BOLT_RING = CORNER_R + FLANGE_W / 2  # [mm] Corner bolt distance from corner centre
CORNER_CX = CASE_L / 2 - CORNER_R  # [mm] Corner centre X
CORNER_CY = CASE_W / 2 - CORNER_R  # [mm] Corner centre Y
