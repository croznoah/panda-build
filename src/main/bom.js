// Bill of materials: the printed parts from out/manifest.json and the bought
// hardware panda.hardware() listed in out/assembly.json.
import fs from "node:fs";
import path from "node:path";
import { identities } from "./revisions.js";

const readJson = (file, fallback) => {
    try {
        return JSON.parse(fs.readFileSync(file, "utf8"));
    } catch {
        return fallback;
    }
};

const words = (name) => String(name).replace(/[_-]+/g, " ").replace(/^\w/, (c) => c.toUpperCase());

/** { printed: [...], hardware: [...] } for a design folder. */
export function bomOf(dir) {
    const manifest = readJson(path.join(dir, "out/manifest.json"), []);
    const assembly = readJson(path.join(dir, "out/assembly.json"), {});
    const all = (Array.isArray(manifest) ? manifest : []).filter((p) => p && !p.reference);
    // A copy of another part (panda.export noticed the same solid) adds to its count.
    const copies = new Map();
    for (const p of all) if (p.instance_of) copies.set(p.instance_of, (copies.get(p.instance_of) || 0) + 1);
    const ids = identities(dir);
    const printed = all
        .filter((p) => !p.instance_of || !all.some((q) => q.name === p.instance_of))
        .map((p) => ({
            name: p.name,
            number: ids[p.name]?.number || null,
            rev: ids[p.name]?.rev || null,
            label: p.label || words(p.name),
            group: p.group || null,
            qty: 1 + (copies.get(p.name) || 0),
            size: p.size || null,
            volume_cm3: p.volume_cm3 ?? null,
            // Solid-part mass; the slicer's infill makes the real print lighter.
            mass_g: p.mass_g ?? null,
            material: p.material || null,
        }));
    // The same hardware listed twice is one row with both counts.
    const hardware = [];
    for (const h of Array.isArray(assembly.hardware) ? assembly.hardware : []) {
        if (!h?.name) continue;
        const same = hardware.find((x) => x.name === h.name && (x.spec || null) === (h.spec || null));
        if (same) same.qty += Number(h.qty) || 1;
        else hardware.push({ name: String(h.name), qty: Number(h.qty) || 1, spec: h.spec || null, note: h.note || null });
    }
    // Parts of one group stay together, in the order the groups first appear.
    const order = [...new Set(printed.map((p) => p.group))];
    printed.sort((a, b) => order.indexOf(a.group) - order.indexOf(b.group));
    return { printed, hardware };
}

const cell = (v) => {
    const s = v == null ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};

/** The BOM as CSV, one row per line item. */
export function bomCsv({ printed, hardware }) {
    const rows = [["Type", "Part number", "Rev", "Group", "Item", "Qty", "Spec / size", "Volume (cm3)", "Material", "Note"]];
    for (const p of printed) rows.push(["Printed", p.number || "", p.rev || "", p.group || "", p.label, p.qty, p.size ? p.size.map((v) => +v.toFixed(1)).join(" x ") + " mm" : "", p.volume_cm3 ?? "", p.material || "", ""]);
    for (const h of hardware) rows.push(["Hardware", "", "", "", h.name, h.qty, h.spec || "", "", "", h.note || ""]);
    return rows.map((r) => r.map(cell).join(",")).join("\n") + "\n";
}
