"""Standalone 38 mm Single-Screw Pinch-Collar HornTrigger assembly, exports, hardware, and checks."""

from build123d import Rot
import panda
from params import (
    BAR_D,
    BOLT_Y,
    CB_DEPTH,
    CLAMP_W,
    EAR_BOT_Z,
    EAR_TOP_Z,
    EAR_Z_T,
    FINGER_LEN,
    NUT_DEPTH,
    PINCH_GAP,
    SCREW_L,
    SPACER_THICKNESS,
)

shapes = panda.parts("horn_trigger", "spacer", "handlebar_ref")

ht = shapes["horn_trigger"]
sp = shapes["spacer"]
ref = shapes["handlebar_ref"]

# Print HornTrigger laid flat on its side (Rot(0, 90, 0)) so continuous filaments wrap around
# the 38 mm pinch collar and run all the way down the compliant lever arm and thumb paddle.
panda.export(
    ht,
    "horn_trigger",
    label="HornTrigger (38mm single-screw pinch collar)",
    material="PLA",
    print_pose=Rot(0, 90, 0),
    face_params={
        "+x": ("CLAMP_W", 0.5),
        "-x": ("CLAMP_W", 0.5),
    },
)

panda.export(
    sp,
    "spacer",
    label="Sensitivity spacer",
    material="PLA",
    print_pose=Rot(90, 0, 0),
)

panda.export(
    ref,
    "handlebar_ref",
    label="38mm handlebar & switch housing (ref)",
    reference=True,
)

# Hardware declarations (1x M4x20 socket head cap screw + 1x M4 hex nut on front pinch ear)
screw_id = f"screw.socket_head.M4x{SCREW_L:g}"
seat_z = EAR_TOP_Z - CB_DEPTH
upper_shank_depth = EAR_Z_T - CB_DEPTH
grip_total = upper_shank_depth + PINCH_GAP + EAR_Z_T - NUT_DEPTH
panda.hardware(
    screw_id,
    1,
    parts=["horn_trigger"],
    points=[(0.0, BOLT_Y, seat_z)],
    note="Pinches the front 38 mm collar slot closed around the handlebar",
    fit=dict(
        depth=upper_shank_depth,
        axis=(0, 0, 1),
        head=True,
        grip=grip_total,
        mate="nut.hex.M4",
    ),
)

panda.hardware(
    "nut.hex.M4",
    1,
    parts=["horn_trigger"],
    points=[(0.0, BOLT_Y, EAR_BOT_Z)],
    note="Captive hex nut in lower front pinch ear",
    fit=dict(depth=NUT_DEPTH, axis=(0, 0, -1), x_dir=(1, 0, 0)),
)

# Requirements & checks
panda.requirement("Handlebar clamp bore", BAR_D, ">=", 34.0, "mm", "user")
panda.requirement("Clamp & arm width", CLAMP_W, ">=", 11.0, "mm", "PLA strength")
panda.requirement("Contact finger reach", FINGER_LEN, ">=", 16.0, "mm", "drawing")
panda.requirement("Spacer standoff", SPACER_THICKNESS, ">=", 1.5, "mm", "est.")
panda.min_wall("horn_trigger", 1.5)
panda.interference(ht, sp)
