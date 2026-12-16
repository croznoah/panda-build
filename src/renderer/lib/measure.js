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

// Keep geometry in millimetres and convert only when rendering a length.
export const lengthUnits = [
    { symbol: "mm", label: "Millimeters", scale: 1, decimals: 2 },
    { symbol: "cm", label: "Centimeters", scale: 10, decimals: 3 },
    { symbol: "m", label: "Meters", scale: 1000, decimals: 5 },
    { symbol: "in", label: "Inches", scale: 25.4, decimals: 3 },
    { symbol: "ft", label: "Feet", scale: 304.8, decimals: 4 },
];

export function formatLength(distance, unit) {
    if (unit.symbol === "mm") return mm(distance);
    return String(Number((distance / unit.scale).toFixed(unit.decimals)));
}
