// Per-project theme colour. Every part is drawn in a shade of it.

export const SWATCHES = [
    { name: "Orange", hex: "#e8823a" },
    { name: "Blue", hex: "#4f7fe0" },
    { name: "Green", hex: "#33a36b" },
    { name: "Purple", hex: "#8b62d9" },
    { name: "Rose", hex: "#e0607e" },
    { name: "Teal", hex: "#2aa5a0" },
    { name: "Gold", hex: "#d4a22b" },
    { name: "Slate", hex: "#6b7a90" },
];

const HEX = /^#[0-9a-f]{6}$/i;

/** A stable starting colour for designs that never picked one. */
export function defaultTheme(id = "") {
    let h = 0;
    for (const c of id) h = (h * 31 + c.charCodeAt(0)) >>> 0;
    return SWATCHES[h % SWATCHES.length].hex;
}

export const themeOf = (meta) => (HEX.test(meta?.theme || "") ? meta.theme.toLowerCase() : defaultTheme(meta?.id));

function toHsl(hex) {
    const n = parseInt(hex.slice(1), 16);
    const r = ((n >> 16) & 255) / 255, g = ((n >> 8) & 255) / 255, b = (n & 255) / 255;
    const max = Math.max(r, g, b), min = Math.min(r, g, b), l = (max + min) / 2;
    if (max === min) return [0, 0, l];
    const d = max - min;
    const s = l > 0.5 ? d / (2 - max - min) : d / (max + min);
    const h = max === r ? (g - b) / d + (g < b ? 6 : 0) : max === g ? (b - r) / d + 2 : (r - g) / d + 4;
    return [h / 6, s, l];
}

/** The colour another version is ghosted in when comparing: blue, or orange on blue-ish designs. */
export function ghostColor(theme) {
    const [h, s] = toHsl(HEX.test(theme || "") ? theme : "#e8823a");
    return s > 0.15 && h > 0.45 && h < 0.75 ? "#f97316" : "#2563eb";
}

function toHex(h, s, l) {
    const f = (n) => {
        const k = (n + h * 12) % 12;
        const a = s * Math.min(l, 1 - l);
        return Math.round(255 * (l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1))));
    };
    return "#" + [f(0), f(8), f(4)].map((v) => v.toString(16).padStart(2, "0")).join("");
}

// Lightness steps away from the theme colour: the first part is the colour
// itself, then alternately lighter and darker, widening as parts are added.
const STEPS = [0, 0.15, -0.14, 0.27, -0.24, 0.07, -0.07, 0.21, -0.19, 0.33, -0.29, 0.11];

/** n distinct shades of one colour, first one the colour itself. */
export function shades(hex, n) {
    const [h, s, l] = toHsl(HEX.test(hex) ? hex : SWATCHES[0].hex);
    const center = Math.min(0.68, Math.max(0.32, l));
    return Array.from({ length: n }, (_, i) => {
        const step = STEPS[i % STEPS.length] + Math.floor(i / STEPS.length) * 0.03;
        if (i === 0 && center === l) return hex.toLowerCase();
        return toHex(h, s, Math.min(0.86, Math.max(0.18, center + step)));
    });
}

/** Colour parsed parts in shades of the theme. Reference parts keep their gray. */
export function applyTheme(parts, theme) {
    const printed = parts.filter((p) => !p.reference);
    const list = shades(theme, printed.length);
    printed.forEach((p, i) => (p.color = list[i]));
    return parts;
}
