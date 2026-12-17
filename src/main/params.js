// The parameters panel's work in the main process: read a design's parameters
// (runtime/lib/params_info.py, run in the sandbox because derived values execute
// the design's code), write edited values back into the source, and rebuild.
import fs from "node:fs";
import crypto from "node:crypto";
import path from "node:path";

/** Parameters as params_info reports them, or { error }. */
export async function readParams(sandbox, dir, literalsOnly = false) {
    if (!fs.existsSync(path.join(dir, "params.py")) && !fs.existsSync(path.join(dir, "model.py"))) return { file: null, params: [], parts: {} };
    const r = await sandbox.run(dir, "python -W ignore -m params_info" + (literalsOnly ? " --literals" : ""), { timeoutMs: 30000, echo: false, onOutput: () => {}, warm: false });
    const line = r.output.split("\n").reverse().find((l) => l.trim().startsWith("{"));
    if (!line) return { error: r.output.trim().split("\n").slice(-3).join(" ").slice(0, 300) || "Could not read the parameters." };
    try {
        return JSON.parse(line);
    } catch {
        return { error: "Could not read the parameters." };
    }
}

/** A number as source text: whole numbers stay whole for integer parameters, floats keep a decimal point. */
export function formatValue(value, integer) {
    const v = Number(value);
    if (!Number.isFinite(v)) throw Error("Not a number");
    if (integer) return String(Math.round(v));
    const text = String(+v.toFixed(6));
    return /[.e]/.test(text) ? text : text + ".0";
}

/**
 * Write edits [{ name, value }] into the parameter file's text. info is a fresh
 * readParams() result for that file. Returns { text, changes: [{ name, from, to }] }.
 */
export function applyEdits(text, info, edits) {
    const lines = text.split("\n");
    const changes = [];
    for (const edit of edits) {
        const p = info.params.find((q) => q.name === edit.name);
        if (!p) throw Error(`No parameter named ${edit.name}`);
        if (!p.editable) throw Error(`${p.label} is worked out from other values; change those instead`);
        let value = Number(edit.value);
        if (!Number.isFinite(value)) throw Error(`${p.label}: enter a number`);
        if (p.integer) value = Math.round(value);
        const line = lines[p.line - 1] ?? "";
        const old = line.slice(p.col, p.end_col);
        // The file changed since it was read: do not write into the wrong place.
        if (!/^[-+]?\s*\d/.test(old.trim()) || Number(old.replace(/\s/g, "")) !== Number(p.value)) throw Error(`${p.file || "The parameter file"} changed; reopen the parameters`);
        const next = formatValue(value, p.integer);
        if (next === old) continue;
        lines[p.line - 1] = line.slice(0, p.col) + next + line.slice(p.end_col);
        changes.push({ name: p.name, label: p.label, unit: p.unit, from: p.value, to: value });
    }
    return { text: lines.join("\n"), changes };
}

/** What a model.py run did, from its output. */
export function parseBuild(output, code) {
    const lines = String(output || "").split("\n");
    const rebuilt = [], cached = [], warnings = [], requirements = [];
    for (const l of lines) {
        let m;
        if ((m = l.match(/^\[part\] ([\w.-]+): built/))) rebuilt.push(m[1]);
        else if ((m = l.match(/^\[part\] ([\w.-]+): cached/))) cached.push(m[1]);
        else if ((m = l.match(/^\[warning\] (.*)/))) warnings.push(m[1].slice(0, 200));
        else if ((m = l.match(/^\[requirement\] (PASS|FAIL) (.*)/))) requirements.push({ passed: m[1] === "PASS", text: m[2].slice(0, 200) });
    }
    let error = null;
    if (code !== 0) {
        const tb = lines.findLastIndex((l) => l.startsWith("Traceback"));
        const tail = lines.slice(tb >= 0 ? tb : -8).filter((l) => l.trim());
        error = (tail.at(-1) || "The model did not build").slice(0, 300);
        // Point at the design's own file and line when the traceback names one.
        const where = tail.filter((l) => /File "\/work\//.test(l)).at(-1);
        const m = where?.match(/File "\/work\/([^"]+)", line (\d+)/);
        if (m) error += ` (${m[1]}, line ${m[2]})`;
    }
    return { ok: code === 0, rebuilt, cached, warnings, requirements, error };
}

/** The same fingerprint runtime/lib/sweep.py stamps its result with: every Python file of the design. */
export function sweepBasis(dir) {
    const files = fs.readdirSync(dir).filter((f) => f.endsWith(".py") && fs.statSync(path.join(dir, f)).isFile());
    const walk = (rel) => {
        for (const e of fs.readdirSync(path.join(dir, rel), { withFileTypes: true })) {
            const p = `${rel}/${e.name}`;
            if (e.isDirectory()) {
                if (!e.name.startsWith(".") && !e.name.startsWith("__")) walk(p);
            } else if (e.name.endsWith(".py")) files.push(p);
        }
    };
    if (fs.existsSync(path.join(dir, "parts")) && fs.statSync(path.join(dir, "parts")).isDirectory()) walk("parts");
    const hash = crypto.createHash("sha1");
    for (const f of files.sort()) hash.update(f).update("\0").update(fs.readFileSync(path.join(dir, f))).update("\0");
    return hash.digest("hex");
}

/** The sweep result for the design as it is now, or null when there is none or it is stale. */
export function readSweep(dir) {
    try {
        const report = JSON.parse(fs.readFileSync(path.join(dir, ".cache", "sweep.json"), "utf8"));
        return report.basis === sweepBasis(dir) ? report : null;
    } catch {
        return null;
    }
}

const RANGE = /\(\s*(-?\d+(?:\.\d+)?)\s*(?:\.\.|–|—|to)\s*(-?\d+(?:\.\d+)?)\s*\)/;

/**
 * Rewrite the (min..max) in each parameter's comment to the range the sweep found
 * to work. ranges: [{ name, lo, hi }]. Returns { text, changed: [names] }.
 */
export function narrowRanges(text, info, ranges) {
    const lines = text.split("\n");
    const changed = [];
    for (const r of ranges) {
        const p = info.params.find((q) => q.name === r.name);
        if (!p) continue;
        const line = lines[p.line - 1] ?? "";
        const hash = line.indexOf("#", p.end_col);
        if (hash < 0) continue;
        const comment = line.slice(hash);
        if (!RANGE.test(comment)) continue;
        // Round inward so the narrowed range stays inside what was shown to work.
        const fmt = (v, up) => {
            if (p.integer) return String(up ? Math.ceil(v) : Math.floor(v));
            const k = Math.abs(v) >= 10 ? 10 : 100;
            const n = (up ? Math.ceil(v * k - 1e-9) : Math.floor(v * k + 1e-9)) / k;
            return String(+n.toFixed(2));
        };
        lines[p.line - 1] = line.slice(0, hash) + comment.replace(RANGE, `(${fmt(r.lo, true)}..${fmt(r.hi, false)})`);
        changed.push(p.name);
    }
    return { text: lines.join("\n"), changed };
}
