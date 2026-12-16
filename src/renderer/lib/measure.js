// What two clicked points on the model say: the straight distance, its X/Y/Z
// parts, and, from the faces under them, the face-to-face gap when they are
// parallel or the angle between them when they are not.

const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const len = (a) => Math.sqrt(dot(a, a));

/** a, b: { point, normal } in model millimetres. */
export function measureBetween(a, b) {
    const d = sub(b.point, a.point);
    const out = { distance: len(d), dx: Math.abs(d[0]), dy: Math.abs(d[1]), dz: Math.abs(d[2]), gap: null, angle: null };
    if (!a.normal || !b.normal) return out;
    const cos = Math.max(-1, Math.min(1, dot(a.normal, b.normal) / (len(a.normal) * len(b.normal) || 1)));
    const angle = (Math.acos(cos) * 180) / Math.PI;
    // Parallel faces (facing each other or the same way): the distance between their planes.
    if (angle < 1 || angle > 179) out.gap = Math.abs(dot(d, a.normal) / (len(a.normal) || 1));
    else out.angle = angle;
    return out;
}

/** Millimetres for a readout: two decimals below 100, one above. */
export function mm(v) {
    if (v == null || !Number.isFinite(v)) return "–";
    return Math.abs(v) >= 100 ? v.toFixed(1) : v.toFixed(2);
}
