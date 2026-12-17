// Part numbers and revision letters, kept in .panda/revisions.json. A part gets a
// number the first time a saved version has it; its revision moves on (A, B, C…,
// skipping I and O as drawings do) when a saved version changes its geometry, and
// goes back to an earlier letter when the geometry returns to that revision's.
import fs from "node:fs";
import path from "node:path";
import { readState, writeJson, isObject } from "./files.js";

const LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ";
export const revLetter = (i) => (i < LETTERS.length ? LETTERS[i] : revLetter(Math.floor(i / LETTERS.length) - 1) + LETTERS[i % LETTERS.length]);

/** What identifies a part's geometry in the manifest: its size, volume and solid count. */
export const fingerprint = (p) => [...(p.size || []).map((v) => (+v).toFixed(2)), (+p.volume_cm3 || 0).toFixed(3), p.solids ?? 1].join("|");

/** Up to four capitals from the design's title: "Two-Compartment Pill Box" -> "TCPB". */
export function prefixOf(title) {
    const caps = String(title || "")
        .split(/[^A-Za-z0-9]+/)
        .filter(Boolean)
        .map((w) => w[0].toUpperCase())
        .join("")
        .slice(0, 4);
    return caps || "PB";
}

const file = (dir) => path.join(dir, ".panda", "revisions.json");

export function readRevisions(dir) {
    return readState(file(dir), (data) => isObject(data) && isObject(data.parts), () => recoverRevisions(dir)) || null;
}

/** Number the parts again from the saved versions, oldest first, for when revisions.json was damaged. */
function recoverRevisions(dir) {
    const root = path.join(dir, ".panda", "versions");
    let title = "";
    try {
        title = JSON.parse(fs.readFileSync(path.join(dir, ".panda", "project.json"), "utf8")).title;
    } catch {}
    const data = { prefix: prefixOf(title), next: 1, parts: {} };
    for (const version of fs.existsSync(root) ? fs.readdirSync(root).filter((v) => /^\d+$/.test(v)).sort((a, b) => a - b) : [])
        try {
            applyVersion(data, JSON.parse(fs.readFileSync(path.join(root, version, "files", "out", "manifest.json"), "utf8")), version);
        } catch {}
    return Object.keys(data.parts).length ? data : undefined;
}

/** part name -> { number, rev } for the BOM and the drawings' title blocks. */
export function identities(dir) {
    const data = readRevisions(dir);
    const out = {};
    for (const [name, p] of Object.entries(data?.parts || {})) out[name] = { number: p.number, rev: p.rev };
    // A copy of a part shares its number and revision.
    try {
        const manifest = JSON.parse(fs.readFileSync(path.join(dir, "out", "manifest.json"), "utf8"));
        for (const p of manifest) if (p.instance_of && out[p.instance_of]) out[p.name] = out[p.instance_of];
    } catch {}
    return out;
}

/** Bring revisions up to date with out/manifest.json for a newly saved version. */
export function updateRevisions(dir, title, version) {
    let manifest;
    try {
        manifest = JSON.parse(fs.readFileSync(path.join(dir, "out", "manifest.json"), "utf8"));
    } catch {
        return null;
    }
    const data = readRevisions(dir) || { prefix: prefixOf(title), next: 1, parts: {} };
    if (applyVersion(data, manifest, version)) {
        fs.mkdirSync(path.dirname(file(dir)), { recursive: true });
        writeJson(file(dir), data);
    }
    return data;
}

/** Number new parts and move on the revisions of changed ones. Returns whether anything did. */
function applyVersion(data, manifest, version) {
    let changed = false;
    for (const p of Array.isArray(manifest) ? manifest : []) {
        if (!p?.name || p.reference || p.instance_of) continue;
        const fp = fingerprint(p);
        const entry = data.parts[p.name];
        // Volumes are measured more accurately than they were: a part saved under the
        // old number is still the same revision.
        if (entry && p.volume_was_cm3 != null) {
            const was = fingerprint({ ...p, volume_cm3: p.volume_was_cm3 });
            for (const e of [entry, ...entry.history]) {
                if (e.fingerprint !== was) continue;
                e.fingerprint = fp;
                changed = true;
            }
        }
        if (!entry) {
            data.parts[p.name] = { number: `${data.prefix}-${String(data.next++).padStart(3, "0")}`, rev: "A", fingerprint: fp, history: [{ rev: "A", fingerprint: fp, version, at: Date.now() }] };
            changed = true;
        } else if (entry.fingerprint !== fp) {
            const earlier = entry.history.find((h) => h.fingerprint === fp);
            const used = new Set(entry.history.map((h) => h.rev));
            let rev = earlier?.rev;
            if (!rev) {
                let i = 0;
                while (used.has(revLetter(i))) i++;
                rev = revLetter(i);
                entry.history.push({ rev, fingerprint: fp, version, at: Date.now() });
            }
            entry.rev = rev;
            entry.fingerprint = fp;
            changed = true;
        }
    }
    return changed;
}
