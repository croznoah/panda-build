"""Standalone 38 mm Single-Screw Pinch-Collar HornTrigger (PLA 100% infill)."""

# == Main ==
BAR_D = 38.0  # [mm] Handlebar / grip diameter (35..40) user
CLAMP_W = 14.0  # [mm] Collar & lever arm width (11..18) tuned for PLA
CLAMP_WALL = 5.0  # [mm] Collar ring radial wall thickness (4..6) tuned for PLA
ARM_T = 7.0  # [mm] Compliant lever arm thickness (5..9) tuned for PLA
FINGER_LEN = 22.0  # [mm] Contact finger reach from collar (16..30) drawing
SPACER_THICKNESS = 4.0  # [mm] Sensitivity spacer standoff (1.5..8) est.

# == Front Single-Screw Pinch Ear ==
PINCH_GAP = 3.0  # [mm] Front pinch slot height along Z (2.0..5.0) standard
EAR_DEPTH = 12.0  # [mm] Front pinch ear length along -Y (10..15) standard
EAR_Z_T = 9.0  # [mm] Thickness of each pinch ear along Z (7..11) standard
SCREW_L = 20  # [mm] M4 socket cap screw length (16..25) standard
HOLE_ALLOWANCE = 0.25  # [mm] FDM clearance hole print allowance (0.1..0.4) standard
NUT_DEPTH = 3.6  # [mm] M4 hex nut pocket depth (3.2..4.5) standard
CB_DEPTH = 4.2  # [mm] M4 socket head counterbore depth (3.8..5.5) standard

# == Compliant Lever Arm ==
ARM_REAR_Y = 40.8  # [mm] Rearmost lever arm outer Y (34..46) drawing
ARM_UPPER_Z = 22.0  # [mm] Upper shoulder Z behind collar (18..26) tuned
SPRING_ROOT_ANGLE = -35.0  # [deg] Spring attachment from collar crown toward pinch ears (-40..-30) screenshot
SPRING_CROWN_RISE = 6.5  # [mm] Spring centerline above collar crown (6..8) design
ARM_LOWER_Z = -19.0  # [mm] Lower elbow Z below finger (-24..-15) drawing
ARM_MID_HALF_Z = 9.0  # [mm] Vertical straight zone half-height (6..12) drawing
ARM_NECK_Y = 22.0  # [mm] Thumb neck Y under rear quadrant (20..24) screenshot
ARM_NECK_Z = -31.5  # [mm] Thumb neck Z below collar (-34..-30) tuned for 38mm bar

# == Contact Finger ==
FINGER_ROOT_H = 17.8  # [mm] Finger height at lever arm (15..22) drawing
FINGER_TIP_R = 5.8  # [mm] Finger rounded tip radius (4.0..7.0) drawing
FINGER_PIN_D = 3.6  # [mm] Spacer locating pin diameter (2.5..5) est.
FINGER_PIN_H = 3.0  # [mm] Spacer locating pin length (1.5..5) est.

# == Thumb Paddle ==
THUMB_R = 13.88  # [mm] Thumb lobe arc radius (11..16) drawing
THUMB_OFFSET_X = 7.12  # [mm] Lobe center X from arm inner (5.5..9.5) drawing
THUMB_CENTER_Z = -38.0  # [mm] Thumb lobe center Z (-39..-37) screenshot
THUMB_BOTTOM_Z = -51.5  # [mm] Thumb paddle bottom Z (-54..-50) screenshot
THUMB_FRONT_Y = 6.0  # [mm] Thumb paddle centerline Y datum (4..8) screenshot
THUMB_TIP_T = 4.5  # [mm] Thumb paddle tip thickness (3..6) tuned for PLA
THUMB_CORNER_R = 2.0  # [mm] Thumb bottom corner radius (1.2..3.5) drawing
GRIP_BUMP_D = 1.8  # [mm] Thumb grip bump diameter (1.2..2.4) est.

# == Fillets & Clearances ==
EDGE_FILLET_R = 1.0  # [mm] Outer edge rounding radius (0.5..1.5) standard
SPACER_FIT_CLEARANCE = 0.25  # [mm] Spacer slip-fit clearance (0.1..0.5) standard

# == Interfaces (computed) ==
BAR_R = BAR_D / 2  # [mm] Handlebar radius
CLAMP_OUTER_R = BAR_R + CLAMP_WALL  # [mm] Collar outer radius
EAR_OUTER_Y = -(CLAMP_OUTER_R + EAR_DEPTH)  # [mm] Frontmost Y of pinch ears
BOLT_Y = -(CLAMP_OUTER_R + EAR_DEPTH / 2)  # [mm] Single M4 bolt centerline Y
EAR_TOP_Z = PINCH_GAP / 2 + EAR_Z_T  # [mm] Top face Z of upper pinch ear
EAR_BOT_Z = -(PINCH_GAP / 2 + EAR_Z_T)  # [mm] Bottom face Z of lower pinch ear
ARM_X_LEFT = -CLAMP_W / 2  # [mm] Collar and arm outer left X
ARM_X_RIGHT = CLAMP_W / 2  # [mm] Collar and arm inner right X
FINGER_TIP_X = ARM_X_LEFT - FINGER_LEN  # [mm] Contact finger tip X
FINGER_PIN_X = FINGER_TIP_X + FINGER_TIP_R + EDGE_FILLET_R  # [mm] Shared pin and spacer bore center X
FINGER_Y_FRONT = ARM_REAR_Y - ARM_T  # [mm] Contact finger forward face Y
THUMB_ARC_CX = ARM_X_RIGHT - THUMB_OFFSET_X  # [mm] Thumb lobe arc center X
THUMB_X_LEFT = THUMB_ARC_CX - THUMB_R  # [mm] Thumb lobe leftmost X

# == Reference Switch Housing ==
SWITCH_W = 44.0  # [mm] OEM switch housing width (38..50) est.
SWITCH_H = 56.0  # [mm] OEM switch housing height (48..64) est.
SWITCH_D = 34.0  # [mm] OEM switch housing depth (28..40) est.
SWITCH_GAP_X = 3.0  # [mm] Clearance between collar and switch housing (1..6) est.
