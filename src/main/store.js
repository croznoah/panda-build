// Projects live in ~/Documents/Panda Build/<slug>/. The folder is the agent's
// workspace; chat state is kept in its .panda/ subfolder.
import { designTitle } from "../design-title.js";
import fs from "node:fs";
import path from "node:path";
import { randomUUID, createHash } from "node:crypto";

/** Default canvas: the build volume of a common 220 mm printer. */
export const DEFAULT_CANVAS = { w: 220, d: 220, h: 250 };

// Working files that make up a design version. References are downloads that
// never change, so they stay out of snapshots.
const SKIP = new Set([".panda", "refs"]);
function walkFiles(dir, rel = "", out = []) {
    for (const e of fs.readdirSync(path.join(dir, rel), { withFileTypes: true })) {
        const p = rel ? `${rel}/${e.name}` : e.name;
        if (!rel && SKIP.has(e.name)) continue;
        if (e.name === "__pycache__") continue;
        if (e.isDirectory()) walkFiles(dir, p, out);
        else if (e.isFile() && fs.statSync(path.join(dir, p)).size < 50_000_000) out.push(p);
    }
    return out;
}

export class Store {
    constructor(root) {
        this.root = root;
        fs.mkdirSync(root, { recursive: true });
    }

    dir(id) {
        const meta = this.list().find((p) => p.id === id);
        if (!meta) throw Error("Project not found");
        return meta.dir;
    }

    list() {
        const out = [];
        for (const name of fs.readdirSync(this.root)) {
            const file = path.join(this.root, name, ".panda", "project.json");
            try {
                const meta = JSON.parse(fs.readFileSync(file, "utf8"));
                out.push({ ...meta, dir: path.join(this.root, name) });
            } catch {}
        }
        return out.sort((a, b) => b.updated - a.updated);
    }

    create(title = "New design") {
        const id = randomUUID();
        const slug = `${new Date().toISOString().slice(0, 10)}-${id.slice(0, 6)}`;
        const dir = path.join(this.root, slug);
        fs.mkdirSync(path.join(dir, ".panda", "images"), { recursive: true });
        fs.mkdirSync(path.join(dir, "refs"), { recursive: true });
        const meta = { id, title: designTitle(title) || "New design", created: Date.now(), updated: Date.now(), cost: 0, canvas: { ...DEFAULT_CANVAS } };
        this.writeMeta(dir, meta);
        fs.writeFileSync(path.join(dir, ".panda", "history.json"), "[]");
        fs.writeFileSync(path.join(dir, ".panda", "timeline.json"), "[]");
        return { ...meta, dir };
    }

    writeMeta(dir, meta) {
        const { dir: _omit, ...data } = meta;
        fs.writeFileSync(path.join(dir, ".panda", "project.json"), JSON.stringify(data, null, 1));
    }

    meta(id) {
        return this.list().find((p) => p.id === id);
    }

    update(id, patch) {
        const meta = this.meta(id);
        const next = { ...meta, ...patch, updated: Date.now() };
        if ("title" in patch) next.title = designTitle(patch.title) || meta.title;
        this.writeMeta(meta.dir, next);
        return next;
    }

    load(id) {
        const dir = this.dir(id);
        const read = (name) => {
            try {
                return JSON.parse(fs.readFileSync(path.join(dir, ".panda", name), "utf8"));
            } catch {
                return [];
            }
        };
        return { meta: this.meta(id), history: read("history.json"), timeline: read("timeline.json") };
    }

    save(id, { history, timeline }) {
        const dir = this.dir(id);
        const write = (name, value) => {
            const file = path.join(dir, ".panda", name);
            fs.writeFileSync(file + ".tmp", JSON.stringify(value));
            fs.renameSync(file + ".tmp", file);
        };
        if (history) write("history.json", history);
        if (timeline) write("timeline.json", timeline);
    }

    // ---- Versions: a snapshot of the working files after each agent turn.

    versions(id) {
        try {
            return JSON.parse(fs.readFileSync(path.join(this.dir(id), ".panda", "versions", "index.json"), "utf8"));
        } catch {
            return [];
        }
    }

    hashFiles(dir) {
        const h = createHash("sha1");
        for (const f of walkFiles(dir).sort()) h.update(f + "\0").update(fs.readFileSync(path.join(dir, f)));
        return h.digest("hex");
    }

    /** Snapshot the working files if they changed since the last version. */
    snapshot(id, label, prompt) {
        const dir = this.dir(id);
        const files = walkFiles(dir);
        if (!files.some((f) => f.startsWith("out/") || f === "model.py")) return null;
        const hash = this.hashFiles(dir);
        const list = this.versions(id);
        if (list.at(-1)?.hash === hash) return null;
        const vid = String(Date.now());
        const dest = path.join(dir, ".panda", "versions", vid, "files");
        for (const f of files) {
            fs.mkdirSync(path.dirname(path.join(dest, f)), { recursive: true });
            fs.copyFileSync(path.join(dir, f), path.join(dest, f));
        }
        let parts = 0;
        try {
            parts = JSON.parse(fs.readFileSync(path.join(dir, "out/manifest.json"), "utf8")).length;
        } catch {}
        const version = { id: vid, createdAt: Date.now(), label: String(label || "Design updated").slice(0, 140), hash, parts, ...(prompt ? { prompt: String(prompt) } : {}) };
        list.push(version);
        fs.writeFileSync(path.join(dir, ".panda", "versions", "index.json"), JSON.stringify(list, null, 1));
        return version;
    }

    /** Replace the working files with a version's files. */
    restore(id, vid, target = id) {
        const version = this.versions(id).find((v) => v.id === vid);
        if (!version) throw Error("Version not found");
        const src = path.join(this.dir(id), ".panda", "versions", vid, "files");
        const dir = this.dir(target);
        for (const f of walkFiles(dir)) fs.rmSync(path.join(dir, f));
        for (const f of walkFiles(src)) {
            fs.mkdirSync(path.dirname(path.join(dir, f)), { recursive: true });
            fs.copyFileSync(path.join(src, f), path.join(dir, f));
        }
        return version;
    }

    /** Duplicate a design, optionally at one of its versions. */
    copy(id, vid = null) {
        const from = this.meta(id);
        const created = this.create("Copy of " + from.title);
        fs.cpSync(from.dir, created.dir, {
            recursive: true,
            filter: (src) => !src.startsWith(path.join(from.dir, ".panda", "versions")) && !src.endsWith(path.join(".panda", "project.json")) && !src.endsWith("thumb.png"),
        });
        if (vid) this.restore(id, vid, created.id);
        this.writeMeta(created.dir, { ...created, cost: from.cost || 0, updated: Date.now() });
        this.snapshot(created.id, vid ? "Copied from an earlier version" : "Copied from " + from.title);
        return this.meta(created.id);
    }

    thumb(id) {
        const file = path.join(this.dir(id), ".panda", "thumb.png");
        try {
            const st = fs.statSync(file);
            return { data: "data:image/png;base64," + fs.readFileSync(file).toString("base64"), at: st.mtimeMs };
        } catch {
            return null;
        }
    }

    /** Store an image for the chat history; returns its path relative to the project. */
    saveImage(id, buffer, ext = "jpg") {
        const dir = this.dir(id);
        const name = `.panda/images/${Date.now()}-${randomUUID().slice(0, 6)}.${ext}`;
        fs.writeFileSync(path.join(dir, name), buffer);
        return name;
    }
}

/** Resolve a workspace-relative path, refusing anything that escapes the project. */
export function resolveIn(dir, rel) {
    const clean = String(rel || "").replace(/^\/work\/?/, "");
    const full = path.resolve(dir, clean);
    if (full !== dir && !full.startsWith(dir + path.sep)) throw Error("Path must stay inside the project folder");
    if (fs.existsSync(full)) {
        const real = fs.realpathSync(full);
        if (real !== fs.realpathSync(dir) && !real.startsWith(fs.realpathSync(dir) + path.sep))
            throw Error("Path must stay inside the project folder");
    }
    return full;
}
