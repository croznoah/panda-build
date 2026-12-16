---
name: hardware
description: Only for required hardware. Select catalog IDs, create mating features and verify fit against the exported parts.
---

Prefer printable connections where appropriate. Respect specified hardware. Omit optional accessories, tools, reference objects and printed substitutes. A clearance hole alone does not imply a required fastener. Keep this technical. Omit sourcing, prices and inventory.

# Look up only what you need
Run python -m catalog screw (or nut, washer, insert, bearing, magnet, spring, pin, spacer, motion, electric, frame, seal, foot, tie, ring, bolt, rivet). Each result gives an example ID, ordered size fields and cutter profile. Table lists known thread sizes or named codes. For example, python -m catalog screw.socket_head.M3x12 prints one record. No lookup or cut adds anything to the hardware list.

In Python, import catalog. catalog.get(id)["dimensions"] returns mm. catalog.sizes("nut.nyloc") lists table keys. IDs use family.variant.size with lowercase family and variant and x-separated size fields. Default lengths are mm. Use 1/2in for inch lengths. Examples:
- screw.socket_head.M3x12, screw.socket_head.#6-32x1/2in, screw.countersunk.M4x16, nut.hex.M3, nut.nyloc.M4, washer.large.M3
- bearing.radial.608-2RS, magnet.disc.6x3, insert.heat_set.M3x4.6x5.7x4 (thread × outside diameter × length × supplier pilot diameter)
- electric.stepper.SY42STH47-1206A, electric.servo.HD-1900A, frame.hinge.GN136-ST-40-40-B, electric.fan.NF-A4x10-FLX. Named presets include source drawings. Use only the matching variant.

Standard tables supply supported dimensions. Generic examples describe shapes. Use the actual datasheet, user dimensions or an explicitly stated design assumption for supplier-dependent sizes. When a family fits but no named preset matches, put those dimensions into the family's own ID in its listed field order, e.g. electric.stepper.42.3x47x5x24x22x2x31x3.4 for a motor known only by its dimensions. That keeps the preview and fit checks. Use spec= for additional distinguishing specifications such as material, grade, voltage or belt profile.

# Fit and declare
Use the same parameters for geometry, IDs, quantities and locations. In model.py declare each required item once after exporting the mating part. Supply fit= for geometric checks whenever the seating surface and cut depth are known. These run on each rebuild, including parameter sweeps. Resolve failed fits by correcting the design or the inputs. Example for surface-mounted screws through a lid into blind threaded bosses:

    import catalog, panda
    from build123d import Pos
    screw = f"screw.socket_head.M3x{SCREW_L:g}"
    seats = [(x, y, LID_TOP) for x, y in HOLES]
    for xyz in seats:
        lid -= Pos(*xyz) * catalog.cutter(screw, LID_T, allowance=0.2)
    panda.export(lid, "lid")
    panda.hardware(screw, len(seats), parts=["lid"], points=seats,
                   fit=dict(depth=LID_T, head=True, grip=LID_T, thread_depth=BOSS_DEPTH))

- parts lists exact export names. The FIRST is the solid tested. points lists one assembled world XYZ centre per item before print_pose, moving with the first part. Supply real positions or omit when unknown. For a multi-hole component use one centre per component. Repeating an ID and spec updates its quantity. note= is for installation.
- fit=dict(depth=...) checks a nominal cutter at every point against the actual solid. depth is how far the cut must extend into that part. axis=(0,0,1) points OUT of the seat. Set axis and optionally x_dir for other orientations. allowance adds total width or diameter to the check. A standard through-hole should clear the nominal tool even if the actual cut has extra print allowance. For deliberate interference specify the intended signed allowance. The default proximity limit is 0.5 mm to nearest material per opening. Set max_gap to tighten or relax this. For round holes max_gap also probes eight directions at mid-depth. Omit max_gap on open slots.
- head=True tests a known cylindrical head envelope above the under-head seat. For countersunk screws use the outer face as the origin and omit head. grip is total distance from the length datum to thread entry. engagement sets minimum reach. thread_depth is usable blind depth and requires positive bottom clearance. Only pass these when applicable. Without depth, screw seats get a basic circular entrance check where identifiable.
- mate="nut.hex.M3" checks a screw against a threaded counterpart. Also supports shaft-to-bore clearance and belt-to-pulley pitch and width. mate does not add a declaration. Verify material strength, actual thread engagement, walls, tolerances, seal compression and motion separately as needed.
- Only for kinds no catalog family covers use panda.hardware("Custom latch", 1, spec="manufacturer and exact code", parts=["lid"]). Review out/assembly.json and out/requirements.json against the design after a rebuild. Remove obsolete declarations on redesign.

# Cutter profiles
catalog.cutter(id, depth, allowance=0) cuts from Z=0 downwards. clearance is a plain through-hole. Use features.screw_hole for a socket counterbore. countersink includes a recess. tap gives the drill only. hex and square cut nut pockets. pilot uses an insert's specified pilot diameter. round, box and section cut envelopes. flanged adds a lip seat. mount, pattern and line cut hole groups. motor adds a central pilot opening. catalog.mounting_points(id) gives XY hole offsets for these groups and the HD-1900A servo (case cut only, size the ear holes separately). hole is one hole, place copies at the actual pattern. bore uses a pulley bore. slot uses strap cross-section. groove needs groove=(inner_diameter,outer_diameter) and depth for a face recess.
