// Highlight colours: saturated hues spread around the wheel. Each pick uses
// whichever differs most (in CIELAB) from the colour of the part under it,
// so a selection reads on blue, red, gold, grey or any custom theme.
const PICK_COLORS = ["#1f6bff", "#ff1f8f", "#00c853", "#ffd400", "#ff5a00", "#9d2bff", "#00d5ff"];

export function toLab(hex) {
    const n = parseInt(hex.replace("#", ""), 16);
    const lin = (c) => ((c /= 255) <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
    const [r, g, b] = [lin((n >> 16) & 255), lin((n >> 8) & 255), lin(n & 255)];
    const f = (t) => (t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116);
    const x = f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047);
    const y = f(0.2126 * r + 0.7152 * g + 0.0722 * b);
    const z = f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883);
    return [116 * y - 16, 500 * (x - y), 200 * (y - z)];
}

/**
 * Highlight colours ranked by how much they stand out against a part of this
 * colour, best first. Lightness counts extra (a hue change alone fades under
 * shading), and a colour too close in lightness is pushed down the list.
 */
export function rankPickColors(partHex) {
    const base = toLab(partHex || "#888888");
    const score = (c) => {
        const [l, a, b] = toLab(c);
        const dl = Math.abs(l - base[0]);
        return Math.hypot(dl * 2, a - base[1], b - base[2]) - (dl < 25 ? 60 : 0);
    };
    return [...PICK_COLORS].sort((x, y) => score(y) - score(x));
}

/** The colour for the nth pick on a part: the best first, then the next best, so picks stay apart. */
export const pickColorFor = (partHex, n = 0) => rankPickColors(partHex)[n % 3];

/** Dark or white, whichever reads on top of a highlight colour. */
export const pickInk = (hex) => (toLab(hex)[0] > 70 ? "#1a1a1a" : "#ffffff");
