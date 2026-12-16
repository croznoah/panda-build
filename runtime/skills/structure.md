---
name: structure
description: How to lay out a design with params.py, one file per part, cached rebuilds, robust fillets, tested features (threads, screw holes, nut traps, inserts, snap hooks, gears, knurls, text), joints with motion checks, hardware lists and wall checks. Load before writing model.py for any design with more than one part or any moving, threaded or fastened feature.
---
# Layout
params.py        every key dimension, in sections; the user edits these in the Parameters panel
parts/<name>.py  one file per exported part, with build() returning the solid in assembled position
model.py         assembles: builds the parts (cached), exports, joints, checks

## params.py (the panel reads it, so the comments matter)
"""Hinged parts box."""
# == Main ==
BOX_W = 80.0  # [mm] Box width (50..160)
WALL = 2.0  # [mm] Wall thickness (1.2..4)
# == Hinge ==
KNUCKLES = 3  # [count] Hinge knuckles (2..7)
HINGE_ANGLE = 110.0  # [deg] Lid opening angle (90..180)
HINGE_Z = BOX_H + HINGE_D / 2  # worked out: shown read-only
- Section comments: "# == Name ==" (or "# --- Name ---"). Put the 4 to 8 values a user is most likely to change in the first section, "Main".
- Comment: [unit] Short name (min..max) then the source: # [mm] Rod diameter (6..12) drawing. The short name is the row label, so keep it under 30 characters, plain English, no value in it.
- Values the user may change are plain numbers. Anything computed from others is an expression; the panel shows it read-only.
- Integers stay integers (KNUCKLES = 3, not 3.0). Ranges are the values the design still builds and works across.
- Test the ranges before you finish: python -W ignore -m sweep builds the design at each range's ends (in parallel, about a second a build) and prints the ones that break a check, split the part or fail to build, with the value where they stop working. Fix the design so the range holds, or narrow the range to what works. The app runs the same check and shows the user ranges that don't hold.
- Comment worked-out values too (# [mm] Hinge axis height): the comment is the row label. Without one the panel spells the name out (BOX_D reads "Box depth"), which can guess wrong.
- Only numbers here. Strings, tuples and shapes go in the part files.

## parts/<name>.py
from build123d import *
from params import BOX_W, BOX_D, BOX_H, WALL     # import exactly what the part uses
import panda

def build():
    outer = Pos(0, 0, BOX_H / 2) * Box(BOX_W, BOX_D, BOX_H)
    shell = outer - Pos(0, 0, BOX_H / 2 + WALL) * Box(BOX_W - 2 * WALL, BOX_D - 2 * WALL, BOX_H)
    return panda.fillet(shell, shell.edges().filter_by(Axis.Z), 3)
- Import names from params (from params import X), not "import params": the cache tracks which values each part uses, and the panel highlights a part when the user hovers one of its values.
- Shared helpers go in their own module (parts/_common.py or helpers.py); a change there rebuilds the parts that import it.
- Data files a part reads (a DXF outline, a CSV) are tracked too when the path is a string literal in the file.

## model.py
import panda
from params import BOX_D, HINGE_Z

shapes = panda.parts("box", "lid")          # builds changed parts in parallel, the rest come from cache
panda.export(shapes["box"], "box", label="Box", print_pose=...)
panda.export(shapes["lid"], "lid", label="Lid", print_pose=...)
- The export name matches the part file name, so the panel knows which file makes which part.
- For Push/Pull, link outer flat faces to plain millimetre parameters at export. Use assembly axes before print_pose. For a box centred on X with its bottom on Z=0, pass face_params={"+x": ("BOX_W", 0.5), "-x": ("BOX_W", 0.5), "+z": ("BOX_H", 1)}. Each pair gives the parameter name and outward face travel in mm per unit increase. A fixed bottom gets no entry. Omit curved surfaces, interior faces, and any link whose rate is uncertain.
- group="Hinge" puts a part in a subassembly: the parts list folds each group, the BOM keeps them together. Give designs with more than about 6 parts groups.
- Export repeated parts once per placement, moved: for i, x in enumerate(xs): panda.export(foot.moved(Location((x, 0, 0))), f"foot_{i}", group="Feet"). Copies of a solid (moved or rotated, not mirrored) are counted together: one BOM row with the quantity, one row in the parts list.
- panda.part("arm", length=90) builds one part with build(length=90) for variants.
- Output says "[part] arm: cached" or "built in 1.4 s". A rebuild after a small change should rebuild only the part you touched.

# Details that do not fail
- panda.fillet(shape, edges, radius) and panda.chamfer(shape, edges, length): try the size, then smaller sizes down to a quarter, then edge by edge; anything left sharp prints a [warning] and the model still builds. Read the warnings and fix the ones that matter. Pass min_radius= to stop earlier.
- Select edges by what made them, not by sort order:
  new = panda.new_edges(after, before)               # edges a boolean created (where a boss meets a plate)
  panda.edges_near(shape, (x, y, z), distance=0.5)   # edges through a point you know
  panda.faces_facing(shape, (0, 0, 1))               # faces pointing up
  Never pick edges with sort_by(...)[-1] or group_by(...)[-1]: it selects a different edge as soon as a dimension changes.
- Fillet before cutting small features; fillet the union seam with new_edges right after the union.

# Tested features
from features import *
threaded_rod("M8", 30)                       # printable external thread, chamfered ends
body -= Pos(x, y, top) * thread_cutter("M8", 12)        # matching internal thread (goes down from z=0)
body -= Pos(x, y, top) * screw_hole("M4", 10, head="countersunk")   # or head="socket" or None
body -= Pos(x, y, z) * nut_trap("M3", 3)                # hex pocket, slot= for a side-loaded slot
boss, hole = insert_boss("M3", 8)            # heat-set insert boss: add boss, cut hole
snap_hook(length=14, thickness=1.6, width=8, undercut=1.0)
knurl(30, 12); spur_gear(module=1.5, teeth=20, thickness=8, bore=5)
emboss_text(lid, "OPEN", at=(0, 0, 3), cut=True)
Reference hardware to show in assemblies (export with reference=True): screw("M4", 16), nut("M4"), washer("M4"), bearing_body("608").
Threads under M6 print poorly: use screw_hole plus a nut trap or an insert instead, and say why.

# Assemblies
panda.joint("hinge", "box", "lid", kind="revolute", origin=(0, -BOX_D / 2, HINGE_Z), axis=(1, 0, 0), range=(0, 110), label="Lid hinge")
panda.joint("drawer", "frame", "drawer", kind="slider", axis=(0, -1, 0), range=(0, 80))
panda.motion_check("hinge")        # sweeps the range; prints and saves where parts collide and the closest approach
panda.joint("gear_b", "frame", "gear_b", kind="revolute", origin=(30, 0, 5), axis=(0, 0, 1), range=(-720, 720), follows="gear_a", ratio=-0.5)  # coupled: turns with gear_a
panda.hardware("M3 x 8 socket screw", 4, spec="ISO 4762")
panda.hardware("Magnet", 2, spec="6 x 3 mm N52", note="glue in")
- Parent and child are export names. The axis follows the right-hand rule: check with render after posing, or read motion_check, that positive values open the part away from its parent.
- The user moves joints and explodes the assembly in the viewer; motion_check's clashes show in red on the slider. A clash is a design bug: fix the geometry or the range, not the check.
- follows= and ratio= couple a joint to another (gears, a cam and its follower, linkages): the user drives the leader and the follower moves with it, and motion_check on the leader checks both.
- List every bought part with hardware(): it is the user's bill of materials.

# Checks the user can trust
panda.min_wall("box", 1.6)                       # thinnest wall of the exported part, as a requirement
panda.requirement("Lid opens to", 110, ">=", 100, "deg", "user")
- Requirement names are what the user reads. In your final reply quote each requirement by its exact name with the value it measured; the app checks your reply against out/requirements.json and sends it back if they disagree.
- If a check fails, say so. Do not describe a failing check as passing or "close enough".
