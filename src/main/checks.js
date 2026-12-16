// Keeping Panda's word tied to the model it built: the measured requirement
// checks shown at the end of a turn, a reply that quotes numbers the checks
// contradict, and parts that came out far from the plan.
import fs from "node:fs";
import path from "node:path";

const readJson = (file, fallback) => {
    try {
        return JSON.parse(fs.readFileSync(file, "utf8"));
    } catch {
        return fallback;
    }
};

export function readRequirements(dir) {
    const list = readJson(path.join(dir, "out/requirements.json"), []);
    return Array.isArray(list) ? list.filter((r) => r && typeof r.name === "string") : [];
}

export function readManifest(dir) {
    const list = readJson(path.join(dir, "out/manifest.json"), []);
    return Array.isArray(list) ? list : [];
}

export function readWarnings(dir) {
    const list = readJson(path.join(dir, "out/warnings.json"), []);
    return Array.isArray(list) ? list.map(String).slice(0, 20) : [];
}

const norm = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

/** Whether a quoted number agrees with the measured one, allowing for rounding. */
function agrees(quoted, value) {
    const decimals = (String(quoted).split(/[.,]/)[1] || "").length;
    const q = Number(String(quoted).replace(",", "."));
    const slack = Math.max(0.5 * 10 ** -decimals, Math.abs(value) * 0.02, 0.05);
    return Math.abs(q - value) <= slack + 1e-9;
}

/**
 * Statements in a reply that the checks contradict: "<requirement name>: 3.4 mm"
 * where the check measured something else, or "all checks pass" when some fail.
 * Conservative on purpose: only the requirement's own name next to a number counts.
 */
export function replyMismatches(reply, requirements) {
    const text = String(reply || "");
    const flat = norm(text);
    const out = [];
    const failing = requirements.filter((r) => r.passed === false);
    if (failing.length && /\b(all|every)\b[^.\n]{0,30}\b(checks?|requirements?)\b[^.\n]{0,20}\b(pass|passed|met|green|ok)\b/i.test(text)) {
        out.push({ kind: "claim", text: `The reply says every check passes, but ${failing.length} fail${failing.length === 1 ? "s" : ""}: ${failing.map((r) => `${r.name} (${r.value}${r.unit ? " " + r.unit : ""}, needs ${r.op} ${Array.isArray(r.target) ? r.target.join(" to ") : r.target})`).join("; ")}.` });
    }
    for (const r of requirements) {
        const value = Number(r.value);
        if (!Number.isFinite(value) || !r.name || norm(r.name).length < 6) continue;
        const key = norm(r.name);
        if (!flat.includes(key)) continue;
        // Find the same words in the original text and read the number after them.
        const pattern = new RegExp(key.split(" ").map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("[^a-z0-9]+"), "ig");
        let m;
        while ((m = pattern.exec(text))) {
            const after = text.slice(m.index + m[0].length, m.index + m[0].length + 28);
            // "Wall thickness: 1.6 mm", "Wall thickness is 1.6 mm", "Wall thickness (1.6 mm)".
            const n = after.match(/^\s*(?:[:=(]|is|of|at|was|now|reads|measures|→|->)?\s*(?:about|~|≈)?\s*([-+]?\d+(?:[.,]\d+)?)/i);
            if (n && !agrees(n[1], value)) {
                out.push({ kind: "value", name: r.name, quoted: n[1], value, unit: r.unit || "", text: `The reply gives ${r.name} as ${n[1]}${r.unit ? " " + r.unit : ""}, but the check measured ${value}${r.unit ? " " + r.unit : ""}.` });
            }
        }
    }
    const seen = new Set();
    return out.filter((m) => (seen.has(m.text) ? false : (seen.add(m.text), true)));
}

/** What Panda is told when its reply disagrees with the checks. */
export function correction(mismatches) {
    return [
        "Your reply disagrees with the model's own checks (out/requirements.json):",
        ...mismatches.map((m) => "- " + m.text),
        "Rewrite your final reply so every number and pass/fail claim matches the measured checks. If a check fails, say so plainly and what you would change. Do not rebuild unless the user's request is not met.",
    ].join("\n");
}

/**
 * Parts whose built size is far from the size planned with plan_parts (more than
 * 30% and 5 mm on some axis), or planned parts that were not built.
 */
export function planDeviation(plan, manifest) {
    if (!plan?.parts?.length || !Array.isArray(manifest) || !manifest.length) return [];
    const built = new Map(manifest.map((p) => [p.name, p]));
    const notes = [];
    for (const p of plan.parts) {
        const b = built.get(p.name);
        if (!b?.size || !p.size) continue;
        const off = [0, 1, 2].filter((i) => {
            const d = Math.abs(b.size[i] - p.size[i]);
            return d > 5 && d > 0.3 * Math.max(p.size[i], 1);
        });
        if (off.length) {
            const fmt = (s) => s.map((v) => +Number(v).toFixed(1)).join(" x ");
            notes.push(`${p.name} came out ${fmt(b.size)} mm; the plan said about ${fmt(p.size)} mm (${off.map((i) => "XYZ"[i]).join("")} differs)`);
        }
    }
    return notes;
}
