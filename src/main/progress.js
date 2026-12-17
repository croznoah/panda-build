// What the Model tab shows about Panda's work on a design: the stage it is in, the parts it
// plans to build, each model it builds during a turn and the latest image it looked at.
// Kept in .panda/progress.json; each build's meshes go to .panda/builds/<n>/out/ so the
// viewer loads them the same way as a saved version.
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { checkSummary } from "../check-summary.js";
import { writeJson } from "./files.js";

export const STAGES = ["research", "measure", "plan", "model", "verify"];
const MAX_BUILDS = 40;
const MAX_PLANNED = 24;

/** The stage a tool call belongs to, or null when it does not move the work to another stage. */
export function stageOf(name, args = {}) {
    if (name === "web_search" || name === "download" || name.startsWith("browser_")) return "research";
    if (name === "view_image" || name === "rectify") return "measure";
    if (name === "plan_parts") return "plan";
    if (name === "write_file" || name === "edit_file") {
        const file = String(args.path || "");
        if (file.endsWith("notes.md")) return "plan";
        if (/(^|\/)(model|params)\.py$|(^|\/)parts\/[^/]+\.py$/.test(file)) return "model";
        return null;
    }
    if (name === "render" || name === "compare") return "verify";
    if (name === "bash") {
        const command = String(args.command || "");
        if (/\bmodel\.py\b/.test(command)) return "model";
        if (/\bsimulat|\binterference\b|\bclearance\b|-m drawing\b/.test(command)) return "verify";
    }
    return null;
}

/** The parts of a plan_parts call, checked. Throws a message the agent can act on. */
export function planParts(parts) {
    if (!Array.isArray(parts) || !parts.length) throw Error("parts must be a non-empty list.");
    const out = [];
    for (const p of parts.slice(0, MAX_PLANNED)) {
        const name = String(p?.name || "").trim();
        if (!/^[\w.-]{1,60}$/.test(name)) throw Error(`Part name "${name}" must be the name you will pass to panda.export (letters, digits, _ . -).`);
        const size = Array.isArray(p.size) ? p.size.map(Number) : [];
        if (size.length !== 3 || size.some((v) => !(v > 0 && v < 10000))) throw Error(`${name}: size must be [x, y, z] in mm, each above 0.`);
        const center = Array.isArray(p.center) ? p.center.map(Number) : [0, 0, size[2] / 2];
        if (center.length !== 3 || center.some((v) => !Number.isFinite(v))) throw Error(`${name}: center must be [x, y, z] in mm.`);
        out.push({ name, label: String(p.label || "").trim().slice(0, 60), size, center, reference: !!p.reference });
    }
    return out;
}

/** The first sentence of what Panda said it is about to do, as a caption: "Add the nut trap". */
export function intentOf(text) {
    let s = String(text || "")
        .replace(/`([^`]*)`/g, "$1")
        .replace(/(\*\*|__)(.+?)\1/g, "$2")
        .replace(/\s+/g, " ")
        .trim();
    if (!s) return "";
    s = s.split(/(?<=[.!?])\s/)[0].replace(/[.!?:]+$/, "");
    s = s.replace(/^(?:(?:now|next|then|first|okay|ok)[,:]?\s+)?(?:I[’']ll|I will|I am going to|I[’']m going to|let me|let[’']s)\s+(?:(?:now|next|then|first|also)\s+)?/i, "");
    s = s.charAt(0).toUpperCase() + s.slice(1);
    return s.length > 140 ? s.slice(0, 137).replace(/\s+\S*$/, "") + "…" : s;
}

const nameOf = (p) => p.label || p.name.replace(/[_-]+/g, " ").replace(/^\w/, (c) => c.toUpperCase());
const dims = (size) => size.map((v) => (v >= 100 ? Math.round(v) : +v.toFixed(1))).join(" × ");

/**
 * The runtime's feature-level report for a build (out/changes.json, written by
 * runtime/lib/panda.py): each part, and the features whose faces changed since
 * the previous model.py run. Small enough to keep with every build.
 */
export function detailsOf(changes, manifest) {
    const report = changes?.since_last_run;
    if (!report || typeof report !== "object") return null;
    const label = new Map((manifest || []).map((p) => [p.name, nameOf(p)]));
    const ref = new Set((manifest || []).filter((p) => p.reference).map((p) => p.name));
    return Object.entries(report)
        .filter(([part]) => !ref.has(part))
        .slice(0, 12)
        .map(([part, e]) => ({
            part,
            label: label.get(part) || nameOf({ name: part }),
            status: e.status === "changed" || e.status === "added" || e.status === "removed" ? e.status : "unchanged",
            features: Object.entries(e.features || {})
                .slice(0, 8)
                .map(([name, f]) => ({ name: name.replace(/_/g, " "), moved: f.moved || 0, added: f.added || 0, removed: f.removed || 0, created: !!f.new_feature, gone: !!f.gone })),
            volume: typeof e.volume_cm3 === "number" ? e.volume_cm3 : null,
            size: Array.isArray(e.size_mm) ? e.size_mm : null,
        }));
}

/** What changed between two builds' manifests, in a few words. */
export function changeOf(before, after, details = null) {
    const printed = (list) => (list || []).filter((p) => !p.reference && Array.isArray(p.size));
    const now = printed(after);
    if (!before) return now.length === 1 ? `First build: ${nameOf(now[0])}` : `First build: ${now.length} parts`;
    const was = new Map(printed(before).map((p) => [p.name, p]));
    const added = now.filter((p) => !was.has(p.name));
    const removed = [...was.values()].filter((p) => !now.some((q) => q.name === p.name));
    const resized = now.filter((p) => was.has(p.name) && p.size.some((v, i) => Math.abs(v - was.get(p.name).size[i]) > 0.05));
    const said = [];
    if (added.length) said.push(`Added ${added.map(nameOf).join(", ")}`);
    if (removed.length) said.push(`Removed ${removed.map(nameOf).join(", ")}`);
    if (resized.length) said.push(`${nameOf(resized[0])} now ${dims(resized[0].size)} mm` + (resized.length > 1 ? ` (+${resized.length - 1} more resized)` : ""));
    if (!said.length && details) {
        // Same sizes: name the features that changed instead.
        const changed = details.filter((d) => d.status === "changed" && d.features.length);
        if (!changed.length) return details.some((d) => d.status !== "unchanged") ? "Details changed" : "No geometry change";
        const first = changed[0];
        const names = first.features.map((f) => f.name);
        const what = names.length > 2 ? `${names.slice(0, 2).join(", ")} and ${names.length - 2} more` : names.join(" and ");
        return `Changed ${what} on ${first.label}` + (changed.length > 1 ? ` and ${changed.length - 1} other part${changed.length > 2 ? "s" : ""}` : "");
    }
    return said.join(" · ") || "Same sizes, details changed";
}

function readJson(file, fallback) {
    try {
        return JSON.parse(fs.readFileSync(file, "utf8"));
    } catch {
        return fallback;
    }
}

const blank = () => ({ stage: null, visited: [], look: null, builds: [], plan: null, base: null });
const partsOf = (manifest) => manifest.map((p) => ({ name: p.name, label: p.label || "", size: p.size, reference: !!p.reference }));

export class Progress {
    constructor(store, send) {
        this.store = store;
        this.send = send;
    }

    file(id) {
        return path.join(this.store.dir(id), ".panda", "progress.json");
    }

    get(id) {
        return { ...blank(), ...readJson(this.file(id), {}) };
    }

    save(id, state) {
        fs.mkdirSync(path.dirname(this.file(id)), { recursive: true });
        writeJson(this.file(id), state);
        this.send("progress:changed", { projectId: id, progress: state });
        return state;
    }

    update(id, change) {
        const state = this.get(id);
        change(state);
        return this.save(id, state);
    }

    /**
     * A new turn starts over: Panda plans again when it adds or reshapes parts. The parts
     * as they stand now are kept, so the turn's first build can say what it changed.
     */
    start(id) {
        const dir = this.store.dir(id);
        fs.rmSync(path.join(dir, ".panda", "builds"), { recursive: true, force: true });
        const manifest = readJson(path.join(dir, "out", "manifest.json"), []);
        return this.save(id, { ...blank(), base: Array.isArray(manifest) && manifest.length ? partsOf(manifest) : null });
    }

    stage(id, name, args) {
        const state = this.get(id);
        // Loading a skill opens the work; later ones belong to whatever stage it is in.
        let stage = stageOf(name, args) || (name === "skill" && !state.stage ? "research" : null);
        if (!stage) return;
        // Sizing calculations before there is a model are part of working out the requirements.
        if (stage === "verify" && name === "bash" && !state.visited.includes("model")) stage = "research";
        if (state.stage === stage) return;
        state.stage = stage;
        if (!state.visited.includes(stage)) state.visited.push(stage);
        this.save(id, state);
    }

    look(id, image, caption) {
        this.update(id, (s) => (s.look = { image, caption: String(caption || "").slice(0, 120), at: Date.now() }));
    }

    plan(id, parts) {
        const planned = planParts(parts);
        this.update(id, (s) => (s.plan = { at: Date.now(), parts: planned }));
        return planned;
    }

    /** Keep the model Panda just built as the next build of this turn, unless nothing changed. */
    build(id, caption) {
        const dir = this.store.dir(id);
        const manifest = readJson(path.join(dir, "out", "manifest.json"), []);
        if (!Array.isArray(manifest) || !manifest.length) return null;
        const files = ["out/manifest.json", "out/assembly.json", "out/requirements.json", ...manifest.flatMap((p) => [`out/${p.name}.stl`, `out/print/${p.name}.stl`])].filter((f) => fs.existsSync(path.join(dir, f)));
        const hash = crypto.createHash("sha1");
        for (const f of files) hash.update(f).update(fs.readFileSync(path.join(dir, f)));
        const digest = hash.digest("hex");
        const state = this.get(id);
        const last = state.builds.at(-1);
        if (last?.hash === digest) return null;
        const n = (last?.n || 0) + 1;
        const dest = path.join(dir, ".panda", "builds", String(n));
        for (const f of files) {
            fs.mkdirSync(path.dirname(path.join(dest, f)), { recursive: true });
            fs.copyFileSync(path.join(dir, f), path.join(dest, f));
        }
        const checks = readJson(path.join(dir, "out", "requirements.json"), []);
        const details = detailsOf(readJson(path.join(dir, "out", "changes.json"), null), manifest);
        const build = {
            n,
            at: Date.now(),
            hash: digest,
            caption: String(caption || "").slice(0, 160),
            change: changeOf(last?.parts || state.base, manifest, details),
            details,
            parts: partsOf(manifest),
            checks: checkSummary(checks),
        };
        state.builds.push(build);
        while (state.builds.length > MAX_BUILDS) {
            const old = state.builds.shift();
            fs.rmSync(path.join(dir, ".panda", "builds", String(old.n)), { recursive: true, force: true });
        }
        this.save(id, state);
        return build;
    }
}
