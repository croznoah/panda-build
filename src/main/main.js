import { app, BrowserWindow, WebContentsView, ipcMain, shell, session, dialog, nativeTheme } from "electron";
import fs from "node:fs";
import http from "node:http";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { shades, themeOf } from "../renderer/lib/theme-color.js";
import { Store, resolveIn, DEFAULT_CANVAS } from "./store.js";
import { Sandbox } from "./sandbox.js";
import { AgentBrowser } from "./agent-browser.js";
import { createAdblock } from "./adblock.js";
import { runTurn } from "./agent.js";
import { parseParams, parseDerived, applyParams } from "./params.js";
import { EFFORTS, MODELS, validModel, setApiBase, DEFAULT_API_BASE } from "./llm.js";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const DEV_URL = process.env.VITE_DEV_URL;

// Local .env for development (OPENROUTER_API_KEY). Never required in production.
try {
    for (const line of fs.readFileSync(path.join(ROOT, ".env"), "utf8").split("\n")) {
        const m = line.match(/^\s*([A-Z_]+)\s*=\s*(.*)\s*$/);
        if (m && !process.env[m[1]]) process.env[m[1]] = m[2].replace(/^["']|["']$/g, "");
    }
} catch {}

if (process.env.PANDA_USER_DATA) app.setPath("userData", process.env.PANDA_USER_DATA);
app.setName("Panda Build");
// Wayland ignores BrowserWindow icon; the shell takes it from this desktop entry
// (installed by npm run setup:desktop), matched by app id.
if (process.platform === "linux") app.setDesktopName("panda-build.desktop");

// One-time move from the app's earlier name, Panda Studio.
function migrate() {
    const config = app.getPath("appData");
    const oldSettings = path.join(config, "Panda Studio", "settings.json");
    if (!process.env.PANDA_USER_DATA && fs.existsSync(oldSettings) && !fs.existsSync(settingsFile())) {
        fs.mkdirSync(path.dirname(settingsFile()), { recursive: true });
        fs.copyFileSync(oldSettings, settingsFile());
    }
    const docs = app.getPath("documents");
    const oldRoot = path.join(docs, "Panda Studio"),
        newRoot = path.join(docs, "Panda Build");
    if (!process.env.PANDA_PROJECTS && fs.existsSync(oldRoot) && !fs.existsSync(newRoot)) fs.renameSync(oldRoot, newRoot);
}

const settingsFile = () => path.join(app.getPath("userData"), "settings.json");
function loadSettings() {
    let s = {};
    try {
        s = JSON.parse(fs.readFileSync(settingsFile(), "utf8"));
    } catch {}
    return { effort: "medium", budget: 8, apiKey: "", apiBase: "", followAgent: true, theme: "system", adblock: true, ...s, model: validModel(s.model) };
}
function saveSettings(s) {
    fs.mkdirSync(path.dirname(settingsFile()), { recursive: true });
    fs.writeFileSync(settingsFile(), JSON.stringify({ ...s, model: validModel(s.model) }, null, 1), { mode: 0o600 });
}
const apiKey = () => loadSettings().apiKey || process.env.PANDA_API_KEY || process.env.OPENROUTER_API_KEY || "";
// A gateway URL from Settings, else PANDA_API_BASE (set when packaging a build for a class or club).
const applyApiBase = () => setApiBase(loadSettings().apiBase || process.env.PANDA_API_BASE || DEFAULT_API_BASE);

let win, view, browser, store, sandbox, adblock;
let adsBlocked = 0; // requests blocked on the current page
const runs = new Map(); // projectId -> AbortController
const pickers = new Map(); // projectId -> sandboxed face/edge picker (runtime/lib/pick.py)
const paramQueue = new Map(); // projectId -> promise of the running parameter rebuild
const userEdits = new Map(); // projectId -> Map(name -> { from, to }) of parameter edits the agent has not seen
const watchers = new Map();
let browserBounds = { x: 0, y: 0, width: 0, height: 0 };
let browserVisible = false;

const send = (channel, payload) => win && !win.isDestroyed() && win.webContents.send(channel, payload);

function layoutBrowser() {
    if (!view) return;
    const visible = browserVisible && browserBounds.width > 10 && browserBounds.height > 10;
    view.setVisible(visible);
    // Keep a real size while hidden so pages lay out and screenshots work.
    view.setBounds(
        visible
            ? browserBounds
            : { x: 0, y: 0, width: Math.max(browserBounds.width, 1100), height: Math.max(browserBounds.height, 800) },
    );
}

function createWindow() {
    win = new BrowserWindow({
        width: 1560,
        height: 980,
        minWidth: 1100,
        minHeight: 700,
        backgroundColor: nativeTheme.shouldUseDarkColors ? "#0e0e10" : "#ffffff",
        title: "Panda Build",
        icon: path.join(ROOT, "build/icon.png"),
        autoHideMenuBar: true,
        webPreferences: {
            preload: path.join(ROOT, "src/main/preload.cjs"),
            contextIsolation: true,
            sandbox: true,
            nodeIntegration: false,
        },
    });
    win.removeMenu();

    // The agent's browser: its own persistent profile, and Chrome's normal
    // user agent without the Electron and app tokens.
    const agentSession = session.fromPartition("persist:agent-browser");
    agentSession.setUserAgent(agentSession.getUserAgent().replace(/\s(?:Electron|panda-studio|panda-build)\/\S+/g, ""));
    agentSession.setPermissionRequestHandler((_wc, _perm, cb) => cb(false));
    agentSession.on("will-download", (event) => event.preventDefault());
    view = new WebContentsView({
        webPreferences: { session: agentSession, contextIsolation: true, sandbox: true, backgroundThrottling: false },
    });
    view.setBackgroundColor("#ffffff");
    adblock = createAdblock({
        session: agentSession,
        cacheFile: path.join(app.getPath("userData"), "adblock-engine.bin"),
        enabled: loadSettings().adblock,
        onBlocked: (request) => {
            if (request.tabId !== view.webContents.id) return;
            adsBlocked++;
            sendBlockedSoon();
        },
    });
    // A new page starts a fresh count.
    view.webContents.on("did-start-navigation", ({ isMainFrame, isSameDocument }) => {
        if (isMainFrame && !isSameDocument) adsBlocked = 0;
    });
    win.contentView.addChildView(view);
    view.setVisible(false);
    browser = new AgentBrowser({
        view,
        onNavigate: (url) => send("browser:state", browserState(url)),
    });
    for (const evt of ["did-start-loading", "did-stop-loading", "page-title-updated"])
        view.webContents.on(evt, () => send("browser:state", browserState()));

    win.webContents.setWindowOpenHandler(({ url }) => {
        if (/^https?:/.test(url)) shell.openExternal(url);
        return { action: "deny" };
    });
    win.webContents.on("will-navigate", (e, url) => {
        if (!DEV_URL || !url.startsWith(DEV_URL)) e.preventDefault();
    });
    if (DEV_URL) win.loadURL(DEV_URL);
    else win.loadFile(path.join(ROOT, "dist/index.html"));
    win.webContents.on("did-start-navigation", ({ isMainFrame, isSameDocument }) => {
        if (isMainFrame && !isSameDocument) closeTerminal();
    });
    win.webContents.on("render-process-gone", closeTerminal);
    win.on("closed", () => {
        closeTerminal();
        win = null;
    });
}

function browserState(url) {
    const wc = view.webContents;
    return {
        url: url || wc.getURL(),
        title: wc.getTitle(),
        loading: wc.isLoading(),
        canBack: wc.navigationHistory.canGoBack(),
        canForward: wc.navigationHistory.canGoForward(),
        adblock: adblock.enabled,
        adsBlocked: adblock.enabled ? adsBlocked : 0,
    };
}

// Blocked requests come in bursts while a page loads; update the count at most every 300 ms.
let blockedTimer = null;
function sendBlockedSoon() {
    if (blockedTimer) return;
    blockedTimer = setTimeout(() => {
        blockedTimer = null;
        send("browser:state", browserState());
    }, 300);
}

// Write new parameter values into model.py and re-run it. A failed run puts
// the old file back so the model never stays broken.
async function rebuildWithParams(id, changes) {
    if (runs.has(id)) return { error: "Panda is working on this design. Try again when it finishes." };
    const dir = store.dir(id);
    const file = path.join(dir, "model.py");
    let before;
    try {
        before = fs.readFileSync(file, "utf8");
    } catch {
        return { error: "This design has no model.py yet." };
    }
    const old = new Map(parseParams(before).map((p) => [p.name, p.text]));
    let after;
    try {
        after = applyParams(before, changes);
    } catch (error) {
        return { error: error.message };
    }
    if (after === before) return { ok: true, params: parseParams(before) };
    fs.writeFileSync(file, after);
    const r = await sandbox.run(dir, "python model.py", { timeoutMs: 180000, onOutput: (data) => send("terminal:data", { projectId: id, data }) });
    const tail = r.output.trim().split("\n").slice(-12).join("\n");
    if (r.code !== 0 || r.timedOut) {
        // The failed run may have cleared out/ before it broke: rebuild the old model.
        fs.writeFileSync(file, before);
        await sandbox.run(dir, "python model.py", { timeoutMs: 180000, onOutput: (data) => send("terminal:data", { projectId: id, data }) });
        return { error: r.timedOut ? "The model took too long to rebuild." : "The model failed with these values, so they were put back.", output: tail };
    }
    const now = parseParams(after);
    const edits = userEdits.get(id) || new Map();
    for (const p of now) {
        if (!(p.name in changes)) continue;
        const from = edits.get(p.name)?.from ?? old.get(p.name);
        if (from === p.text) edits.delete(p.name);
        else edits.set(p.name, { from, to: p.text });
    }
    userEdits.set(id, edits);
    return { ok: true, params: now, output: r.output.split("\n").filter((l) => l.startsWith("[")).slice(-12).join("\n") };
}

const shq = (v) => "'" + String(v).replace(/'/g, "'\\''") + "'";

// Engineering drawings (runtime/lib/drawing.py) from the current exports.
async function makeDrawings(id) {
    const dir = store.dir(id);
    const parts = modelInfo(dir).parts.filter((p) => !p.reference);
    if (!parts.length) return { error: "Build the model first: there are no parts to draw." };
    const meta = store.meta(id);
    const title = meta.title || "Panda Build design";
    const colors = shades(themeOf(meta), parts.length).join(",");
    const r = await sandbox.run(dir, `python -W ignore -m drawing --title ${shq(title)} --colors ${shq(colors)} --png`, {
        timeoutMs: 240000,
        onOutput: (data) => send("terminal:data", { projectId: id, data }),
    });
    if (r.code !== 0 || !fs.existsSync(path.join(dir, "out", "drawings", "drawings.pdf")))
        return { error: "The drawings could not be made: " + r.output.trim().split("\n").slice(-2).join(" ").slice(0, 300) };
    return { ok: true };
}

// Extra context for the agent's next turn: what the user pointed at and the
// parameters they changed themselves.
function turnContext(id, selections) {
    const lines = [];
    // Include small numerical summaries, never the mesh or the full field arrays.
    try {
        const file = resolveIn(store.dir(id), "simulation/summary.json");
        if (fs.existsSync(file) && fs.statSync(file).size < 32000) {
            lines.push("Latest simulation (check the STEP revision before reusing): " + fs.readFileSync(file, "utf8").slice(0, 3500));
        }
    } catch {}
    const edits = userEdits.get(id);
    if (edits?.size) {
        lines.push("The user changed these parameters in model.py with the Parameters tab (already rebuilt, keep them unless asked):");
        for (const [name, e] of edits) lines.push(`- ${name}: ${e.from} -> ${e.to}`);
        userEdits.delete(id);
    }
    const picked = (selections || []).filter((s) => s?.description).slice(0, 12);
    if (picked.length) {
        lines.push("The user selected these on the model (\"this\", \"here\" and \"these\" in the message refer to them). Coordinates are model.py coordinates in mm:");
        for (const s of picked) lines.push(`- ${String(s.description).slice(0, 400)}${s.point ? ` (clicked at ${s.point.map((v) => Number(v).toFixed(1)).join(", ")})` : ""}`);
    }
    return lines.join("\n");
}

// Watch a project's out/ folder so the viewer updates when the model is rebuilt.
function watchProject(id) {
    if (watchers.has(id)) return;
    const dir = store.dir(id);
    let timer;
    const notify = () => {
        clearTimeout(timer);
        timer = setTimeout(() => send("model:changed", { projectId: id, ...modelInfo(dir) }), 250);
    };
    const filesTimer = { t: null };
    let simulationTimer, summaryChanged = false;
    const w = fs.watch(dir, { recursive: true }, (_e, file) => {
        if (!file || file.startsWith(".panda")) return;
        if (file.startsWith("out")) notify();
        if (/^simulation[\\/](summary|study)\.json$/.test(file)) {
            clearTimeout(simulationTimer);
            summaryChanged ||= file.endsWith("summary.json");
            simulationTimer = setTimeout(() => {
                const completed = summaryChanged && fs.existsSync(path.join(dir, "simulation/summary.json"));
                summaryChanged = false;
                send("simulation:changed", { projectId: id, completed });
            }, 200);
        }
        clearTimeout(filesTimer.t);
        filesTimer.t = setTimeout(() => send("files:changed", { projectId: id }), 300);
    });
    watchers.set(id, w);
}

function modelInfo(dir) {
    let manifest = [];
    try {
        manifest = JSON.parse(fs.readFileSync(path.join(dir, "out/manifest.json"), "utf8"));
    } catch {}
    const exists = (p) => fs.existsSync(path.join(dir, p));
    const parts = manifest.filter((p) => exists(`out/${p.name}.stl`));
    let version = 0;
    try {
        version = fs.statSync(path.join(dir, "out/manifest.json")).mtimeMs;
    } catch {}
    return { parts, version };
}

function listFiles(dir) {
    const out = [];
    const walk = (rel, depth) => {
        if (depth > 4 || out.length > 400) return;
        for (const entry of fs.readdirSync(path.join(dir, rel), { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
            if (entry.name.startsWith(".")) continue;
            const p = rel ? `${rel}/${entry.name}` : entry.name;
            if (entry.isDirectory()) {
                out.push({ path: p, dir: true });
                walk(p, depth + 1);
            } else {
                const st = fs.statSync(path.join(dir, p));
                out.push({ path: p, size: st.size, mtime: st.mtimeMs });
            }
        }
    };
    walk("", 0);
    return out;
}

// Ask the renderer to draw the exports; it owns the three.js scene.
let renderSeq = 0;
const renderWaiters = new Map();
function requestRender(projectId, options) {
    const id = ++renderSeq;
    return new Promise((resolve) => {
        const timer = setTimeout(() => {
            renderWaiters.delete(id);
            resolve({ error: "Renderer timed out" });
        }, 30000);
        renderWaiters.set(id, (result) => {
            clearTimeout(timer);
            resolve(result);
        });
        const meta = store.meta(projectId);
        send("render:request", { id, projectId, ...options, canvas: meta.canvas || DEFAULT_CANVAS, theme: meta.theme || null });
    });
}

// The editor has one live interactive shell. A session id keeps late events
// from a previous editor or a restarted shell out of the current terminal.
let terminal = null;
function closeTerminal() {
    terminal?.shell.close();
    terminal = null;
}

function registerIpc() {
    ipcMain.handle("app:info", () => ({
        efforts: EFFORTS,
        effort: loadSettings().effort,
        sandbox: sandbox.available(),
        sandboxInfo: { ...sandbox.describe(), problem: sandbox.problem() },
        platform: process.platform,
        hasKey: !!apiKey(),
        models: MODELS,
        model: loadSettings().model,
        root: store.root,
    }));
    ipcMain.handle("settings:get", () => {
        const s = loadSettings();
        return {
            ...s,
            apiKey: s.apiKey ? "•".repeat(8) + s.apiKey.slice(-4) : "",
            envKey: !!(process.env.PANDA_API_KEY || process.env.OPENROUTER_API_KEY),
            envBase: process.env.PANDA_API_BASE || "",
            defaultBase: DEFAULT_API_BASE,
        };
    });
    ipcMain.handle("settings:set", (_e, patch) => {
        const s = loadSettings();
        const next = { ...s, ...patch };
        if (patch.apiKey !== undefined && /^•/.test(patch.apiKey)) next.apiKey = s.apiKey;
        if (patch.theme && ["system", "light", "dark"].includes(patch.theme)) nativeTheme.themeSource = patch.theme;
        saveSettings(next);
        applyApiBase();
        return true;
    });

    ipcMain.handle("projects:list", () =>
        store.list().map(({ dir, ...m }) => {
            const thumb = store.thumb(m.id);
            return { ...m, running: runs.has(m.id), thumb: thumb?.data || null, thumbAt: thumb?.at || 0, modelAt: modelInfo(dir).version };
        }),
    );
    ipcMain.handle("projects:thumb", (_e, id, data) => {
        if (!/^data:image\/png;base64,/.test(data)) return false;
        fs.writeFileSync(path.join(store.dir(id), ".panda", "thumb.png"), Buffer.from(data.split(",")[1], "base64"));
        return true;
    });
    ipcMain.handle("projects:canvas", (_e, id, canvas) => {
        const n = (v, d) => Math.min(2000, Math.max(20, Math.round(Number(v) || d)));
        const next = { w: n(canvas?.w, DEFAULT_CANVAS.w), d: n(canvas?.d, DEFAULT_CANVAS.d), h: n(canvas?.h, DEFAULT_CANVAS.h) };
        const meta = store.meta(id);
        store.writeMeta(meta.dir, { ...meta, canvas: next });
        return next;
    });
    ipcMain.handle("projects:theme", (_e, id, theme) => {
        if (!/^#[0-9a-f]{6}$/i.test(String(theme))) return false;
        const meta = store.meta(id);
        store.writeMeta(meta.dir, { ...meta, theme: theme.toLowerCase() });
        // Parts change colour with the theme, so the Drive thumbnail is redrawn.
        fs.rmSync(path.join(meta.dir, ".panda", "thumb.png"), { force: true });
        return true;
    });
    ipcMain.handle("projects:star", (_e, id, starred) => {
        const meta = store.meta(id);
        store.writeMeta(meta.dir, { ...meta, starred: !!starred });
        return true;
    });
    ipcMain.handle("projects:copy", (_e, id, vid) => {
        const { dir, ...meta } = store.copy(id, vid || null);
        return meta;
    });

    ipcMain.handle("versions:list", (_e, id) => store.versions(id).map(({ hash, ...v }) => v));
    ipcMain.handle("versions:restore", (_e, id, vid) => {
        if (runs.has(id)) return { error: "Stop the agent before restoring a version." };
        const version = store.versions(id).find((v) => v.id === vid);
        if (!version) return { error: "Version not found" };
        if (terminal?.projectId === id) terminal.shell.close();
        store.snapshot(id, "Before restoring an earlier version");
        store.restore(id, vid);
        const when = new Date(version.createdAt).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
        const { history, timeline } = store.load(id);
        timeline.push({ id: "restore" + Date.now(), kind: "note", text: `Restored the version from ${when}` });
        history.push({ role: "user", content: `[Note: I restored an earlier version of the design (${when}: ${version.label}). The files in the project folder now match that version; read them again before changing anything.]` });
        store.save(id, { history, timeline });
        store.snapshot(id, `Restored version from ${when}`);
        store.update(id, {});
        send("model:changed", { projectId: id, ...modelInfo(store.dir(id)) });
        send("files:changed", { projectId: id });
        return { ok: true };
    });
    ipcMain.handle("projects:create", () => {
        const { dir, ...meta } = store.create();
        return meta;
    });
    ipcMain.handle("projects:open", (_e, id) => {
        const { meta, timeline } = store.load(id);
        // Designs made before version history start with their current state.
        if (!store.versions(id).length && !runs.has(id)) store.snapshot(id, "Current design");
        watchProject(id);
        return { meta: { ...meta, canvas: meta.canvas || { ...DEFAULT_CANVAS }, dir: undefined, path: meta.dir }, timeline, running: runs.has(id), model: modelInfo(meta.dir) };
    });
    ipcMain.handle("projects:rename", (_e, id, title) => store.update(id, { title }));
    ipcMain.handle("projects:delete", async (_e, id) => {
        const { response } = await dialog.showMessageBox(win, {
            type: "warning",
            buttons: ["Move to Trash", "Cancel"],
            defaultId: 1,
            cancelId: 1,
            message: "Move this design to the Trash?",
            detail: "Its folder, references and exports go to the system Trash.",
        });
        if (response !== 0) return false;
        runs.get(id)?.abort();
        if (terminal?.projectId === id) closeTerminal();
        watchers.get(id)?.close();
        watchers.delete(id);
        pickers.get(id)?.close();
        pickers.delete(id);
        await shell.trashItem(store.dir(id));
        return true;
    });
    ipcMain.handle("projects:reveal", (_e, id, rel) => {
        const dir = store.dir(id);
        if (rel) shell.showItemInFolder(resolveIn(dir, rel));
        else shell.openPath(dir);
    });

    ipcMain.handle("files:list", (_e, id) => listFiles(store.dir(id)));
    ipcMain.handle("files:read", (_e, id, rel) => {
        const file = resolveIn(store.dir(id), rel);
        if (!fs.existsSync(file)) return { kind: "missing" };
        const st = fs.statSync(file);
        if (/\.(png|jpe?g|webp|gif)$/i.test(file))
            return { kind: "image", data: `data:image/${/png$/i.test(file) ? "png" : "jpeg"};base64,` + fs.readFileSync(file).toString("base64") };
        if (/\.pdf$/i.test(file)) return st.size > 100_000_000 ? { kind: "binary", size: st.size } : { kind: "pdf", size: st.size };
        if (st.size > 2_000_000 || /\.(stl|step|stp|3mf)$/i.test(file)) return { kind: "binary", size: st.size };
        return { kind: "text", text: fs.readFileSync(file, "utf8") };
    });
    ipcMain.handle("files:binary", (_e, id, rel) => {
        const file = resolveIn(store.dir(id), rel);
        const buf = fs.readFileSync(file);
        return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
    });
    // Export runs in two steps so the UI can show progress only while files are written:
    // the user picks a folder (files:exportDir), then files:export writes into it.
    // Only folders picked here and files written here can be opened afterwards.
    const CONVERT_FORMATS = new Set(["iges", "brep", "3mf", "obj", "ply", "glb"]);
    const exportDirs = new Set();
    const exported = new Set();
    ipcMain.handle("files:exportDir", async (_e, id, kind) => {
        if (!modelInfo(store.dir(id)).parts.some((p) => !p.reference)) return { error: "Build the model first: there are no parts to export." };
        const label = kind === "drawings" ? "drawings" : `${kind === "glb" ? "glTF" : String(kind).toUpperCase()} files`;
        const { canceled, filePaths } = await dialog.showOpenDialog(win, {
            title: `Export ${label}`,
            buttonLabel: "Export here",
            properties: ["openDirectory", "createDirectory"],
            defaultPath: app.getPath("downloads"),
        });
        if (canceled || !filePaths[0]) return { canceled: true };
        exportDirs.add(filePaths[0]);
        return { dir: filePaths[0] };
    });
    ipcMain.handle("files:export", async (_e, id, kind, target) => {
        if (!exportDirs.has(target)) return { error: "Choose a folder to export to." };
        const dir = store.dir(id);
        const parts = modelInfo(dir).parts.filter((p) => !p.reference);
        if (!parts.length) return { error: "Build the model first: there are no parts to export." };
        const meta = store.meta(id);
        const base = meta.title.replace(/[^\w -]+/g, "").trim().replace(/\s+/g, "-").slice(0, 40) || "panda";
        const written = [];
        const copy = (src, name) => {
            if (!fs.existsSync(src)) return;
            const out = path.join(target, name);
            fs.copyFileSync(src, out);
            written.push(out);
        };
        try {
            if (kind === "drawings") {
                const r = await makeDrawings(id);
                if (r.error) return { error: r.error };
                const folder = path.join(dir, "out", "drawings");
                copy(path.join(folder, "drawings.pdf"), `${base}-drawings.pdf`);
                for (const p of parts) copy(path.join(folder, `${p.name}.dxf`), `${base}-${p.name}.dxf`);
            } else if (kind === "step" || kind === "stl") {
                const ext = kind === "step" ? "step" : "stl";
                for (const p of parts) copy(path.join(dir, kind === "step" ? `out/step/${p.name}.step` : `out/print/${p.name}.stl`), `${base}-${p.name}.${ext}`);
            } else if (CONVERT_FORMATS.has(kind)) {
                // Other neutral formats are converted from the STEP files in the runtime.
                const folder = path.join(dir, "out", "export", kind);
                fs.rmSync(folder, { recursive: true, force: true });
                const colors = shades(themeOf(meta), parts.length).join(",");
                const r = await sandbox.run(dir, `python -W ignore -m convert export --fmt ${kind} --parts ${shq(parts.map((p) => p.name).join(","))} --colors ${shq(colors)} --out ${shq("out/export/" + kind)} --base ${shq(base)}`, {
                    timeoutMs: 180000,
                    onOutput: (data) => send("terminal:data", { projectId: id, data }),
                });
                const line = r.output.trim().split("\n").reverse().find((l) => l.startsWith("{"));
                const result = line ? JSON.parse(line) : null;
                if (!result?.ok) return { error: "Export failed: " + (result?.error || r.output.trim().split("\n").slice(-1)[0] || "unknown error").slice(0, 300) };
                for (const f of fs.readdirSync(folder)) copy(path.join(folder, f), f);
            } else {
                return { error: "Unknown export format." };
            }
        } catch (error) {
            return { error: "Export failed: " + error.message };
        }
        if (!written.length) return { error: "Nothing was exported. Rebuild the model and try again." };
        for (const f of written) exported.add(f);
        exported.add(target);
        // The drawings PDF is the file people want to look at; otherwise one file or the folder.
        const primary = kind === "drawings" ? written[0] : written.length === 1 ? written[0] : null;
        return { ok: true, folder: target, files: written, primary };
    });
    ipcMain.handle("files:openExported", (_e, target, mode) => {
        if (!exported.has(target)) return false;
        if (mode === "reveal") shell.showItemInFolder(target);
        else shell.openPath(target);
        return true;
    });

    // The printable measuring mat (runtime/assets), saved where the user picks and opened for printing.
    ipcMain.handle("mat:save", async (_e, paper) => {
        const name = `measuring-mat-${paper === "letter" ? "letter" : "a4"}.pdf`;
        const src = path.join(ROOT, "runtime", "assets", name);
        if (!fs.existsSync(src)) return false;
        const { canceled, filePath } = await dialog.showSaveDialog(win, {
            title: "Save the Panda measuring mat",
            defaultPath: path.join(app.getPath("downloads"), "panda-" + name),
            filters: [{ name: "PDF", extensions: ["pdf"] }],
        });
        if (canceled || !filePath) return false;
        fs.copyFileSync(src, filePath);
        shell.openPath(filePath);
        return true;
    });

    // Parameters tab: read and edit the numeric constants at the top of model.py.
    ipcMain.handle("params:get", (_e, id) => {
        try {
            return parseParams(fs.readFileSync(path.join(store.dir(id), "model.py"), "utf8"));
        } catch {
            return [];
        }
    });
    ipcMain.handle("params:derived", (_e, id) => {
        try {
            return parseDerived(fs.readFileSync(path.join(store.dir(id), "model.py"), "utf8"));
        } catch {
            return [];
        }
    });
    ipcMain.handle("requirements:get", (_e, id) => {
        try {
            const list = JSON.parse(fs.readFileSync(path.join(store.dir(id), "out", "requirements.json"), "utf8"));
            return Array.isArray(list) ? list.slice(0, 60) : [];
        } catch {
            return [];
        }
    });
    // Named sets of parameter values (like a CAD design table), kept in .panda/variants.json.
    const variantsFile = (id) => path.join(store.dir(id), ".panda", "variants.json");
    const readVariants = (id) => {
        try {
            const list = JSON.parse(fs.readFileSync(variantsFile(id), "utf8"));
            return Array.isArray(list) ? list : [];
        } catch {
            return [];
        }
    };
    ipcMain.handle("variants:list", (_e, id) => readVariants(id));
    ipcMain.handle("variants:save", (_e, id, name) => {
        const clean = String(name || "").trim().slice(0, 40);
        if (!clean) return { error: "Name the variant." };
        let params;
        try {
            params = parseParams(fs.readFileSync(path.join(store.dir(id), "model.py"), "utf8"));
        } catch {
            return { error: "This design has no model.py yet." };
        }
        const values = Object.fromEntries(params.map((p) => [p.name, p.value]));
        const list = readVariants(id).filter((v) => v.name !== clean);
        list.push({ name: clean, values, savedAt: Date.now() });
        fs.mkdirSync(path.dirname(variantsFile(id)), { recursive: true });
        fs.writeFileSync(variantsFile(id), JSON.stringify(list, null, 1));
        return { ok: true, variants: list };
    });
    ipcMain.handle("variants:delete", (_e, id, name) => {
        const list = readVariants(id).filter((v) => v.name !== name);
        fs.writeFileSync(variantsFile(id), JSON.stringify(list, null, 1));
        return list;
    });
    ipcMain.handle("variants:apply", (_e, id, name) => {
        const v = readVariants(id).find((x) => x.name === name);
        if (!v) return { error: "Variant not found" };
        let current;
        try {
            current = new Map(parseParams(fs.readFileSync(path.join(store.dir(id), "model.py"), "utf8")).map((p) => [p.name, p.value]));
        } catch {
            return { error: "This design has no model.py yet." };
        }
        // Only parameters that still exist and differ; ones added later keep their values.
        const changes = Object.fromEntries(Object.entries(v.values).filter(([k, val]) => current.has(k) && current.get(k) !== val));
        const job = (paramQueue.get(id) || Promise.resolve()).then(() => rebuildWithParams(id, changes));
        paramQueue.set(id, job.catch(() => {}));
        return job;
    });
    ipcMain.handle("params:set", (_e, id, changes) => {
        const job = (paramQueue.get(id) || Promise.resolve()).then(() => rebuildWithParams(id, changes));
        paramQueue.set(id, job.catch(() => {}));
        return job;
    });

    // UI studies and scripts in the Simulation skill share the sandbox and file format.
    const simulations = new Map();
    ipcMain.handle("simulation:request", async (_e, id, request) => {
        if (!["load", "report"].includes(request.action)) return { error: "Unknown viewer action." };
        if (simulations.has(id)) return { error: "A simulation is already running." };
        const dir = store.dir(id);
        const worker = sandbox.worker(dir, "simulation.py");
        simulations.set(id, worker);
        try {
            const reply = await worker.request(request, 180000);
            if (reply.error || request.action !== "report") return reply;
            const { canceled, filePath } = await dialog.showSaveDialog(win, {
                title: "Export simulation report",
                defaultPath: path.join(app.getPath("downloads"), "simulation.pdf"),
                filters: [{ name: "PDF", extensions: ["pdf"] }],
            });
            if (canceled || !filePath) return { canceled: true };
            fs.copyFileSync(resolveIn(dir, "simulation/report.pdf"), filePath);
            exported.add(filePath);
            return { path: filePath };
        } catch (error) {
            return { error: error.message };
        } finally {
            simulations.delete(id);
            worker.close();
        }
    });

    // Point at the model: name the B-rep face or edge under a clicked point.
    ipcMain.handle("pick:query", async (_e, id, request) => {
        let worker = pickers.get(id);
        if (!worker?.alive) {
            for (const [other, w] of pickers) if (other !== id) (w.close(), pickers.delete(other));
            worker = sandbox.worker(store.dir(id), "pick.py");
            pickers.set(id, worker);
        }
        return worker.request(request, 60000);
    });

    ipcMain.handle("agent:send", async (_e, { projectId, text, images, selections, files }) => {
        if (runs.has(projectId)) return { error: "Already running" };
        await paramQueue.get(projectId);
        const key = apiKey();
        if (!key) return { error: "Add an API key in Settings (an OpenRouter key, or the token for your class or club gateway)." };
        applyApiBase();
        const settings = loadSettings();
        const controller = new AbortController();
        runs.set(projectId, controller);
        const emit = (event) => send("agent:event", { projectId, ...event });
        emit({ kind: "running", running: true });
        const dir = store.dir(projectId);
        const ctx = {
            dir,
            browser,
            sandbox,
            onOutput: data => send("terminal:data", { projectId, data }),
            signal: controller.signal,
            render: (options) => requestRender(projectId, options),
        };
        const context = turnContext(projectId, selections);
        const picks = (selections || []).slice(0, 12).map((s) => ({ label: String(s.label || "").slice(0, 60), part: String(s.partLabel || "").slice(0, 60), thumb: typeof s.thumb === "string" && s.thumb.startsWith("data:image/png;base64,") ? s.thumb : null, color: /^#[0-9a-f]{6}$/i.test(s.color || "") ? s.color : null }));
        const attachments = (Array.isArray(files) ? files : [])
            .filter((f) => f && typeof f.name === "string" && /\.(step|stp|iges|igs|brep|brp|fcstd|stl|3mf|obj|ply|glb|gltf|off|dxf|svg|pdf)$/i.test(f.name) && f.bytes instanceof ArrayBuffer && f.bytes.byteLength <= 50 * 1024 * 1024)
            .slice(0, 6)
            .map((f) => ({ name: f.name, buffer: Buffer.from(f.bytes) }));
        runTurn({ store, projectId, text, images, files: attachments, context, picks, effort: settings.effort, model: settings.model, apiKey: key, ctx, emit, signal: controller.signal, budget: settings.budget })
            .catch((error) => emit({ kind: "item", item: { id: "err" + Date.now(), kind: "error", text: error.message } }))
            .finally(() => {
                try {
                    store.snapshot(projectId, String(text || "").split("\n")[0].trim() || "Design updated", String(text || "").trim());
                } catch (error) {
                    console.error("Snapshot failed:", error.message);
                }
                runs.delete(projectId);
                emit({ kind: "running", running: false });
            });
        return { ok: true };
    });
    ipcMain.handle("agent:stop", (_e, projectId) => {
        runs.get(projectId)?.abort();
        sandbox.killAll();
        return true;
    });

    ipcMain.on("render:result", (_e, { id, ...result }) => {
        const done = renderWaiters.get(id);
        if (!done) return;
        renderWaiters.delete(id);
        if (result.data) done({ buffer: Buffer.from(result.data.split(",")[1], "base64"), text: result.text, caption: result.caption });
        else done({ error: result.error || "Render failed" });
    });

    ipcMain.on("browser:bounds", (_e, { bounds, visible }) => {
        browserBounds = {
            x: Math.round(bounds.x),
            y: Math.round(bounds.y),
            width: Math.round(bounds.width),
            height: Math.round(bounds.height),
        };
        // Only start a search page when the panel first becomes visible.
        // The agent may already be navigating before the tab opens.
        const wc = view.webContents;
        if (visible && !browserVisible && !wc.isLoading() && (!wc.getURL() || wc.getURL() === "about:blank")) {
            wc.loadURL("https://duckduckgo.com/").catch(() => {});
        }
        browserVisible = visible;
        layoutBrowser();
    });
    ipcMain.handle("browser:navigate", async (_e, url) => {
        const target = /^https?:\/\//.test(url) ? url : /\.\w{2,}(\/|$)/.test(url) && !/\s/.test(url) ? "https://" + url : "https://html.duckduckgo.com/html/?q=" + encodeURIComponent(url);
        view.webContents.loadURL(target).catch(() => {});
    });
    ipcMain.handle("browser:control", (_e, action) => {
        const wc = view.webContents;
        if (action === "back" && wc.navigationHistory.canGoBack()) wc.navigationHistory.goBack();
        if (action === "forward" && wc.navigationHistory.canGoForward()) wc.navigationHistory.goForward();
        if (action === "reload") wc.reload();
        if (action === "stop") wc.stop();
        if (action === "external" && /^https?:/.test(wc.getURL())) shell.openExternal(wc.getURL());
    });
    ipcMain.handle("browser:state", () => browserState());
    ipcMain.handle("browser:adblock", async (_e, enabled) => {
        saveSettings({ ...loadSettings(), adblock: !!enabled });
        await adblock.setEnabled(enabled);
        adsBlocked = 0;
        view.webContents.reload();
        return browserState();
    });

    ipcMain.on("terminal:session", (event, { action, id, projectId, data, rows, cols }) => {
        if (event.sender !== win?.webContents || !id) return;
        if (action === "open" || action === "resize") {
            if (![rows, cols].every(n => Number.isInteger(n) && n > 0 && n <= 65535)) return;
        }
        if (action === "open") {
            closeTerminal();
            const output = payload => send("terminal:data", { id, projectId, ...payload });
            try {
                if (!sandbox.available()) throw Error(sandbox.problem() || "CAD runtime unavailable. Run npm run setup:runtime.");
                const shell = sandbox.openShell(store.dir(projectId), {
                    rows, cols,
                    onData: data => output({ data }),
                    onExit: () => {
                        if (terminal?.id !== id) return;
                        terminal = null;
                        output({ exited: true });
                    },
                });
                terminal = { id, projectId, shell };
            } catch (error) {
                output({ data: error.message + "\r\n", exited: true });
            }
        } else if (terminal?.id === id) {
            if (action === "close") closeTerminal();
            if (action === "input" && typeof data === "string") terminal.shell.send({ data });
            if (action === "resize") terminal.shell.send({ rows, cols });
        }
    });
}

// Receives pages shared from the user's own Chrome through the Send to Panda
// extension (for sites that block the built-in browser). Loopback only, JSON
// with a custom header, and only from extension origins, so ordinary web pages
// cannot post to it. A capture becomes a draft; nothing runs until the user sends.
export const CAPTURE_PORT = 7101;
function startCaptureServer() {
    const server = http.createServer((req, res) => {
        const origin = req.headers.origin || "";
        const fromExtension = /^chrome-extension:\/\/[a-p]{32}$/.test(origin);
        if (req.method === "OPTIONS" && fromExtension) {
            res.writeHead(204, {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Methods": "POST, GET",
                "Access-Control-Allow-Headers": "Content-Type, X-Panda-Capture",
            });
            return res.end();
        }
        if (!fromExtension) return res.writeHead(403).end();
        const cors = { "Access-Control-Allow-Origin": origin, "Content-Type": "application/json" };
        if (req.method === "GET" && req.url === "/capture") return res.writeHead(200, cors).end(JSON.stringify({ app: "Panda Build" }));
        if (req.method !== "POST" || req.url !== "/capture" || req.headers["x-panda-capture"] !== "1")
            return res.writeHead(400, cors).end("{}");
        let size = 0;
        const chunks = [];
        req.on("data", (c) => {
            size += c.length;
            if (size > 30_000_000) req.destroy();
            else chunks.push(c);
        });
        req.on("end", () => {
            try {
                const body = JSON.parse(Buffer.concat(chunks).toString("utf8"));
                const images = [body.image, ...(Array.isArray(body.images) ? body.images : [])]
                    .filter((im) => typeof im === "string" && /^data:image\/(jpeg|png);base64,[A-Za-z0-9+/]+=*$/.test(im) && im.length < 6_000_000)
                    .slice(0, 6);
                const ref = body.ref && typeof body.ref === "object" ? body.ref : {};
                const str = (v, n) => (typeof v === "string" ? v.slice(0, n) : "");
                const list = (v, n, m) => (Array.isArray(v) ? v.filter((x) => typeof x === "string").slice(0, n).map((x) => x.slice(0, m)) : []);
                const page = {
                    url: /^https?:\/\//.test(ref.url) ? str(ref.url, 1000) : "",
                    title: str(ref.title, 200),
                    specs: list(ref.specs, 60, 200),
                    dims: list(ref.dimLines, 40, 200),
                    imageLinks: list(ref.images, 6, 1000).filter((u) => /^https?:\/\//.test(u)),
                };
                if (!images.length && !page.url) throw Error("Empty capture");
                send("capture:received", { page, images });
                win?.show();
                win?.focus();
                res.writeHead(200, cors).end(JSON.stringify({ ok: true }));
            } catch (error) {
                res.writeHead(400, cors).end(JSON.stringify({ error: error.message }));
            }
        });
    });
    server.on("error", (e) => console.error("Capture server:", e.message));
    server.listen(CAPTURE_PORT, "127.0.0.1");
}

app.whenReady().then(() => {
    try {
        migrate();
    } catch (error) {
        console.error("Migration skipped:", error.message);
    }
    nativeTheme.themeSource = loadSettings().theme;
    store = new Store(process.env.PANDA_PROJECTS || path.join(app.getPath("documents"), "Panda Build"));
    sandbox = new Sandbox({ runtimeDir: path.join(ROOT, "runtime") });
    applyApiBase();
    registerIpc();
    createWindow();
    startCaptureServer();
});
app.on("window-all-closed", () => {
    for (const c of runs.values()) c.abort();
    sandbox?.killAll();
    app.quit();
});
