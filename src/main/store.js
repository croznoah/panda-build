// Projects live in ~/Documents/Panda Build/<slug>/. The folder is the agent's
// workspace; chat state is kept in its .panda/ subfolder.
import { designTitle } from "../design-title.js";
import fs from "node:fs";
import path from "node:path";
import { randomUUID, createHash } from "node:crypto";
import { summarize, turnsOf, kindOf, simVerdict } from "./versions.js";
import { updateRevisions } from "./revisions.js";

/** Default canvas: the build volume of a common 220 mm printer. */
export const DEFAULT_CANVAS = { w: 220, d: 220, h: 250 };

/**
 * The Export menu saves into these top-level folders of the design, so people
 * find their files next to the design instead of in Downloads.
 */
export const EXPORT_FOLDERS = { stl: "stl", "3mf": "3mf", step: "step", iges: "iges", brep: "brep", glb: "gltf", obj: "obj", ply: "ply", drawings: "drawings", bom: "bom", report: "reports" };

// Working files that make up a design version. References are downloads that
// never change, and exports are the user's own copies that restoring must not
// remove, so both stay out of snapshots.
const SKIP = new Set([".panda", "refs", ".cache", ...Object.values(EXPORT_FOLDERS)]);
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

const readJson = (file) => {
    try {
        return JSON.parse(fs.readFileSync(file, "utf8"));
    } catch {
        return [];
    }
};
const newThreadId = () => "t" + Date.now().toString(36) + randomUUID().slice(0, 4);

/** A chat's name from its first message: the first line, with links shortened. The UI handles clipping. */
export function threadTitle(text) {
    const line = String(text || "")
        .split("\n")
        .map((l) => l.trim())
        .find(Boolean);
    if (!line) return "";
    const clean = line.replace(/https?:\/\/(?:www\.)?([^/\s]+)\S*/g, "$1").replace(/\s+/g, " ").trim();
    return capitalize(clean);
}

/** Chat names start with a capital letter, also ones saved before this rule. */
const capitalize = (text) => String(text || "").replace(/^\p{Ll}/u, (c) => c.toUpperCase());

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
        const now = new Date();
        const day = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((n) => String(n).padStart(2, "0")).join("-");
        const slug = `${day}-${id.slice(0, 6)}`;
        const dir = path.join(this.root, slug);
        fs.mkdirSync(path.join(dir, ".panda", "images"), { recursive: true });
        fs.mkdirSync(path.join(dir, "refs"), { recursive: true });
        const meta = { id, title: designTitle(title) || "New design", created: Date.now(), updated: Date.now(), cost: 0, canvas: { ...DEFAULT_CANVAS } };
        this.writeMeta(dir, meta);
        this.createThread(id);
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
        // Renaming to the same name is not an edit: leave the file and "last modified" alone.
        if (Object.keys(patch).length === 1 && "title" in patch && (designTitle(patch.title) || meta.title) === meta.title) return meta;
        const next = { ...meta, ...patch, updated: Date.now() };
        if ("title" in patch) next.title = designTitle(patch.title) || meta.title;
        this.writeMeta(meta.dir, next);
        return next;
    }

    // ---- Chat threads: each design holds any number of separate conversations
    // in .panda/threads/<thread>/ (history.json for the model, timeline.json for
    // the UI), listed in .panda/threads/index.json. They share the design's files.

    threadsFile(dir) {
        return path.join(dir, ".panda", "threads", "index.json");
    }

    /** The design's threads, oldest first. Designs from before threads get one, holding their chat. */
    threads(id) {
        const dir = this.dir(id);
        try {
            const list = JSON.parse(fs.readFileSync(this.threadsFile(dir), "utf8"));
            if (Array.isArray(list) && list.length) {
                for (const t of list) if (t.title) t.title = capitalize(t.title);
                return list;
            }
        } catch {}
        const tid = newThreadId();
        const folder = path.join(dir, ".panda", "threads", tid);
        fs.mkdirSync(folder, { recursive: true });
        let count = 0;
        for (const name of ["history.json", "timeline.json"]) {
            const legacy = path.join(dir, ".panda", name);
            if (fs.existsSync(legacy)) fs.renameSync(legacy, path.join(folder, name));
            else fs.writeFileSync(path.join(folder, name), "[]");
        }
        try {
            count = JSON.parse(fs.readFileSync(path.join(folder, "timeline.json"), "utf8")).filter((i) => i.kind === "user").length;
        } catch {}
        const first = readJson(path.join(folder, "timeline.json")).find((i) => i.kind === "user");
        const meta = this.meta(id);
        const thread = { id: tid, title: threadTitle(first?.text) || (count ? "Chat" : "New chat"), created: meta.created || Date.now(), updated: meta.updated || Date.now(), messages: count };
        this.writeThreads(dir, [thread]);
        return [thread];
    }

    writeThreads(dir, list) {
        const file = this.threadsFile(dir);
        fs.mkdirSync(path.dirname(file), { recursive: true });
        fs.writeFileSync(file + ".tmp", JSON.stringify(list, null, 1));
        fs.renameSync(file + ".tmp", file);
    }

    /** The thread a design opens on: the last one viewed, else the newest. */
    activeThread(id) {
        const list = this.threads(id);
        const want = this.meta(id).thread;
        return list.find((t) => t.id === want) || list.at(-1);
    }

    setActiveThread(id, tid) {
        const meta = this.meta(id);
        if (!this.threads(id).some((t) => t.id === tid) || meta.thread === tid) return;
        this.writeMeta(meta.dir, { ...meta, thread: tid });
    }

    /** Start a thread, or return an existing empty one so blank chats don't pile up. */
    createThread(id) {
        const dir = this.dir(id);
        const list = this.threads(id);
        const empty = list.find((t) => !t.messages);
        if (empty) return empty;
        const thread = { id: newThreadId(), title: "New chat", created: Date.now(), updated: Date.now(), messages: 0 };
        const folder = path.join(dir, ".panda", "threads", thread.id);
        fs.mkdirSync(folder, { recursive: true });
        fs.writeFileSync(path.join(folder, "history.json"), "[]");
        fs.writeFileSync(path.join(folder, "timeline.json"), "[]");
        this.writeThreads(dir, [...list, thread]);
        return thread;
    }

    /** Change a thread's index entry (title, counts, context usage). */
    updateThread(id, tid, patch) {
        const dir = this.dir(id);
        const list = this.threads(id);
        const thread = list.find((t) => t.id === tid);
        if (!thread) throw Error("Chat not found");
        if ("title" in patch) {
            const title = threadTitle(patch.title);
            if (!title) delete patch.title;
            else patch.title = title;
        }
        Object.assign(thread, patch);
        this.writeThreads(dir, list);
        return thread;
    }

    /** Delete a thread. The design always keeps at least one, so deleting the last leaves a fresh one. */
    deleteThread(id, tid) {
        const dir = this.dir(id);
        const list = this.threads(id).filter((t) => t.id !== tid);
        if (!/^[\w-]+$/.test(tid)) throw Error("Chat not found");
        fs.rmSync(path.join(dir, ".panda", "threads", tid), { recursive: true, force: true });
        this.writeThreads(dir, list);
        if (!list.length) return this.createThread(id);
        return list.at(-1);
    }

    load(id, tid) {
        const dir = this.dir(id);
        const thread = (tid && this.threads(id).find((t) => t.id === tid)) || this.activeThread(id);
        const folder = path.join(dir, ".panda", "threads", thread.id);
        const timeline = readJson(path.join(folder, "timeline.json"));
        // Recover titles saved by the old 48-character formatter on first open.
        if (thread.title.length <= 48 && thread.title.endsWith("…")) {
            const first = timeline.find(item => item.kind === "user");
            const title = threadTitle(first?.text);
            if (title.length > 48 && thread.title === title.slice(0, 47).replace(/\s+\S*$/, "") + "…") {
                thread.title = this.updateThread(id, thread.id, { title }).title;
            }
        }
        return { meta: this.meta(id), thread, history: readJson(path.join(folder, "history.json")), timeline };
    }

    save(id, { history, timeline }, tid) {
        const dir = this.dir(id);
        tid ||= this.activeThread(id).id;
        const folder = path.join(dir, ".panda", "threads", tid);
        // A thread deleted while its run was stopping is not brought back.
        if (!fs.existsSync(folder)) return;
        const write = (name, value) => {
            const file = path.join(folder, name);
            fs.writeFileSync(file + ".tmp", JSON.stringify(value));
            fs.renameSync(file + ".tmp", file);
        };
        if (history) write("history.json", history);
        if (timeline) {
            write("timeline.json", timeline);
            const list = this.threads(id);
            const thread = list.find((t) => t.id === tid);
            const messages = timeline.filter((i) => i.kind === "user").length;
            if (thread && thread.messages !== messages) {
                thread.messages = messages;
                thread.updated = Date.now();
                this.writeThreads(dir, list);
            }
        }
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

    /**
     * Snapshot the working files if they changed since the last version.
     * extra: { kind, prompt, summary, threadId, turnId, from } describes where it came from.
     */
    snapshot(id, label, extra = {}) {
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
        const version = { id: vid, createdAt: Date.now(), label: String(label || "Design updated").slice(0, 140), hash, parts, kind: extra.kind || "turn" };
        for (const key of ["prompt", "summary", "threadId", "turnId", "from"]) if (extra[key]) version[key] = String(extra[key]);
        list.push(version);
        fs.writeFileSync(path.join(dir, ".panda", "versions", "index.json"), JSON.stringify(list, null, 1));
        try {
            updateRevisions(dir, this.meta(id)?.title, vid);
        } catch (error) {
            console.error("Revisions:", error.message);
        }
        return version;
    }

    /**
     * Versions with what the History tab shows about each: the simulation
     * first saved with it and its thumbnail. Versions saved before summaries existed are matched to their
     * chat turn once, and the result is kept.
     */
    versionDetails(id) {
        const dir = this.dir(id);
        const root = path.join(dir, ".panda", "versions");
        const list = this.versions(id);
        if (this.backfillVersions(id, list)) fs.writeFileSync(path.join(root, "index.json"), JSON.stringify(list, null, 1));
        const json = (vid, rel) => {
            try {
                return JSON.parse(fs.readFileSync(path.join(root, vid, "files", rel), "utf8"));
            } catch {
                return null;
            }
        };
        let prevSim = null;
        return list.map(({ hash, backfilled, ...v }) => {
            const sim = simVerdict(json(v.id, "simulation/summary.json"));
            const thumbFile = path.join(root, v.id, "thumb.png");
            const out = {
                ...v,
                kind: kindOf(v),
                // Only a simulation first saved with this version belongs to it.
                sim: sim && sim.id !== prevSim?.id ? sim : null,
                thumb: fs.existsSync(thumbFile) ? "data:image/png;base64," + fs.readFileSync(thumbFile).toString("base64") : null,
            };
            if (sim) prevSim = sim;
            return out;
        });
    }

    /** Find the chat turn, and Panda's reply, behind versions saved without them. */
    backfillVersions(id, list) {
        const todo = list.filter((v) => !v.backfilled && !v.summary && kindOf(v) === "turn");
        if (!todo.length) return false;
        const turns = [];
        for (const t of this.threads(id)) {
            const timeline = readJson(path.join(this.dir(id), ".panda", "threads", t.id, "timeline.json"));
            for (const turn of turnsOf(timeline)) turns.push({ ...turn, threadId: t.id });
        }
        for (const v of todo) {
            v.backfilled = 1;
            const first = String(v.prompt || v.label).split("\n")[0].trim().slice(0, 140);
            // The latest message with this text sent before the version was saved.
            const turn = turns
                .filter((t) => t.time <= v.createdAt && t.text.split("\n")[0].trim().slice(0, 140) === first)
                .sort((a, b) => b.time - a.time)[0];
            if (!turn) continue;
            v.threadId = turn.threadId;
            v.turnId = turn.userId;
            const summary = summarize(turn.reply);
            if (summary) v.summary = summary;
        }
        return true;
    }

    saveVersionThumb(id, vid, data) {
        const dir = path.join(this.dir(id), ".panda", "versions", String(vid));
        if (!/^\d+$/.test(String(vid)) || !fs.existsSync(dir) || !String(data).startsWith("data:image/png;base64,")) return false;
        fs.writeFileSync(path.join(dir, "thumb.png"), Buffer.from(data.split(",")[1], "base64"));
        return true;
    }

    /** Version thumbnails are drawn in the design's colours: drop them when those change. */
    clearVersionThumbs(id) {
        const root = path.join(this.dir(id), ".panda", "versions");
        for (const v of this.versions(id)) fs.rmSync(path.join(root, v.id, "thumb.png"), { force: true });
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
        // The copy takes the source's chats in place of its own blank one.
        fs.rmSync(path.join(created.dir, ".panda", "threads"), { recursive: true, force: true });
        fs.cpSync(from.dir, created.dir, {
            recursive: true,
            filter: (src) => !src.startsWith(path.join(from.dir, ".cache")) && !["versions", "builds"].some((d) => src.startsWith(path.join(from.dir, ".panda", d))) && !["project.json", "progress.json"].some((f) => src.endsWith(path.join(".panda", f))) && !src.endsWith("thumb.png"),
        });
        if (vid) this.restore(id, vid, created.id);
        this.writeMeta(created.dir, { ...created, cost: from.cost || 0, updated: Date.now() });
        this.snapshot(created.id, vid ? "Copied from an earlier version" : "Copied from " + from.title, { kind: "copy" });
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
        // Designs copied in by hand may not have the folder yet.
        fs.mkdirSync(path.join(dir, ".panda", "images"), { recursive: true });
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
