"""Hinged parts box — ABS injection moulded."""
# == Main ==
BOX_W = 80.0  # [mm] Box outer width at rim (50..160)
BOX_D = 60.0  # [mm] Box outer depth at rim (40..120)
BOX_H = 30.0  # [mm] Box height (15..80)
WALL = 2.0  # [mm] Nominal wall thickness (1.5..3.5) ABS moulding

# == Moulding ==
DRAFT = 1.5  # [deg] Draft angle on pull walls (1.0..3.0) ABS moulding
CORNER_R = 4.0  # [mm] Outer vertical corner radius (2.5..8.0)
INNER_FILLET = 1.0  # [mm] Internal corner fillet radius (0.5..2.0)

# == Lid ==
LID_T = 5.0  # [mm] Lid overall height above rim (3.5..8.0)
LID_GAP = 0.4  # [mm] Nominal per-side clearance for lid lip (0.25..1.0)
LIP_H = 3.0  # [mm] Lid locating lip depth into box (2.0..6.0)

# == Hinge ==
HINGE_D = 5.0  # [mm] Hinge barrel outer diameter (4.0..7.0)
PIN_D = 2.0  # [mm] Hinge pin diameter (1.5..3.0)
KNUCKLES = 3  # [count] Hinge knuckles (2..7)
HINGE_Z = BOX_H + HINGE_D / 2
