---
name: engineering
description: Design from requirements (loads, envelope, mating parts, material, process), use standard fasteners, bearings and ISO fits, size load-bearing features with hand calculations, design around attached STEP models, and make dimensioned drawings. Load for any functional part, anything with screws, bearings, shafts or loads, any attached STEP file, and any request for drawings or non-FDM manufacturing.
---
# Engineering workflow

## 1. Requirements first
Before modeling, write a `## Requirements` table in notes.md: one row per need,
with a number, unit and where it came from (user, mating part, standard, assumed).

| Requirement | Target | Source |
| --- | --- | --- |
| Fits printer bed | <= 220 x 220 x 250 mm | user's printer |
| Holds load at tip | 50 N, safety factor >= 2 | user |
| Mounts to 2020 extrusion | 2x M5, 20 mm pitch | extrusion standard |

Ask only when a missing number changes the design (load, envelope, mating
part); otherwise assume a sensible value, mark it (assumed) and say so.

Check every requirement in model.py, after the parts exist:

```python
from panda import requirement
size = bracket.bounding_box().size
requirement("Fits printer bed X", size.X, "<=", 220, "mm", "user")
requirement("Tip load safety factor", r["sf"], ">=", 2, "", "user")
requirement("Clears the motor", clearance(bracket, motor), ">=", 0.5, "mm")
requirement("Single printable solid", len(bracket.solids()) == 1, "is", True)
```

The app shows the pass/fail list on drawings. A
failing requirement is a bug: fix the design, or tell the user plainly which
requirement cannot be met and why. Never edit a target to make it pass.

## 2. Standard parts: look them up, never estimate
```python
from standards import metric, unified, bearing, fit, material
m5 = metric("M5")          # .clearance["normal"] 5.5, .tap_drill 4.2, .head {"d": 8.5, "height": 5}
m5.counterbore             # {"d": 10.0, "depth": 5.4, "hole": 5.5}
m5.nut                     # {"across_flats": 8.0, "across_corners": 9.24, "height": 4.7}
m5.capacity("8.8", sf=2)   # allowable tension / shear in N
unified("1/4-20")          # tripod and US hardware, values in mm (.inch for inches)
b = bearing("608ZZ")       # bore 8, od 22, width 7; b.housing() pocket for a printed press fit
fit("H7/g6", 8)            # machined fits: hole/shaft limits and clearance range
```
Write these into model.py constants with a (standard) or (ISO ...) source tag, for
example `HOLE_D = 5.5  # [mm] M5 clearance hole (ISO 273)`. For printed holes
add the printing allowance from the system prompt and say so in the comment.
Nut traps: across_corners + 0.3 for the hexagon, nut height + 0.2 for depth.
Threads printed in plastic: use metric pitches from metric(), coarse threads,
and at least 0.3 mm radial clearance; say in the summary that they were not
test-printed.

## 3. Size what carries load
```python
from calcs import rect, circle, tube, cantilever, simply_supported, mass_properties
r = cantilever(F=50, L=60, section=rect(b=20, h=6), material="PETG", layers="across")
```
`layers="across"` when the bending stress pulls printed layers apart (an arm
printed standing up). Aim for safety factor 2 to 3 on printed parts (4 or more
when failure hurts someone). These formulas ignore stress concentrations: put
fillets at loaded inside corners. Report the load case, stress, deflection and
safety factor in the summary with "hand calculation, not FEA".

Pass material= and process= to export() so the title block and mass are right:
`export(bracket, "bracket", material="PETG", process="FDM")`.
Materials: PLA, PETG, ABS, ASA, PA12, PC, TPU, PMMA, AL6061, AL7075, STEEL1018, SS304.

## 4. Designing around an attached STEP model
The user's message says where the file is. Load it once, place it in the design's
frame, and export it as a reference:

```python
from panda import load_step, holes
motor = load_step("refs/nema17.step")
motor = Pos(-motor.bounding_box().center().X, 0, 0) * motor   # move it where it belongs
for h in holes(motor): ...                                       # real hole positions and bores
export(motor, "motor", reference=True)
```
Take every mating dimension from the STEP geometry (holes(), bounding_box(),
faces), never from photos. Check clearance() and interference() against it.

## 5. Other processes
- Laser cut: flat parts of one thickness (sheet stock 3, 4.5 or 6 mm). Model as
  an extruded 2D profile; inside corners need no fillet but tabs and slots need
  0.1 to 0.2 mm kerf allowance. The user exports DXF from the Export menu.
- CNC / machined: inside corners need a radius >= tool radius (3 mm is safe),
  no undercuts, holes at standard drill sizes; put fits on the drawing.
- Sheet metal: constant thickness, bend radius >= thickness, holes >= 2 x
  thickness from bends.
- Injection moulding: even walls (1–4 mm), draft on every wall along the pull
  (1° or more), no undercuts, inside corners rounded.

Check any part that isn't printed with panda.dfm after export. It measures the
B-rep for its process and records a requirement:

```python
panda.dfm("bracket", "cnc")                       # tool_radius=1.0, min_wall=0.8 ...
panda.dfm("cover", "sheet")                       # thickness and bend radius measured
panda.dfm("housing", "molding", pull=(0, 0, 1), draft=1)
```
Each finding prints with where it is ([dfm] bracket ERROR inside corners ...
(at [x, y, z])). Fix errors in the geometry; explain any warning you leave.

## Tolerances, fits and stack-ups
Machined and moulded parts get tolerances where they matter; everything else
falls under the general class on the drawing.

```python
panda.general_tolerance("m")                      # ISO 2768 f / m / c / v
panda.fit("H7/g6", 8, hole=("frame", "pin bore"), shaft=("pin", "pin"))
panda.tolerance("frame", "slot width", 6, 0.1)    # 6 ±0.1
panda.tolerance("frame", "boss height", 12, 0, -0.05)   # 12 +0/−0.05 (signed deviations)
panda.datum("frame", "A", "bottom face")
panda.gdt("frame", "pin bore", "position", 0.05, "A B", diameter=True)
panda.stackup("Lid side gap", [("Box inside", 60, 0.1), ("Lid plug", 59.4, 0.1, -0.1, -1)], min=0.1)
```
They go into each part's TOLERANCES table on its drawing. A stack-up sums the
dimensions that make a gap (direction -1 takes away from it), checks the worst
case as a requirement and prints the RSS range. Use one wherever several
parts' tolerances decide a fit: a lid in a box, a shaft through two bearings.

## 6. Drawings
When the user wants drawings, or the part is made by anything but FDM, run:

```
python -W ignore -m drawing --title "Motor bracket" --png
```
It writes out/drawings/<part>.pdf/.dxf/.png with third-angle views, measured
features, sections, shaded isometrics, the tolerance table and each part's
number and revision (the app keeps them; a revision moves on when a saved
version changes the part). Multi-part drawings.pdf starts with exploded views
and parts lists.
Inspect assembly-1.png when present and any additional feature sheets. Check the PNG with
view_image and fix the model if a view reveals a problem. The user can also
export drawings from the Export menu at any time.

## Printability and print orientation
For printed parts, run printing.check("part") after export: it reports supports, bed contact, thin walls, grams, hours and cost for the exported print_pose. For load-bearing parts, choose print_pose with printing.orient("part", study=..., minimum_ratio=...) (see the simulation skill). Layers are about 30–50% weaker across than along, so the load path should run along layers. Record the result as a requirement, for example requirement("Support volume", c["supportMM3"], "<=", 500, "mm3").


File formats: the user exports from the Export menu: STL (print), 3MF (one slicer plate with every part, colours), STEP, IGES and BREP (exact solids for SOLIDWORKS, Fusion 360, Onshape, Inventor, FreeCAD, Rhino, CAM), glTF/GLB (web, slides, AR; metres), OBJ and PLY (meshes), and Drawings (PDF + DXF). To write them yourself: python -m convert export --fmt iges|brep|3mf|obj|ply|glb --parts a,b --out out/export/<fmt>. Attached IGES, BREP and FreeCAD (.FCStd) files arrive converted to STEP, and 3MF, OBJ, PLY, glTF and OFF meshes to STL (python -m convert import <file> does the same). Native SOLIDWORKS (.SLDPRT), Fusion (.f3d), Inventor, CATIA, Creo and NX files cannot be opened: ask for a STEP export (every one of those tools writes STEP), and for a Rhino .3dm ask for STEP or IGES.
