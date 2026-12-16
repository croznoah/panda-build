import * as T from "three";

const tau = Math.PI * 2;

// Supplier-dependent shapes are schematic. The dimensioned envelope comes
// from the same catalog record as the mating cut. Return false for legacy
// shapes that already have generators in hardware-preview.
export function catalogShape(family, s, { add, ring, steel, dark, material }) {
    const { diameter, bore, width: w, length: l, span, thread, wire } = s;
    const r = diameter / 2;
    const b = bore / 2;
    const box = (x, y, z, mat = steel, dx = 0, dy = 0, dz = 0) => {
        const mesh = add(new T.BoxGeometry(x, y, z), dy, mat);
        mesh.position.set(dx, dy, dz);
        return mesh;
    };
    const torus = (radius, section, y = 0, mat = steel, arc = tau) =>
        add(new T.TorusGeometry(radius, section, 12, 80, arc).rotateX(Math.PI / 2), y, mat);
    const pipe = (points, radius, mat = steel) =>
        add(new T.TubeGeometry(new T.CatmullRomCurve3(points), Math.max(20, points.length), radius, 10), 0, mat);
    function coil(radius, turns, height, thickness) {
        const n = Math.min(1800, Math.ceil(32 * turns));
        const points = Array.from({ length: n + 1 }, (_, i) => {
            const angle = (i / n) * turns * tau;
            return new T.Vector3(radius * Math.cos(angle), height * (i / n - 0.5), radius * Math.sin(angle));
        });
        return pipe(points, thickness);
    }
    // A pierced plate in the XZ plane, extruded along Y.
    function plate(x, z, h, holes, mat = steel, y = 0) {
        const shape = new T.Shape();
        shape.moveTo(-x / 2, -z / 2);
        shape.lineTo(x / 2, -z / 2);
        shape.lineTo(x / 2, z / 2);
        shape.lineTo(-x / 2, z / 2);
        shape.closePath();
        for (const [cx, cz, rad] of holes) {
            const hole = new T.Path();
            hole.absarc(cx, -cz, rad, 0, tau, true);
            shape.holes.push(hole);
        }
        const geo = new T.ExtrudeGeometry(shape, { depth: h, bevelEnabled: false, curveSegments: 32 });
        return add(geo.rotateX(-Math.PI / 2), y - h / 2, mat);
    }
    const rectHoles = (x, z, rad) => [-1, 1].flatMap((i) => [-1, 1].map((j) => [i * x, j * z, rad]));
    switch (family) {
        case "washer.large":
        case "seal.gasket":
        case "frame.tube":
            ring(r, b, w || l, 0, family === "seal.gasket" ? dark : steel);
            break;
        case "washer.sealing":
            ring(r, b + (r - b) * 0.36, w);
            ring(b + (r - b) * 0.36, b, w * 1.08, 0, dark);
            break;
        case "washer.shoulder":
        case "spacer.flanged":
        case "seal.grommet":
        case "motion.idler": {
            const mat = family === "seal.grommet" ? dark : steel;
            ring(r, b, w, 0, mat);
            ring(s.flange / 2, r * 0.98, s.lip, (w - s.lip) / 2, mat);
            if (family === "seal.grommet" || family === "motion.idler") ring(s.flange / 2, r * 0.98, s.lip, -(w - s.lip) / 2, mat);
            break;
        }
        case "spacer.male_female":
            ring(s.flats / Math.sqrt(3), thread * 0.44, w, 0, steel, 6);
            ring(thread * 0.41, 0, s.stud, -(w + s.stud) / 2);
            coil(thread * 0.45, s.stud / s.pitch, s.stud, thread * 0.05).position.y = -(w + s.stud) / 2;
            break;
        case "rivet.blind":
        case "rivet.tubular":
            ring(r, b || r * 0.42, l);
            ring(s.head / 2, b || r * 0.42, s.height, (l + s.height) / 2);
            if (!bore) ring(r * 0.42, 0, l * 2.5, l * 0.75, dark);
            break;
        case "motion.coupling":
        case "motion.collar": {
            const second = s.outlet / 2 || b;
            ring(r, b, w / 2, -w / 4);
            ring(r, second, w / 2, w / 4);
            for (const sign of s.outlet ? [-1, 1] : [0]) {
                add(new T.CylinderGeometry(r * 0.21, r * 0.21, r * 0.07, 6).rotateX(Math.PI / 2), (sign * w) / 4, dark).position.z =
                    r * 0.99;
            }
            break;
        }
        case "motion.rail": {
            const holes = Array.from({ length: Math.min(s.count, 256) }, (_, i) => [(i - (s.count - 1) / 2) * s.spacing, 0, s.hole / 2]);
            plate(l, span, w, holes);
            for (const sign of [-1, 1]) box(l, w * 0.12, span * 0.04, dark, 0, 0, (sign * span) / 2);
            break;
        }
        case "electric.stepper": {
            const holes = rectHoles(s.spacing / 2, s.spacing / 2, (s.mount_thread || s.hole) / 2);
            const end = l * 0.16;
            box(span * 0.98, l - 2 * end, span * 0.98, dark);
            for (const sign of [-1, 1]) plate(span, span, end, holes, steel, (sign * (l - end)) / 2);
            ring(s.boss / 2, s.shaft / 2, s.lip, (l + s.lip) / 2);
            ring(s.shaft / 2, 0, s.stud, (l + s.stud) / 2);
            break;
        }
        case "electric.pushbutton":
            ring(r, 0, l, 0, dark);
            ring(s.head / 2, r * 0.8, s.height, (l + s.height) / 2);
            ring(r * 0.8, 0, s.height, (l + s.height) / 2, material(0x9e302d, 0.45, 0.1));
            break;
        case "electric.led": {
            const red = material(0xe5291f, 0.24, 0.05);
            ring(s.flange / 2, 0, s.lip, s.lip / 2, red);
            ring(r, 0, l - r, (l - r) / 2, red);
            add(new T.SphereGeometry(r, 48, 24, 0, tau, 0, Math.PI / 2), l - r, red);
            for (const sign of [-1, 1]) box(r * 0.18, l, r * 0.18, steel, sign * r * 0.48, -l / 2);
            break;
        }
        case "electric.board":
        case "frame.plate": {
            const board = family === "electric.board";
            const holes = rectHoles(s.pitch / 2, s.spacing / 2, s.hole / 2);
            plate(l, span, w, holes, board ? material(0x176144, 0.55, 0.18) : steel);
            if (board) for (const [x, z, rad] of holes) torus(rad * 1.3, rad * 0.25, w / 2, material(0xd7ad5e)).position.set(x, w / 2, z);
            break;
        }
        case "frame.square_tube":
            for (const sign of [-1, 1]) {
                box(span, l, s.wall, steel, 0, 0, (sign * (w - s.wall)) / 2);
                box(s.wall, l, w - 2 * s.wall, steel, (sign * (span - s.wall)) / 2);
            }
            break;

        case "nut.square":
        case "nut.t_slot":
        case "insert.captive":
            plate(l || s.flats, span || s.flats, w, [[0, 0, thread * 0.44]]);
            if (family === "nut.t_slot") plate(l, span * 0.64, w * 0.25, [[0, 0, thread * 0.44]], steel, w * 0.6);
            break;
        case "nut.wing":
            ring(thread * 0.86, thread * 0.44, w * 0.7);
            for (const sign of [-1, 1])
                box(span * 0.42, w * 0.56, thread * 0.55, steel, sign * span * 0.29, w * 0.2).rotation.z = sign * 0.52;
            break;
        case "nut.cap":
            ring(s.flats / Math.sqrt(3), thread * 0.44, w * 0.55, 0, steel, 6);
            add(new T.SphereGeometry(s.flats / 2, 48, 24, 0, tau, 0, Math.PI / 2), w * 0.275).scale.y = (w * 0.9) / s.flats;
            break;
        case "nut.nyloc":
            ring(s.flats / Math.sqrt(3), thread * 0.44, w * 0.7, 0, steel, 6);
            ring(s.flats / 2, thread * 0.56, w * 0.3, w * 0.5);
            ring(thread * 0.56, thread * 0.41, w * 0.29, w * 0.5, material(0x29538a, 0.6, 0.1));
            break;
        case "nut.flange":
            ring(s.flats / Math.sqrt(3), thread * 0.44, w * 0.8, 0, steel, 6);
            ring(r, thread * 0.44, w * 0.2, -w * 0.5);
            break;
        case "washer.split":
            coil((b + r) / 2, 0.96, w * 0.65, Math.min((r - b) / 2, w / 2));
            break;
        case "bearing.linear":
            ring(r, b, w);
            for (const sign of [-1, 1]) {
                ring(r * 1.003, r * 0.94, w * 0.045, sign * w * 0.34, dark);
                ring(r * 0.9, b, w * 0.03, sign * w * 0.5, dark);
            }
            break;
        case "bearing.flanged":
            ring(s.flange / 2, r * 0.98, s.lip, (w - s.lip) / 2);
            ring(r, b, w);
            ring(r * 0.88, b * 1.15, w * 1.005, 0, dark);
            break;
        case "bearing.thrust":
            for (const sign of [-1, 1]) ring(r, b, w * 0.29, sign * w * 0.355);
            for (let i = 0; i < 12; i++) {
                const a = (i * tau) / 12;
                add(new T.SphereGeometry(Math.min((r - b) / 2, w * 0.22), 20, 12)).position.set(
                    ((r + b) * Math.cos(a)) / 2,
                    0,
                    ((r + b) * Math.sin(a)) / 2,
                );
            }
            break;
        case "magnet.block":
            box(l, w, span);
            break;
        case "magnet.ring":
        case "spacer.round":
        case "spacer.bushing":
            ring(r, b, w);
            break;
        case "spacer.standoff":
            ring(s.flats / Math.sqrt(3), thread * 0.44, w, 0, steel, 6);
            break;
        case "spacer.threaded":
            ring(r, thread * 0.44, w);
            break;
        case "insert.threaded":
            ring(r * 0.83, thread * 0.44, l);
            coil(r * 0.9, (l / r) * 2, l * 0.9, r * 0.11);
            break;
        case "spring.compression":
        case "spring.extension":
        case "spring.torsion": {
            const rad = r - wire / 2;
            const height = family === "spring.extension" ? Math.max(wire, l - 4 * rad) : l - wire;
            coil(rad, s.turns, height, wire / 2);
            for (const sign of [-1, 1]) {
                if (family === "spring.extension")
                    torus(rad, wire / 2, sign * (height / 2 + rad), steel, tau * 0.88).rotation.x = Math.PI / 2;
                if (family === "spring.torsion") box(wire, wire, s.arm, steel, rad, (sign * height) / 2, (sign * s.arm) / 2);
            }
            break;
        }
        case "pin.dowel":
        case "motion.shaft":
        case "motion.linear_rod":
            ring(r, 0, l);
            break;
        case "pin.clevis":
            ring(r, 0, l);
            ring(r * 1.5, 0, r * 0.55, l / 2 + r * 0.275);
            add(new T.CylinderGeometry(s.hole / 2, s.hole / 2, diameter * 1.01, 32).rotateX(Math.PI / 2), -l / 2 + diameter, dark);
            break;
        case "pin.roll":
            add(
                new T.LatheGeometry(
                    [
                        [r, -l / 2],
                        [r, l / 2],
                        [r * 0.62, l / 2],
                        [r * 0.62, -l / 2],
                        [r, -l / 2],
                    ].map((p) => new T.Vector2(...p)),
                    72,
                    0,
                    tau - 0.28,
                ),
            );
            break;
        case "pin.cotter":
            torus(r * 1.25, r * 0.48, l / 2).rotation.x = Math.PI / 2;
            for (const sign of [-1, 1]) add(new T.CylinderGeometry(r * 0.49, r * 0.49, l + sign * r, 18)).position.x = sign * r * 0.5;
            break;
        case "motion.lead_screw":
            ring(r * 0.81, 0, l);
            for (let i = 0, n = Math.min(8, Math.max(1, Math.round(s.lead / s.pitch))); i < n; i++) {
                const ridge = coil(r * 0.89, l / s.lead, l, Math.min(r * 0.11, s.pitch * 0.3));
                ridge.rotation.y = (tau * i) / n;
            }
            break;
        case "motion.pulley": {
            const radius = (s.teeth * s.pitch) / tau;
            for (const sign of [-1, 1]) ring(radius * 1.13, b, w * 0.12, sign * w * 0.56);
            ring(radius * 0.93, b, w);
            for (let i = 0, n = Math.min(120, s.teeth); i < n; i++) {
                const a = (tau * i) / n;
                box(s.pitch / 2, w, radius * 0.1, steel, radius * 0.96 * Math.sin(a), 0, radius * 0.96 * Math.cos(a)).rotation.y = a;
            }
            break;
        }
        case "motion.belt": {
            const radius = (s.teeth * s.pitch) / tau;
            ring(radius + w, radius, span, 0, dark);
            for (let i = 0, n = Math.min(160, s.teeth); i < n; i++) {
                const a = (tau * i) / n;
                box(s.pitch / 2, span, w, dark, radius * Math.sin(a), 0, radius * Math.cos(a)).rotation.y = a;
            }
            break;
        }
        case "electric.motor":
            ring(r, 0, l);
            ring(r * 0.99, 0, l * 0.14, -l * 0.43, dark);
            ring(r * 0.38, 0, r * 0.15, l / 2);
            ring(s.shaft / 2, 0, s.stud, (l + s.stud) / 2);
            break;
        case "electric.servo": {
            box(l, w, span, dark);
            plate(
                s.ears || l * 1.35,
                span,
                w * 0.09,
                [
                    [-(s.spacing / 2 || l * 0.59), 0, l * 0.05],
                    [s.spacing / 2 || l * 0.59, 0, l * 0.05],
                ],
                dark,
                s.seat ? s.seat - w / 2 + w * 0.045 : w * 0.29,
            );
            const rise = s.overall ? s.overall - w : w * 0.24;
            add(new T.CylinderGeometry(span * 0.49, span * 0.49, rise * 0.5, 48), w / 2 + rise / 4, dark).position.x = (l - span) / 2;
            add(new T.CylinderGeometry(s.shaft / 2, s.shaft / 2, rise * 0.5, 32), w / 2 + rise * 0.75).position.x = (l - span) / 2;
            break;
        }
        case "electric.fan":
            plate(span, span, w, [[0, 0, span * 0.45], ...rectHoles(s.spacing / 2, s.spacing / 2, s.hole / 2)], dark);
            ring(span * 0.18, 0, w, 0, dark);
            for (let i = 0; i < 7; i++) {
                const a = (tau * i) / 7;
                const blade = box(span * 0.155, w * 0.18, span * 0.29, dark, span * 0.29 * Math.sin(a), 0, span * 0.29 * Math.cos(a));
                blade.rotation.set(0, a, 0.55, "YXZ");
            }
            break;
        case "electric.switch":
            box(l, w, span, dark);
            box(l * 1.13, w * 0.12, span * 1.15, dark, 0, w / 2);
            box(l * 0.83, w * 0.22, span * 0.75, material(0xaf322e, 0.4, 0.1), 0, w * 0.62).rotation.z = 0.21;
            break;
        case "frame.extrusion":
            box(span * 0.6, l, w * 0.6);
            for (const sign of [-1, 1])
                for (const side of [-1, 1])
                    box((span - s.slot) / 2, l, (w - s.slot) / 2, steel, (sign * (span + s.slot)) / 4, 0, (side * (w + s.slot)) / 4);
            break;
        case "frame.bracket":
            plate(l, span, w, [[0, 0, s.hole / 2]]);
            plate(l, span, w, [[0, 0, s.hole / 2]], steel, span / 2).rotateX(Math.PI / 2).position.z = -span / 2 + w / 2;
            break;
        case "frame.hinge": {
            for (const sign of [-1, 1]) {
                const offset = span / 4;
                const holes = [-1, 1].map((side) => [
                    side * (s.pitch / 2 || l * 0.32),
                    sign * ((s.spacing / 2 || span * 0.3) - offset),
                    s.hole / 2,
                ]);
                plate(l, span * 0.49, w, holes).position.z = sign * offset;
            }
            const barrel = (s.pin / 2 || w * 0.65) + w;
            add(new T.CylinderGeometry(barrel - w, barrel - w, l, 32).rotateZ(Math.PI / 2), barrel - w / 2, dark);
            for (let i = -2; i <= 2; i++)
                add(new T.CylinderGeometry(barrel, barrel, l * 0.193, 48).rotateZ(Math.PI / 2), barrel - w / 2).position.x = (i * l) / 5;
            break;
        }
        case "seal.o_ring":
            torus(b + wire / 2, wire / 2, 0, dark);
            break;
        case "foot.rubber":
            ring(r, s.hole / 2, w, 0, dark);
            break;
        case "tie.cable":
            box(l, w, span, dark);
            box(span * 1.7, span, span * 1.5, dark, -l / 2, span / 2);
            break;
        case "ring.retaining":
            torus((r + b) / 2, 1, 0, steel, tau * 0.9).scale.set(1, w / 2, 1);
            for (const a of [0, tau * 0.9]) {
                const rad = (r + b) / 2;
                plate(w * 2, w * 2, w, [[0, 0, w * 0.48]]).position.set(rad * Math.cos(a), -w / 2, -rad * Math.sin(a));
            }
            break;
        default:
            return false;
    }
    return true;
}
