---
name: smooth-joints
description: Make parts that look like one molded or forged piece where features meet (a rod flattening into a tab, an arm growing out of a hub, a block on a boss, a handle meeting a body). Load before modeling any part built from several unioned or lofted pieces.
---
# Smooth joints

Bad joints come from building a part as separate pieces (sweep + loft + extrude)
and gluing them together. They show as creases, twists, dents, lips where sizes
do not quite match, and seam lines. Build the shape so there is no joint, or
round the joint you cannot avoid.

## 1. Cross-section that changes along a path: sweep_morph

A round rod that flattens into a drilled tab, a handle that thickens, a tube
that turns into a square socket. Make it ONE solid with `sweep_morph`, never as
sweep + loft + extrude unioned together.

```python
from panda import sweep_morph
path = FilletPolyline((-8, 0, 20.9), (22, 0, 20.9), (46, 0, 2.54), (90, 0, 2.54), radius=12)
L = path.length
rod = Circle(ROD_D / 2)
tab = RectangleRounded(TAB_W, TAB_T, 1.5)          # round the corners, r >= 0.5
striker = sweep_morph(path, [
    (0, rod),
    (66 / L, rod),      # hold round until here (a straight run after the bend)
    (80 / L, tab),      # fully flat from here
    (1, tab),
])                      # up=(0, 0, 1): the profile's local Y points up, X sideways
striker -= Pos(hole_x, 0, 0) * Cylinder(HOLE_D / 2, 20)   # holes after
```

- Keys are (t, profile): t is 0..1 along the path (distance / path.length).
  Repeat a profile to hold it. The change between keys eases in and out, so
  it meets the held sections tangentially.
- Put every change on a straight run of the path, not on a bend. The helper
  warns when you don't; a change on a bend leaves a dent.
- Make the change 1 to 2 times the larger section dimension long. Shorter
  looks pinched.
- The path is the section's centre line. When a flat tab must sit on z=0, end
  the path at z = TAB_T / 2.
- Profiles are 2D shapes drawn around the origin: Circle, Ellipse,
  RectangleRounded, SlotOverall, or make_face(...). Never lofting a Circle to
  a Rectangle directly: different edge counts twist the surface.

## 2. Features that grow out of a body: blend

An arm out of a hub, a boss on a plate, a rib on a wall, a block on a round
base. Union them with `blend`: it unions and rounds only the edges where the
pieces meet.

```python
from panda import blend
body = blend(hub, arm, 2.0)          # radius in mm
body = blend(body, boss, 1.5)        # chain for more features
# then fillet the outer edges as usual
```

- Sink features into the body (0.5 mm or more of overlap). Pieces that only
  touch, or are tangent, give slivers and seam lines.
- Avoid overhangs at the joint: a block hanging over the edge of a cylinder
  leaves an edge that cannot be rounded. Trim the block to the cylinder
  (`block & Cylinder(...)`) or make the cylinder bigger.
- Read the [blend] line. It says how many joint edges it rounded and at what
  radius. If it left edges sharp, fix the geometry, do not ignore it.
- Joint radius: 1 to 3 mm for printed parts, about the wall thickness. Cast or
  molded parts look right at 0.5 to 1 times the thinner wall.

## 3. Prefer one profile over many pieces

- An L-bracket, a clip or a hook is one sketch extruded or one sweep, not boxes
  glued together. Draw the outline with Polyline / FilletPolyline and offset
  it (see the system prompt's sheet-metal recipe).
- A turned part (knob, pin, bushing, ball end) is one revolve of its half
  profile, including the neck between diameters. Do not stack cylinders.
- A plate outline with rounded ears is one sketch: union 2D shapes in
  BuildSketch, then extrude once.
- Fillet the vertical edges of a 2D outline in the sketch (fillet(sketch.vertices(), r))
  before extruding. That is more reliable than filleting the 3D edges after.

## 4. Check

- Render each joint up close: render(focus={"at": [x, y, z], "size": 25},
  views=["iso", "front"]). Look for creases, steps, twists, dents and lines
  across a surface that should be one face.
- Watch for a sharp concave corner where two pieces meet, and for a lip where
  two sections almost but don't quite match in size.
- export() already merges split coplanar faces. A seam line that is still
  visible means the surfaces really do differ. Rebuild that region with 1–3.
