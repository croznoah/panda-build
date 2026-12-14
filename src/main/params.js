// Parameters: the top-level numeric constants of model.py, which the agent
// writes as `NAME = 12.5  # what it is (source)`. The Parameters tab edits them
// in place and re-runs the script.

const LINE = /^([A-Z][A-Z0-9_]*)(\s*=\s*)(-?(?:\d+\.?\d*|\.\d+))(\s*(?:#\s?(.*))?)$/;

// A section header comment groups the parameters below it:
//   # --- Main cap body ---     # === Threads ===     # ## Handle
const HEADER = /^#\s*(?:[-=#*~]{2,}\s*)?([A-Za-z0-9][^#]*?)\s*[-=#*~]*\s*$/;
// Optional annotation at the start of a comment: [mm], [deg, 0..90], [count, 2..12], [10..80]
const ANNOT = /^\[\s*(?:([a-z°%×]+)\s*,?\s*)?(?:(-?\d+(?:\.\d+)?)\s*\.\.\s*(-?\d+(?:\.\d+)?))?\s*\]\s*/i;
// Where a value came from, as the system prompt asks the agent to write it.
const SOURCE = /\((drawing|spec|datasheet|measured[^)]*|est\.?[^)]*|estimated[^)]*|user|standard[^)]*|iso[^)]*|calc[^)]*|derived[^)]*)\)/i;
const UNIT_WORDS = { deg: "°", degree: "°", degrees: "°", "°": "°", mm: "mm", count: "", n: "", ratio: "×", x: "×", "×": "×", "%": "%", g: "g", n_m: "N·m" };

function guessUnit(name) {
    if (/ANGLE|_DEG$|_DEG_|TILT|TWIST/.test(name)) return "°";
    if (/^N_|^NUM_|_COUNT$|_N$|^COUNT|TURNS|TEETH|SEGMENTS|^COLS|^ROWS/.test(name)) return "";
    if (/RATIO|FACTOR|SCALE/.test(name)) return "×";
    return "mm";
}

function describeComment(name, comment) {
    let note = comment;
    let unit = guessUnit(name),
        min = null,
        max = null;
    const a = note.match(ANNOT);
    if (a && (a[1] || a[2])) {
        if (a[1] && a[1].toLowerCase() in UNIT_WORDS) unit = UNIT_WORDS[a[1].toLowerCase()];
        if (a[2] !== undefined) (min = Number(a[2])), (max = Number(a[3]));
        note = note.slice(a[0].length);
    }
    const src = note.match(SOURCE);
    let source = src ? src[1].toLowerCase() : null;
    if (source?.startsWith("measured")) source = "measured";
    else if (source?.startsWith("est")) source = "estimated";
    else if (source?.startsWith("iso") || source?.startsWith("standard")) source = "standard";
    else if (source === "datasheet") source = "spec";
    else if (source?.startsWith("calc") || source?.startsWith("derived")) source = "calculated";
    // The source shows as a badge, so the note drops its "(drawing)" tag.
    if (src) note = note.replace(src[0], "").replace(/\s{2,}/g, " ").replace(/\s+([,.;])/g, "$1").replace(/[,;]\s*$/, "");
    return { unit, min, max, source, estimated: source === "estimated", note: note.trim() };
}

/** [{ name, value, text, comment, line, decimals, group, unit, min, max, source, estimated, note }] in file order. */
export function parseParams(source) {
    const out = [];
    const seen = new Set();
    let group = "";
    String(source || "")
        .split("\n")
        .forEach((raw, line) => {
            const clean = raw.replace(/\r$/, "");
            const h = clean.match(HEADER);
            if (h && /^#\s*[-=#*~]{2,}/.test(clean)) group = h[1].trim();
            if (/^(def|class|if __name__)\b/.test(clean)) group = "";
            const m = clean.match(LINE);
            if (!m || seen.has(m[1])) return;
            seen.add(m[1]);
            const text = m[3];
            const comment = (m[5] || "").trim();
            out.push({
                name: m[1],
                value: Number(text),
                text,
                comment,
                line,
                decimals: text.includes(".") ? text.split(".")[1].length : 0,
                group,
                ...describeComment(m[1], comment),
            });
        });
    return out;
}

/**
 * Top-level UPPER_CASE values computed from others (NAME = EXPR), shown read-only
 * so the user sees what follows from the parameters they can change.
 */
export function parseDerived(source) {
    const out = [];
    const seen = new Set();
    let group = "";
    for (const raw of String(source || "").split("\n")) {
        const clean = raw.replace(/\r$/, "");
        const h = clean.match(HEADER);
        if (h && /^#\s*[-=#*~]{2,}/.test(clean)) group = h[1].trim();
        if (/^(def|class|if __name__)\b/.test(clean)) group = "";
        if (LINE.test(clean)) continue;
        const m = clean.match(/^([A-Z][A-Z0-9_]*)\s*=\s*([^#]+?)\s*(?:#\s?(.*))?$/);
        if (!m || seen.has(m[1]) || !/[A-Z_]{2,}/.test(m[2]) || /^[("'\[{]|\b(lambda|Pos|Rot|Box|Cylinder|Plane|Location)\b/.test(m[2])) continue;
        seen.add(m[1]);
        out.push({ name: m[1], expr: m[2].slice(0, 120), comment: (m[3] || "").trim(), group });
    }
    return out;
}

/** Format a value the way the file wrote the original (keeps ints as ints). */
export function formatValue(value, decimals) {
    if (!Number.isFinite(value)) throw Error("not a number");
    const r = Math.round(value * 1e4) / 1e4;
    if (decimals === 0) return String(r);
    const text = String(r);
    return text.includes(".") || text.includes("e") ? text : r.toFixed(Math.min(decimals, 4));
}

/** Return source with the given { NAME: number } values replaced. Comments and spacing are kept. */
export function applyParams(source, changes) {
    const params = new Map(parseParams(source).map((p) => [p.name, p]));
    const lines = String(source).split("\n");
    for (const [name, value] of Object.entries(changes)) {
        const p = params.get(name);
        if (!p) throw Error(`Unknown parameter ${name}`);
        const raw = lines[p.line];
        const m = raw.replace(/\r$/, "").match(LINE);
        lines[p.line] = m[1] + m[2] + formatValue(Number(value), p.decimals) + m[4] + (raw.endsWith("\r") ? "\r" : "");
    }
    return lines.join("\n");
}
