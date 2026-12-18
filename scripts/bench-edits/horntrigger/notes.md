# HornTrigger — 38 mm Pinch-Collar Revision

## Current revision: spring root and thumb paddle
- Source: annotated side-view screenshot (`refs/user-01-9531.jpg`); arrows give directions, not dimensions. Move the spring root to the pinch-ear side of the collar (−35° from the crown); the spring now spans over the collar. Move the thumb paddle +34 mm along Y at its datum and +10 mm along Z at its lobe center and bottom. The arrow amounts are design estimates.
- Keep `ARM_REAR_Y=40.8 mm`, 38 mm clamp bore, existing M4 hardware, finger pin location, and 4 mm spacer. The arm and paddle are part of the same solid. Side-down print pose retained.
- Current body wall check: 2.283 mm vs. 1.5 mm minimum. Checked individual endpoints of the eight revised/affected spring and paddle parameter ranges. The prior 15 N simulation is for a different shape; button travel, force, and fit on actual hardware have not been verified for this revision.

## Original recreation research (historical)

### Product Summary
- **Product**: HornTrigger (horntrigger.com) — one-piece compliant lever attachment for Harley-Davidson OEM left clutch lever bracket.
- **Function**: Bolts onto the two existing Harley-Davidson OEM clutch perch clamp bolts (1/4-20 / M6, 7–9 Nm). A curved top bridge spans over the left handlebar switch housing to a vertical compliant lever arm on the grip side. Pressing the lower thumb paddle with the left thumb flexes the arm so the horizontal contact finger presses the OEM horn button.
- **Set contents**: 1× HornTrigger body + sensitivity spacers (which attach to the horn button contact point; we will model the HornTrigger body plus a set of 3 representative slip-on spacers: 2 mm, 4 mm, 6 mm, or a single adjustable spacer part — let's include 1 HornTrigger main body and 1 slip-on sensitivity spacer so the user can print and tune it).

## References
| File | View | Type | Scale Source |
|------|------|------|--------------|
| `refs/19-...png` | Back orthographic drawing (clamp, bridge, contact tip) | Straight-on drawing | Labeled `(24)` mm clamp width → 8.292 px/mm; `R263`, `R250.00`, `R7.25` |
| `refs/21-...png` | Side view, Section C-C, Front view left half | Straight-on drawing | Labeled `R13.88`, `7.12`, `R2.0` + cross-check with bridge height 50.4 mm → 2.240 px/mm |
| `refs/06-...png` | Installed front view (matte black, straight-on) | Straight-on photo | Clamp width 24.0 mm & bolt spacing 36.8 mm → 3.68 px/mm |
| `refs/05-...png` | Installed front view (chrome) | Nearly straight-on photo | Handlebar Ø25.4 mm, clamp 24.0 mm, bolts 36.8 mm → 2.69 px/mm |
| `refs/04-...png` | Installed front view (matte black with gloved hand) | Angled photo | Shape/ergonomics check |
| `refs/03-...png` | Installation sheet (isometric CAD render + spacer detail) | Angled render | Feature layout & spacer interface |
| `refs/20-...png` | Spacer sprue close-up | Angled photo | Spacer geometry (block with clip/pin) |

## Feature Inventory Checklist
| # | Feature | Where (image, px) | Size | Source | Status |
|---|---------|-------------------|------|--------|--------|
| 1 | Clamp saddle body (right side) | `refs/19` x=25..224, y=280..769 | W=24.0 mm, H=61.5 mm (Z=-30.8..+30.8), inner arc R29.5 mm (depth 14.3 mm), wall 8.0 mm | drawing (`refs/19`, `refs/21`) | planned |
| 2 | Clamp mounting bolt holes & counterbores | `refs/19` y=362.5 & 667.5; `refs/05` | Spacing 36.8 mm (Z=±18.4 mm), through-hole Ø6.6 mm (1/4-20 / M6 clearance), counterbore Ø12.5 mm | measured (`refs/19`), standard | planned |
| 3 | Clamp back lightening ribs/pockets | `refs/19` x=50..200, y=420..590 | Recessed pockets around bolt bosses with central vertical rib | drawing (`refs/19`) | planned |
| 4 | Top curved bridge (arch) | `refs/19` y=96..194; `refs/06` top | Outer arc R263 mm, inner arc R250 mm, Z_top=+50.5 mm, Z_in=+38.0 mm, depth Y=-10.3..+1.3 mm (11.6 mm), recessed front/back channel with stiffening ribs | drawing (`refs/19`, `refs/21`) | planned |
| 5 | Vertical compliant lever arm (left side) | `refs/21` x=524..549; side view x=336..442 | W=11.2 mm, wall thickness 6.0 mm, S-curves rearward to Y=+37.0 mm around switch housing, then forward under grip to Y=-21.0 mm | drawing (`refs/21`) | planned |
| 6 | Horizontal horn-button contact finger | `refs/21` x=549..595, y=111..151; `refs/19` | Extends 20.5 mm right from lever arm inner edge at Z=0, root height 17.8 mm tapering to R4.5 mm tip (R7.25 blend), thickness 6.0 mm, with Ø3.5 mm spacer locating pin/boss on forward (-Y) face | drawing (`refs/19`, `refs/21`), `refs/03` | planned |
| 7 | Lower curved thumb paddle | `refs/21` x=502..549, y=200..268; side x=286..330 | Semi-circular left lobe R13.88 mm centered 7.12 mm left of arm inner edge (Z=-46.9 mm), R2.0 mm bottom corner, curves forward to Y=-32.6 mm, bottom Z=-60.5 mm, thickness tapering 5.5→2.5 mm | drawing (`refs/21`) | planned |
| 8 | Thumb paddle grip texture | `refs/21` front view; `refs/05`, `refs/06` | Concentric rows of small raised grip bumps on rear (+Y) face of thumb lobe | drawing (`refs/21`), photo (`refs/05`) | planned |
| 9 | Outer/inner edge fillets & smooth transitions | `refs/05`, `refs/06`, `refs/21` | Smooth 2–4 mm blends at bridge-to-clamp, bridge-to-arm, arm-to-finger, and 1.2–1.5 mm edge rounding | photo (`refs/05`, `refs/06`) | planned |
| 10 | Sensitivity spacer (removable) | `refs/03`, `refs/20` | Slip-on / press-fit cap for contact finger tip, 4.0 mm standoff (parameterized 1..8 mm) | photo (`refs/03`, `refs/20`), est. | planned |

## Coordinate Frame
- **Origin (0, 0, 0)**:
  - **X = 0**: Center of the overall span? Better: **X = 0 at the clamp centerline** (bolt hole axis), so X runs negative to the left (toward grip/lever arm) and positive to the right! Wait: in front view (`refs/06`), left is `-X` (grip/lever arm) and right is `+X` (clamp). Putting `X = 0` at the **clamp bolt centerline** makes all `refs/19` and `refs/06` coordinates super clean:
    - Clamp spans `X = -12.0` to `+12.0` mm (width 24.0 mm)
    - Inner gap spans `X = -59.8` to `-12.0` mm (47.8 mm)
    - Contact finger tip at `X = -12.0 - 27.26 = -39.26` mm (extends from `X = -59.8` to `-39.3`, length 20.5 mm)
    - Lever arm spans `X = -71.0` to `-59.8` mm (width 11.2 mm)
    - Thumb paddle left arc extends to `X = -59.8 - 7.12 - 13.88 = -80.8` mm
  - **Y = 0**: Flat forward mounting face of the clamp (where it seats against the OEM clutch perch bracket). `+Y` is toward the rider (rear of motorcycle); `-Y` is forward (toward front wheel).
    - Note: in `render` / `compare`, `front` looks along `+Y` (showing the front/-Y side) and `back` looks along `-Y` (showing the rider/+Y side, which matches `refs/05`, `refs/06`, and `refs/21` front view!). And `right` looks along `-X` (showing the side view from the right, where `+Y` is right and `+Z` is up — matching `refs/21` middle side view EXACTLY!).
  - **Z = 0**: Horizontal centerline B (midpoint between the two clamp bolt holes AND centerline of the horn button contact finger). `+Z` is up.

## Plan & Parts
1. **`horn_trigger`** (PETG / Nylon / ABS, printed on its side or tilted 45° with minimal support; best print pose: rotated so the flat rear bridge/arm plane or side lies down — laying it on its side (`Rot(0, -90, 0)`) puts layers along the bending load of the compliant lever arm AND keeps the curved side profile printable with minimal support!).
2. **`spacer`** (PETG, 1× removable sensitivity spacer that slides onto the contact finger tip, printed flat).
3. **`handlebar_ref`** (`reference=True`): ghosted 1" (25.4 mm) handlebar + OEM clutch clamp saddle + approximate left switch housing outline so the user can see how HornTrigger mounts and clears the housing.

## Printability & Material Notes
- Original is injection-molded glass-filled silicone/nylon composite. For FDM 3D printing, PETG or ASA/ABS (or PA-CF) is recommended for UV/weather resistance and springy fatigue life without creep.
- Wall thickness of the compliant arm is 6.0 mm (matches drawing) — very sturdy for FDM.
- Bolt holes set to Ø6.6 mm clearance for standard Harley 1/4-20 (6.35 mm) or M6 OEM clutch perch bolts.
