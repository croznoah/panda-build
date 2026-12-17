import * as T from "three";

// Involute flanks with a shared module and pressure angle for the linked-joint demo.
const moduleSize = 1.7;
const pressure = Math.PI / 9;
const involute = angle => Math.tan(angle) - angle;

function gear(teeth, color) {
    const pitch = teeth * moduleSize / 2;
    const base = pitch * Math.cos(pressure);
    const root = pitch - 1.25 * moduleSize;
    const outer = pitch + moduleSize;
    const start = Math.max(root, base);
    const half = Math.PI / (2 * teeth) + involute(pressure);
    const shape = new T.Shape();
    const point = (radius, angle) => new T.Vector2(radius * Math.cos(angle), radius * Math.sin(angle));
    const outline = [];
    for (let i = 0; i < teeth; i++) {
        const center = i * 2 * Math.PI / teeth;
        const flank = [];
        for (let j = 0; j <= 6; j++) {
            const r = start + (outer - start) * j / 6;
            const offset = half - involute(Math.acos(base / r));
            outline.push(point(r, center - offset));
            flank.push(point(r, center + offset));
        }
        outline.push(...flank.reverse());
        if (root < base) outline.push(point(root, center + half), point(root, center + 2 * Math.PI / teeth - half));
    }
    shape.setFromPoints(outline);
    shape.closePath();
    const hole = (x, y, r) => {
        const path = new T.Path();
        path.absarc(x, y, r, 0, 2 * Math.PI, true);
        shape.holes.push(path);
    };
    hole(0, 0, 4);
    for (let i = 0; i < 6; i++) {
        const p = point(pitch * 0.62, i * Math.PI / 3);
        hole(p.x, p.y, pitch * 0.19);
    }
    const material = new T.MeshStandardMaterial({ color, metalness:0.45, roughness:0.35 });
    const extrude = (profile, depth) => new T.Mesh(new T.ExtrudeGeometry(profile, {
        depth, bevelSegments:2, bevelSize:0.12, bevelThickness:0.16, curveSegments:20,
    }).translate(0, 0, -depth / 2), material);
    const wheel = extrude(shape, 8);
    const hub = new T.Shape();
    hub.absarc(0, 0, 7, 0, 2 * Math.PI, false);
    hub.holes.push(shape.holes[0]);
    wheel.add(extrude(hub, 13));
    const mark = new T.Mesh(new T.BoxGeometry(2, 1, 0.25), new T.MeshBasicMaterial({color:0xffffff}));
    mark.position.set(5.5, 0, 6.7);
    wheel.add(mark);
    return wheel;
}

export function gearPair() {
    const pinion = gear(20, 0xe37d32);
    const wheel = gear(40, 0x217b99);
    pinion.position.x = -20 * moduleSize;
    wheel.position.x = 10 * moduleSize;
    return { pinion, wheel };
}
