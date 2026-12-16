import panda
from params import (
    BOX_W, BOX_D, BOX_H, WALL, DRAFT, LID_GAP, HINGE_Z,
)

shapes = panda.parts("box", "lid")
panda.export(shapes["box"], "box", label="Box", material="ABS", process="molding")
panda.export(shapes["lid"], "lid", label="Lid", material="ABS", process="molding")

# == Moulding DFM checks (pull along +Z, draft >= 1 deg) ==
panda.dfm("box", "molding", pull=(0, 0, 1), draft=1.0, strict=True)
panda.dfm("lid", "molding", pull=(0, 0, 1), draft=1.0, strict=True)

# == Tolerances & GD&T (ABS commercial moulding, ISO 2768-m / DIN 16742 TG5) ==
panda.general_tolerance("m")

# Box datums & critical mating dimensions (measured at rim Z = BOX_H)
box_in_x = BOX_W - 2 * WALL
box_in_y = BOX_D - 2 * WALL
lip_x = box_in_x - 2 * LID_GAP
lip_y = box_in_y - 2 * LID_GAP

panda.datum("box", "A", "Bottom face (Z = 0)")
panda.datum("box", "B", "Rear outer wall (hinge side)")
panda.tolerance("box", "Inner opening width X (at rim)", box_in_x, 0.15)
panda.tolerance("box", "Inner opening depth Y (at rim)", box_in_y, 0.15)
panda.tolerance("box", "Nominal wall thickness", WALL, 0.10)
panda.gdt("box", "Rim parting face", "flatness", 0.20)

panda.datum("lid", "A", "Parting rim face (Z = BOX_H)")
panda.datum("lid", "B", "Hinge rear face")
panda.tolerance("lid", "Locating lip outer width X (at rim)", lip_x, 0.15)
panda.tolerance("lid", "Locating lip outer depth Y (at rim)", lip_y, 0.15)
panda.tolerance("lid", "Nominal wall thickness", WALL, 0.10)
panda.gdt("lid", "Parting rim face", "flatness", 0.20)

# == Tolerance stack-ups for lid-to-box gap ==
# 1) Total X clearance (sum of left + right gaps): Box inner X - Lid lip X
panda.stackup(
    "Lid-to-box total X gap",
    [
        ("Box inner opening X", box_in_x, 0.15, -0.15, 1),
        ("Lid locating lip X", lip_x, 0.15, -0.15, -1),
    ],
    min=0.20,
    max=1.40,
)

# 2) Per-side X clearance (centered, including ±0.10 mm hinge lateral play)
panda.stackup(
    "Lid-to-box per-side X gap",
    [
        ("Box inner half-width X/2", box_in_x / 2, 0.075, -0.075, 1),
        ("Lid lip half-width X/2", lip_x / 2, 0.075, -0.075, -1),
        ("Hinge lateral play", 0.0, 0.10, -0.10, -1),
    ],
    min=0.10,
    max=0.70,
)

# 3) Total Y clearance (sum of front + rear gaps): Box inner Y - Lid lip Y
panda.stackup(
    "Lid-to-box total Y gap",
    [
        ("Box inner opening Y", box_in_y, 0.15, -0.15, 1),
        ("Lid locating lip Y", lip_y, 0.15, -0.15, -1),
    ],
    min=0.20,
    max=1.40,
)

# 4) Per-side Y clearance (centered, including ±0.10 mm hinge pin radial play)
panda.stackup(
    "Lid-to-box per-side Y gap",
    [
        ("Box inner half-depth Y/2", box_in_y / 2, 0.075, -0.075, 1),
        ("Lid lip half-depth Y/2", lip_y / 2, 0.075, -0.075, -1),
        ("Hinge pin radial play", 0.0, 0.10, -0.10, -1),
    ],
    min=0.10,
    max=0.70,
)

# == Joint, hardware & checks ==
panda.joint(
    "hinge", "box", "lid",
    kind="revolute",
    origin=(0, -BOX_D / 2, HINGE_Z),
    axis=(1, 0, 0),
    range=(0, 120),
    rest=0,
    label="Lid hinge",
)
panda.motion_check("hinge", steps=8)
panda.hardware("Hinge pin", 1, spec="2 mm steel rod, 58 mm")
panda.hardware("Rubber foot", 4, spec="8 mm round")
panda.min_wall("box", 1.5)
panda.min_wall("lid", 1.5)
panda.requirement("Single solid box", len(shapes["box"].solids()) == 1, "is", True, "", "molding")
panda.requirement("Single solid lid", len(shapes["lid"].solids()) == 1, "is", True, "", "molding")
