---
name: structure
description: How to lay out a design with params.py, one file per part split into cached features, selection by feature, the change report, robust fillets, tested features (threads, screw holes, nut traps, inserts, snap hooks, gears, knurls, text), joints with motion checks, hardware lists and wall checks. Load before writing or changing the parts of any design with more than one part, a part with more than a few features, or any moving, threaded or fastened feature.
---
# Layout
params.py        every key dimension, in sections; the user edits these in the Parameters panel
parts/<name>.py  one file per exported part: features chained by build(), returning the solid in assembled position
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
- On a new design, test the ranges before you finish: python -W ignore -m sweep builds the design at each range's ends (in parallel, about a second a build on simple parts, much longer on filleted ones) and prints the ones that break a check, split the part or fail to build, why, and the range that works. Fix the design so the range holds, or narrow the range to what works. When changing a design, check only the ranges you added or changed: python -W ignore -m sweep --names A,B. The app checks every range after each turn, shows the user the ones that don't hold, and tells you on the next message.
- Comment worked-out values too (# [mm] Hinge axis height): the comment is the row label. Without one the panel spells the name out (BOX_D reads "Box depth"), which can guess wrong.
- Only numbers here. Strings, tuples and shapes go in the part files.

## Interfaces: sizes two files share live in params.py
# == Interfaces ==
INNER_W = BOX_W - 2 * WALL  # [mm] Box opening width
LIP_W = INNER_W - 2 * LID_GAP  # [mm] Lid lip width
- Any size used by two files (a mating fit, a hole pattern, a hinge axis) is one worked-out value here, imported by every file that uses it, model.py's checks included. Never work it out again in a part file: two copies drift apart and the fit breaks silently.

## parts/<name>.py: a chain of features
from build123d import *
from params import BOX_W, BOX_D, BOX_H, WALL, INNER_W, CORNER_R     # import exactly what the part uses
import panda

@panda.feature
def shell():
    """Outer walls and floor."""
    outer = extrude(RectangleRounded(BOX_W, BOX_D, CORNER_R), BOX_H)
    return outer - Pos(0, 0, WALL) * extrude(RectangleRounded(INNER_W, BOX_D - 2 * WALL, CORNER_R - WALL), BOX_H)

@panda.feature
def hinge_lugs(shape):
    """Knuckles on the back wall."""
    return shape + ...

@panda.feature
def seam_fillets(shape):
    return panda.fillet(shape, panda.edges_between(shape, "hinge_lugs", "shell"), 1)

def build():
    return panda.chain(shell, hinge_lugs, seam_fillets)
- One feature per thing a user might ask to change: a pocket, a boss pattern, the lip, the rim fillets. Name it plainly (snake_case); give it a one-line docstring. Keep each under about 40 lines. The first feature takes no argument; each later one takes the solid so far and returns the next.
- Each feature is cached on its own: an edit rebuilds that feature and the ones after it, nothing before. Order them so the features most likely to change come late (fillets and chamfers last).
- Every face remembers the feature that made it. Clicks on the model name the feature and its lines, and the selectors below pick by feature, so they stay right when sizes change.
- A part of a few lines may keep a plain build(). Split anything longer than about 60 lines into features.
- Import names from params (from params import X), not "import params": the cache tracks which values each feature uses, and the panel highlights a part when the user hovers one of its values.
- Shared helpers go in the part file (a function the features call) or their own module (parts/_common.py); a change to a helper rebuilds only the features that call it.
- Data files a part reads (a DXF outline, a CSV) are tracked too when the path is a string literal in the file.
- No numbers that are dimensions in part files: name them in params.py or work them out from parameters. Comments say why, never the values (values in comments go stale).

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
- Output says "[part] arm: cached" or "built in 1.4 s", and "[features] arm: body, lip cached · fillets rebuilt" when a chain resumed. A rebuild after a small change should rebuild only the part and features you touched.

# What each run tells you
- [changes] after each run compares with the last good run, part by part and feature by feature: "lid: lip: 4 faces moved · size Z +1.00 mm", "box: unchanged". After an edit, check it against what was asked. A part or feature that changed and should not have is a bug: fix it or say why. A refactor (splitting build() into features, renaming, moving code) must say "rebuilt, no geometry change".
- [export] ends with "one valid solid, watertight mesh" or what is wrong. [print] gives each new or changed printed part's bed contact, support volume, thinnest wall and weight in its print_pose. Both are measured: no separate printing.check or trimesh script is needed unless you are comparing orientations.
- [lint] lines flag habits that break small edits: position-based selection, numbers that should be parameters, comments with values, long functions, sizes worked out in two files. Fix them in the code you touch.
- out/design_map.md lists every part's features with their line ranges, docs and parameters, then joints and checks. Read it first on a design you didn't just write, then open only the lines you need.

# Details that do not fail
- panda.fillet(shape, edges, radius) and panda.chamfer(shape, edges, length): try the size, then smaller sizes down to a quarter, then edge by edge; anything left sharp prints a [warning] and the model still builds. Read the warnings and fix the ones that matter. Pass min_radius= to stop earlier.
- Select edges by what made them, not by place or order. Inside a feature:
  panda.edges_between(shape, "boss", "plate")         # where faces of two features meet: the seam to fillet
  panda.edges_of(shape, "pocket")                     # every edge of a feature's faces (its rim and floor)
  panda.faces_of(shape, "lip")                        # the faces a feature made
  panda.faces_of(shape, "cap", facing=(0, 0, 1)).edges()   # the outline of the cap's top
  Anywhere:
  panda.new_edges(after, before)                      # edges a boolean created
  panda.edges_near(shape, (x, y, z), distance=0.5)    # edges through a point you know
  panda.faces_facing(shape, (0, 0, 1))                # faces pointing up
  panda.sharp_edges(shape, exclude="bolt_hole")       # corners not yet rounded (skip a feature's edges with exclude)
  Combine with build123d filters to narrow by kind: panda.edges_of(shape, "pocket").filter_by(GeomType.CIRCLE).
  Never filter_by_position, sort_by(...)[-1], group_by(...)[-1] or bounding-box tests: they select other edges as soon as a dimension changes.
- A face lying on the same surface as an earlier feature's face belongs to the earlier feature (a pocket floor flush with the base). Put a fillet in its own feature after the ones it joins so edges_between can name both sides.
- edges_between(shape, a, b, kind="concave") keeps only inside corners (the seams to fillet), kind="convex" only outside edges.
- Repeated pieces in one feature: tag each one so a click names it and you can select it alone:
  shape -= panda.tag(Pos(x, y, 0) * Cylinder(r, 50), f"hole_{i + 1}")
  panda.faces_of(shape, "holes", tag="hole_3")
- A mirror or pattern feature makes copies; a click on a copy says which feature made the original. Change the original unless only the copy should change.
- An imported STEP (a vendor part, a customer's model) is one feature: @panda.feature def body(): return import_step("refs/housing.step"). Every imported face belongs to body, so pick its geometry with faces_facing, edges_near or a face's own size, and put each change in a later feature (pocket, bosses, fillets) that the selectors can name.
- "Round all the sharp edges": one last feature, panda.fillet(shape, panda.sharp_edges(shape, exclude=[...]), r), leaving out the features whose edges must stay sharp (screw seats, nut pockets, mating faces). To prove none are left, check len(panda.sharp_edges(panda.state("part"), exclude=[...])) == 0: it takes a second. Never compare every edge with every face in Python; that takes seconds per part on every run.
- Trying a selector in a script: s = panda.state("lid", upto="hinge_lug") gives the part after that feature (from the cache), and the selectors then work on s. Several parts loaded with panda.state each keep their own features. Edit params.py to try other values; assigning params.X in a script does not reach the parts.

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

# Signatures
Exact for this install (tests compare them with the code), so use them without inspecting the modules. Tools to cut sit on z=0 and go down; solids to add start at z=0 and go up.
panda.export(shape, name, print_pose=None, color=None, reference=False, label=None, material=None, process=None, group=None, face_params=None)
panda.requirement(name, value, op, target, unit='', source='')   # op <=, <, >=, >, ==, between (target=(lo, hi)); "is" for True/False and for names: ("Material", MAT, "is", "PETG")
panda.min_wall(name, minimum, label=None, samples=1500)   # mm; name is an export; records the requirement itself
panda.clearance(a, b, name_a='a', name_b='b')   # mm between two shapes, 0 when they touch or overlap
panda.interference(a, b, name_a='a', name_b='b', tolerance=0.01)   # mm3 of overlap
panda.joint(name, parent, child, kind='revolute', origin=(0, 0, 0), axis=(0, 0, 1), range=(0, 90), rest=0.0, label=None, follows=None, ratio=1.0)   # kind revolute or slider
panda.motion_check(name, steps=12, ignore=(), tolerance=0.5, refine=3)   # {"clear": bool, "clashes": [...], "min_gap": mm}; ignore= exports meant to touch
panda.hardware(name, qty=1, spec=None, note=None, *, parts=(), points=(), dimensions=None, fit=None)
panda.holes(shape, min_d=0.5, max_d=200)   # [{"d", "kind": "hole" or "boss", "axis", "at", "length"}]
panda.blend(a, b, radius=1.0, min_radius=0.3)   # a + b with the joint rounded
features.screw_hole(spec, depth, head='socket', fit='normal', printed=True, head_depth=None)   # head recess at the top, inside depth; head socket, countersunk or None; printed adds 0.2 mm
features.nut_trap(spec, depth, clearance=0.2, slot=0.0, axis_hole=True, through=10.0)   # flats along Y, slot runs along +X, axis_hole goes on below for through mm
features.insert_boss(spec, height, wall=None)   # (boss to add, hole to cut)
features.snap_hook(length, thickness, width, undercut, lead_angle=30, return_angle=90, tip=None)   # root at y=0, beam along +Y, catch up +Z
features.knurl(diameter, height, pitch=1.6, depth=0.5)
features.screw(spec, length, head='socket')
features.nut(spec)
features.washer(spec)
printing.check(part, build='auto', *, material='PETG', infill=20, walls=3, layer=0.2, nozzle=0.4, overhang=45, min_wall=None, bed=(256, 256, 256), price_per_kg=None, samples=1500)   # only for a requirement or another direction ("+X"); {"supportMM3", "bedContactMM2", "overhangMM2", "minWallMM", "heightMM", "grams", "hours", "cost", "issues"}
calcs.rect(b, h)   # section; also calcs.circle(d), calcs.tube(D, d)
calcs.cantilever(F, L, section, material, layers='along')   # N, mm; {"stress_MPa", "deflection_mm", "safety_factor"}; calcs.simply_supported takes the same
standards.metric(spec)   # .d .pitch .tap_drill .clearance["normal"] .head["d", "height"] .nut["across_flats", "across_corners", "height"] .washer["inner", "outer", "thickness"]
catalog.cutter(item, depth=None, *, allowance=0, groove=None)   # item is a catalog ID
build123d, rounding a 2D profile before extruding it: face = Polygon(*pts, align=None).face(); face = face.fillet_2d(radius, [v for v in face.vertices() if ...]) (or chamfer_2d(d1, d2, vertices)). faces_of, edges_of and edges_between work only inside a feature, not in build() or a helper called before the chain.

# Assemblies
panda.joint("hinge", "box", "lid", kind="revolute", origin=(0, -BOX_D / 2, HINGE_Z), axis=(1, 0, 0), range=(0, 110), label="Lid hinge")
panda.joint("drawer", "frame", "drawer", kind="slider", axis=(0, -1, 0), range=(0, 80))
panda.motion_check("hinge")        # sweeps the range; prints and saves where parts collide and the closest approach
panda.joint("gear_b", "frame", "gear_b", kind="revolute", origin=(30, 0, 5), axis=(0, 0, 1), range=(-720, 720), follows="gear_a", ratio=-0.5)  # coupled: turns with gear_a
- Parent and child are export names. The axis follows the right-hand rule: check with render after posing, or read motion_check, that positive values open the part away from its parent.
- The user moves joints and explodes the assembly in the viewer; motion_check's clashes show in red on the slider. A clash is a design bug: fix the geometry or the range, not the check.
- follows= and ratio= couple a joint to another (gears, a cam and its follower, linkages): the user drives the leader and the follower moves with it, and motion_check on the leader checks both.
- Only if the design requires hardware, load skill hardware and declare each in model.py with panda.hardware using its catalog ID.

# Checks the user can trust
panda.min_wall("box", 1.6)                       # thinnest wall of the exported part, as a requirement
panda.requirement("Lid opens to", 110, ">=", 100, "deg", "user")
- Requirement names are what the user reads. In your final reply quote each requirement by its exact name with the value it measured; the app checks your reply against out/requirements.json and sends it back if they disagree.
- If a check fails, say so. Do not describe a failing check as passing or "close enough".
