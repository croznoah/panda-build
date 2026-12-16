# Hinged ABS Injection-Moulded Box & Lid

## Requirements
| Requirement | Target | Source |
| --- | --- | --- |
| Material & process | ABS, injection moulding | user |
| Box DFM (moulding) | 0 errors, 0 warnings (pull +Z, draft >= 1.5°, wall 1.5–4.0 mm, uniformity <= 1.6x, rounded inside corners) | user / moulding standard |
| Lid DFM (moulding) | 0 errors, 0 warnings (pull +Z, draft >= 1.5°, wall 1.5–4.0 mm, uniformity <= 1.6x, rounded inside corners) | user / moulding standard |
| Nominal wall thickness | 2.0 mm (even across box & lid) | existing design / ABS moulding (1.5–3.5 mm) |
| Lid fit side gap (X & Y) | Worst-case >= 0.10 mm, <= 0.70 mm (nominal 0.40 mm per side, 0.80 mm total) | user / tolerance stack-up |
| Hinge motion | 0° to 120° revolute without clash | existing design |
| Single solid per part | 1 solid each | moulding |

## Baseline DFM Findings (before fixes)
- **Box**:
  - ERROR `draft`: 16 vertical walls with 0° draft (15,493 mm²).
  - WARN `inside corners`: 4 sharp inside bottom edges.
- **Lid**:
  - ERROR `draft`: 7 vertical walls (4 plate sides + 2 barrel ends + barrel seam) with 0° draft (1,111 mm²).
  - WARN `thick walls`: solid 5 mm plate + 6 mm solid hinge barrel creates 5.0–10.35 mm sections (> 4 mm max).
  - WARN `wall uniformity`: 5.00 to 10.35 mm (2.1x > 1.6x).
  - WARN `inside corners`: 5 sharp inside corners where the barrel meets the lid plate.
  - Missing lid locating lip/plug to register the lid cleanly inside the box opening.

## Moulding Redesign Plan
1. **Coordinate frame**: Box bottom at Z = 0, centered in X/Y. Box rim at Z = `BOX_H` (30 mm). Mould pull along +Z (0, 0, 1).
2. **Draft (`DRAFT = 1.5°`)**:
   - **Box**: Outer walls taper inward toward Z = 0 (parting line at rim Z = `BOX_H`, so outer walls draft outward toward the rim, inner cavity walls draft inward toward the floor). Actually in `extrude(..., taper=...)`, verify direction: outer face widens toward Z = `BOX_H`, inner cavity narrows toward Z = `WALL` so core pulls along +Z and cavity pulls along -Z!
   - **Lid**: Shell of uniform thickness `WALL` (2.0 mm) with outer rim matching box outer rim (`BOX_W x BOX_D`) and a recessed locating lip/plug on the underside that registers inside the box opening with nominal clearance `LID_GAP` (0.4 mm per side). Outer lid skirt tapers inward toward the top (`Z = BOX_H + LID_T`) so the cavity pulls along +Z; inner underside cavity and locating lip taper inward toward the lid underside so the core pulls along -Z.
   - **Hinge barrel**: Hollow/shelled or tapered-end lug along the rear edge (`y = -BOX_D / 2`), sized and cored so wall thickness stays uniform (~2.0–2.8 mm, <= 4.0 mm, uniformity <= 1.6x), with drafted end faces (1.5° toward +Z or chamfered/tapered) and smooth fillets at all inside junctions (R >= 1.0 mm) so no sharp inside corners or undrafted vertical planar faces remain.
3. **Inside corners**: Fillet all internal vertical corners and internal floor-to-wall / lip-to-lid corners to at least `R = 1.0 mm` (>= 0.5 * WALL).
4. **Tolerances & Stack-up** (ABS commercial injection moulding, DIN 16742 TG5 / ISO 2768-m):
   - General tolerance: ISO 2768-m.
   - Box inner opening at rim: `X_in = BOX_W - 2*WALL = 76.0 ±0.15 mm`, `Y_in = BOX_D - 2*WALL = 56.0 ±0.15 mm`.
   - Lid locating lip outer size at rim: `X_lip = 76.0 - 2*LID_GAP = 75.2 ±0.15 mm`, `Y_lip = 56.0 - 2*LID_GAP = 55.2 ±0.15 mm`.
   - Stack-up for **Total lid-to-box X gap**: `Box inner X (76.0 ±0.15)` - `Lid lip X (75.2 ±0.15)` = nominal 0.80 mm (0.40 mm/side), worst-case 0.50 to 1.10 mm (0.25 to 0.55 mm/side), RSS ±0.212 mm.
   - Stack-up for **Per-side lid-to-box X gap** (centered): `Box half-width (38.0 ±0.075)` - `Lid lip half-width (37.6 ±0.075)` - `Hinge centering play (0.0 ±0.10)` = nominal 0.40 mm, worst-case 0.15 to 0.65 mm (>= 0.10 mm guaranteed clearance!).
   - Stack-up for **Total lid-to-box Y gap**: `Box inner Y (56.0 ±0.15)` - `Lid lip Y (55.2 ±0.15)` = nominal 0.80 mm (0.40 mm/side), worst-case 0.50 to 1.10 mm.
   - Stack-up for **Per-side lid-to-box Y gap** (with hinge pin clearance): nominal 0.40 mm, worst-case >= 0.15 mm.
   - Datums & GD&T: Datum A on box bottom / lid parting rim, Datum B on hinge axis / rear wall, flatness on parting rims.
