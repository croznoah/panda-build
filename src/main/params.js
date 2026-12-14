// Parameters: the top-level numeric constants of model.py, which the agent
// writes as `NAME = 12.5  # what it is (source)`. The Parameters tab edits them
// in place and re-runs the script.

const LINE = /^([A-Z][A-Z0-9_]*)(\s*=\s*)(-?(?:\d+\.?\d*|\.\d+))(\s*(?:#\s?(.*))?)$/;

/** [{ name, value, text, comment, line, decimals }] in file order. */
export function parseParams(source) {
    const out = [];
    const seen = new Set();
    String(source || "")
        .split("\n")
        .forEach((raw, line) => {
            const m = raw.replace(/\r$/, "").match(LINE);
            if (!m || seen.has(m[1])) return;
            seen.add(m[1]);
            const text = m[3];
            out.push({
                name: m[1],
                value: Number(text),
                text,
                comment: (m[5] || "").trim(),
                line,
                decimals: text.includes(".") ? text.split(".")[1].length : 0,
            });
        });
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
