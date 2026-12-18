import { app, BrowserWindow, WebContentsView, ipcMain, shell, session, dialog, nativeTheme } from "electron";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { shades, themeOf } from "../renderer/lib/theme-color.js";
import { readState, writeJson, isObject } from "./files.js";
import { Store, resolveIn, DEFAULT_CANVAS, EXPORT_FOLDERS } from "./store.js";
import { Sandbox } from "./sandbox.js";
import { AgentBrowser } from "./agent-browser.js";
import { createAdblock } from "./adblock.js";
import { simulationSuggestions } from "./simulation-suggestions.js";
import { summarize, turnsOf } from "./versions.js";
import { runTurn, estimateContext, saveRef } from "./agent.js";
import { Progress, intentOf } from "./progress.js";
import { watchTree } from "./watch-tree.js";
import { readParams, applyEdits, parseBuild, readSweep, narrowRanges, sweepBasis } from "./params.js";
import { identities } from "./revisions.js";
import { bomOf, bomCsv } from "./bom.js";
import { installRuntime, runtimeState, compileRuntime } from "./runtime-setup.js";
import { EFFORTS, MODELS, DEFAULT_MODEL, AUTO_OTHER, validModel, setApiBase, usingOpenRouter, DEFAULT_API_BASE, contextWindow, loadContextWindows } from "./llm.js";

const IS_MAC = process.platform === "darwin";
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const DEV_URL = process.env.VITE_DEV_URL;

// Local .env for development (OPENROUTER_API_KEY). Never read by installed builds:
// users paste their own key in Settings.
if (!app.isPackaged) try {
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

// One copy of the app per profile: two would overwrite each other's designs and settings.
// Opening it again brings the running window forward.
const isFirst = app.requestSingleInstanceLock();
if (!isFirst) {
    console.log("Panda Build is already open.");
    app.quit();
}
app.on("second-instance", () => {
    if (!win || win.isDestroyed()) return;
    if (win.isMinimized()) win.restore();
    win.show();
    win.focus();
});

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

// The CAD runtime. A checkout uses runtime/ (npm run setup:runtime). An installed
// build ships runtime/lib, skills and assets unpacked next to app.asar, and installs
// Python and the CAD packages into the user's app data on first launch, with the uv
// binary bundled in its resources (scripts/dist.mjs).
const SHIPPED_RUNTIME = path.join(ROOT.replace(/app\.asar$/, "app.asar.unpacked"), "runtime");
const runtimeData = () => path.join(app.getPath("userData"), "runtime");
const pyDir = () => (app.isPackaged ? path.join(runtimeData(), "py") : path.join(SHIPPED_RUNTIME, "py"));
const bundledUv = () => {
    if (!app.isPackaged) return null;
    const uv = path.join(process.resourcesPath, "uv", process.platform === "win32" ? "uv.exe" : "uv");
    return fs.existsSync(uv) ? uv : null;
};
let runtimeJob = null; // the running install: { promise, step, lines }

function runtimeInfo() {
    const { installed, current } = runtimeState(pyDir());
    return { installable: !!bundledUv(), installed, current: !app.isPackaged || current, installing: !!runtimeJob, step: runtimeJob?.step || 0, lines: runtimeJob?.lines || [] };
}

function startRuntimeInstall() {
    if (runtimeJob) return runtimeJob.promise;
    const uv = bundledUv();
    if (!uv) return Promise.resolve({ error: "This build has no installer. Run npm run setup:runtime." });
    const job = (runtimeJob = { step: 1, lines: [] });
    job.promise = installRuntime({
        uv,
        pyDir: pyDir(),
        pythonDir: path.join(runtimeData(), "python"),
        onLine: (line, step) => {
            job.step = step;
            job.lines = [...job.lines, line].slice(-6);
            send("runtime:progress", { step, line });
        },
    })
        .then(() => (compileRuntime(pyDir(), path.join(SHIPPED_RUNTIME, "lib")), { ok: true }))
        .catch((error) => ({ error: error.message }))
        .then((result) => {
            runtimeJob = null;
            send("runtime:progress", { done: true, ...result });
            return result;
        });
    return job.promise;
}

const settingsFile = () => path.join(app.getPath("userData"), "settings.json");
function loadSettings() {
    let s = {};
    try {
        s = readState(settingsFile(), isObject) || {};
    } catch (error) {
        console.error("Settings:", error.message);
    }
    // Auto became the default in Dec 2026: a model left at the old default (Sol) moves to it once.
    // Settings saved since then carry autoDefault, so a later pick of Sol sticks.
    const model = !s.autoDefault && (!s.model || s.model === AUTO_OTHER) ? DEFAULT_MODEL : validModel(s.model);
    return { effort: "medium", budget: 8, apiKey: "", apiBase: "", theme: "system", adblock: true, ...s, model };
}
function saveSettings(s) {
    fs.mkdirSync(path.dirname(settingsFile()), { recursive: true });
    writeJson(settingsFile(), { ...s, model: validModel(s.model), autoDefault: true }, { mode: 0o600 });
}
const envKey = () => process.env.PANDA_API_KEY?.trim() || process.env.OPENROUTER_API_KEY?.trim() || "";
const apiKey = () => loadSettings().apiKey?.trim() || envKey();
// A gateway URL from Settings, else PANDA_API_BASE (set when packaging a build for a class or club).
const applyApiBase = () => setApiBase(loadSettings().apiBase || process.env.PANDA_API_BASE || DEFAULT_API_BASE);

let win, view, browser, store, sandbox, adblock, progress;
let adsBlocked = 0; // requests blocked on the current page
const runs = new Map(); // projectId -> { controller, threadId, inbox, next, abort }
const pickers = new Map(); // projectId -> sandboxed face/edge picker (runtime/lib/pick.py)
const watchers = new Map();
let browserBounds = { x: 0, y: 0, width: 0, height: 0 };
let browserVisible = false;
// Loading a page moves keyboard focus into the agent's browser, even while it is hidden
// and the user is typing in the app. It keeps focus only after the user clicks into it.
let userInBrowser = false;

function keepAppFocus() {
    // Deferred: a navigation hands focus to the page again right after its focus event.
    setTimeout(() => {
        if (userInBrowser || !win || win.isDestroyed() || !win.isFocused()) return;
        if (view?.webContents.isFocused()) win.webContents.focus();
    });
}

const send = (channel, payload) => win && !win.isDestroyed() && win.webContents.send(channel, payload);

function layoutBrowser() {
    if (!view) return;
    const visible = browserVisible && browserBounds.width > 10 && browserBounds.height > 10;
    view.setVisible(visible);
    if (!visible) {
        userInBrowser = false;
        keepAppFocus();
    }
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
        // No system title bar: the app's own headers drag the window. macOS keeps its
        // traffic lights inside the header; elsewhere the header draws its own controls.
        ...(IS_MAC ? { titleBarStyle: "hidden", trafficLightPosition: { x: 20, y: 23 } } : { frame: false }),
        webPreferences: {
            preload: path.join(ROOT, "src/main/preload.cjs"),
            contextIsolation: true,
            sandbox: true,
            nodeIntegration: false,
        },
    });
    win.removeMenu();
    for (const evt of ["maximize", "unmaximize", "enter-full-screen", "leave-full-screen"])
        win.on(evt, () => send("window:state", windowState()));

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
    // Rounded to sit inside the workspace card (BrowserPanel insets the page to match).
    view.setBorderRadius(BROWSER_RADIUS);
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
        beforeLoad: () => adblock.start(),
        onNavigate: (url) => send("browser:state", browserState(url)),
    });
    for (const evt of ["did-start-loading", "did-stop-loading", "page-title-updated"])
        view.webContents.on(evt, () => send("browser:state", browserState()));
    // The agent's own clicks raise the same event, so they are told apart by browser.inputAt.
    view.webContents.on("before-mouse-event", (_e, mouse) => {
        if (mouse.type === "mouseDown" && browserVisible && Date.now() - browser.inputAt > 1000) userInBrowser = true;
    });
    view.webContents.on("focus", keepAppFocus);
    win.webContents.on("focus", () => (userInBrowser = false));
    // Focus taken while the window was in the background comes back when it is raised.
    win.on("focus", keepAppFocus);

    // Electron shows no context menu of its own, and native popups are unreliable on Wayland,
    // so text fields and selected text get the edit menu drawn by the app (App.svelte).
    // Elements with their own menu (Drive cards, History) cancel the event, so this stays out of their way.
    win.webContents.on("context-menu", (_e, params) => {
        const { isEditable, selectionText, editFlags, misspelledWord, dictionarySuggestions, x, y } = params;
        if (!isEditable && !selectionText.trim()) return;
        send("edit:menu", { x, y, editable: isEditable, flags: { ...editFlags }, misspelled: isEditable ? misspelledWord : "", suggestions: dictionarySuggestions.slice(0, 5) });
    });
    win.webContents.setWindowOpenHandler(({ url }) => {
        if (/^https?:/.test(url)) shell.openExternal(url);
        return { action: "deny" };
    });
    win.webContents.on("will-navigate", (e, url) => {
        if (!DEV_URL || !url.startsWith(DEV_URL)) e.preventDefault();
    });
    if (DEV_URL) win.loadURL(DEV_URL);
    else win.loadFile(path.join(ROOT, "dist/index.html"));
    win.on("closed", () => {
        win = null;
    });
}

const windowState = () => ({ maximized: win.isMaximized(), fullscreen: win.isFullScreen() });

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

// How the Files tab treats a file, by extension. Anything else is read as text unless it looks binary.
const IMAGE_TYPES = { png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp", gif: "image/gif", bmp: "image/bmp", avif: "image/avif", ico: "image/x-icon" };
const BINARY_TYPES = new Set(["stl", "step", "stp", "3mf", "glb", "fcstd", "zip", "gz", "7z", "tar", "exe", "so", "dll", "bin", "npz", "npy", "pkl", "db", "sqlite", "mp4", "mov", "webm", "mp3", "wav", "woff", "woff2", "ttf", "otf"]);
// Corner radius of the browser page: the card's 20 px, less its 1 px border and the page's 6 px inset.
const BROWSER_RADIUS = 13;
const shq = (v) => "'" + String(v).replace(/'/g, "'\\''") + "'";
// 3D files the home page can import as a new design (2D drawings and PDFs need the agent).
const IMPORT_3D = /\.(step|stp|iges|igs|brep|brp|fcstd|stl|3mf|obj|ply|glb|gltf|off)$/i;

// Engineering drawings (runtime/lib/drawing.py) from the current exports.
async function makeDrawings(id) {
    const dir = store.dir(id);
    const parts = modelInfo(dir).parts.filter((p) => !p.reference);
    if (!parts.length) return { error: "Build the model first: there are no parts to draw." };
    const meta = store.meta(id);
    const title = meta.title || "Panda Build design";
    const colors = shades(themeOf(meta), parts.length).join(",");
    const revisions = JSON.stringify(identities(dir));
    const r = await sandbox.run(dir, `python -W ignore -m drawing --title ${shq(title)} --colors ${shq(colors)} --revisions ${shq(revisions)} --png`, { timeoutMs: 240000 });
    if (r.code !== 0 || !fs.existsSync(path.join(dir, "out", "drawings", "drawings.pdf")))
        return { error: "The drawings could not be made: " + r.output.trim().split("\n").slice(-2).join(" ").slice(0, 300) };
    return { ok: true };
}

const picksOf = (selections) =>
    (selections || []).slice(0, 12).map((s) => ({ label: String(s.label || "").slice(0, 60), part: String(s.partLabel || "").slice(0, 60), thumb: typeof s.thumb === "string" && s.thumb.startsWith("data:image/png;base64,") ? s.thumb : null, color: /^#[0-9a-f]{6}$/i.test(s.color || "") ? s.color : null }));

function startRun({ projectId, threadId, text, images, selections, files }, key) {
    applyApiBase();
    const settings = loadSettings();
    const controller = new AbortController();
    const run = { controller, threadId, started: Date.now(), inbox: { queue: [], deliver: null, closed: false }, next: null, abort: () => controller.abort() };
    runs.set(projectId, run);
    const emit = (event) => send("agent:event", { projectId, threadId, ...event });
    // The Model tab follows the work: its stage, planned parts, each build and the latest image.
    const track = (what) => {
        try {
            return what();
        } catch (error) {
            console.error("Progress:", error.message);
        }
    };
    track(() => progress.start(projectId));
    emit({ kind: "running", running: true, started: run.started });
    const dir = store.dir(projectId);
    const ctx = {
        dir,
        browser,
        sandbox,
        signal: controller.signal,
        render: (options) => requestRender(projectId, options),
        plan: (parts) => progress.plan(projectId, parts),
        currentPlan: () => progress.get(projectId).plan,
        onTool: (name, args) => track(() => progress.stage(projectId, name, args)),
        // The pictures Panda checks its model with, not browser screenshots or downloads.
        onImage: (name, rel, caption) => (name === "render" || name === "compare") && track(() => progress.look(projectId, rel, caption)),
        onBuild: (intent) => track(() => progress.build(projectId, intentOf(intent))),
    };
    stopSweep(projectId);
    probes.get(projectId)?.abort();
    const context = [takeParamEdits(projectId), sweepContext(projectId), turnContext(projectId, selections)].filter(Boolean).join("\n");
    const attachments = (Array.isArray(files) ? files : [])
        .filter((f) => f && typeof f.name === "string" && /\.(step|stp|iges|igs|brep|brp|fcstd|stl|3mf|obj|ply|glb|gltf|off|dxf|svg|pdf)$/i.test(f.name) && f.bytes instanceof ArrayBuffer && f.bytes.byteLength <= 50 * 1024 * 1024)
        .slice(0, 6)
        .map((f) => ({ name: f.name, buffer: Buffer.from(f.bytes) }));
    runTurn({ store, projectId, threadId, text, images, files: attachments, context, picks: picksOf(selections), effort: settings.effort, model: settings.model, apiKey: key, ctx, emit, signal: controller.signal, budget: settings.budget, inbox: run.inbox })
        .catch((error) => emit({ kind: "item", item: { id: "err" + Date.now(), kind: "error", text: error.message } }))
        .finally(() => {
            try {
                store.snapshot(projectId, String(text || "").split("\n")[0].trim() || "Design updated", { kind: "turn", prompt: String(text || "").trim(), threadId, ...turnSummary(projectId, threadId) });
            } catch (error) {
                console.error("Snapshot failed:", error.message);
            }
            runs.delete(projectId);
            emit({ kind: "running", running: false });
            if (!controller.signal.aborted) runSweep(projectId);
            // A message sent in the moment the turn was ending starts the next one.
            if (run.next && !controller.signal.aborted && store.threads(projectId).some((t) => t.id === run.next.threadId)) startRun(run.next, key);
        });
}

// The chat message that started the turn that just ended, and the headline
// of Panda's reply, saved with the version the turn produced.
function turnSummary(projectId, threadId) {
    try {
        const turn = turnsOf(store.load(projectId, threadId).timeline).at(-1);
        return turn ? { turnId: turn.userId, summary: summarize(turn.reply) } : {};
    } catch {
        return {};
    }
}

// Extra context for the agent's next turn: the latest simulation and what the
// user pointed at. Steering messages leave out the simulation summary.
function turnContext(id, selections, simulation = true) {
    const lines = [];
    // Include small numerical summaries, never the mesh or the full field arrays.
    if (simulation) try {
        const file = resolveIn(store.dir(id), "simulation/summary.json");
        if (fs.existsSync(file) && fs.statSync(file).size < 32000) {
            lines.push("Latest simulation (check the STEP revision before reusing): " + fs.readFileSync(file, "utf8").slice(0, 3500));
        }
    } catch {}
    const picked = (selections || []).filter((s) => s?.description).slice(0, 12);
    if (picked.length) {
        lines.push("The user selected these on the model (\"this\", \"here\" and \"these\" in the message refer to them). Each starts with its part (parts/<part>.py); when it names a feature and its lines, that feature function is what to change. Coordinates are in mm in the assembled frame:");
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
    // Panda's own state and Python's caches are not the design's files.
    const skip = (rel) => /^\.(panda|cache)(\/|$)/.test(rel) || rel.split("/").includes("__pycache__");
    const w = watchTree(dir, (file) => {
        if (!file || /^simulation[\\/]\./.test(file)) return;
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
    }, skip);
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

// Parameter edits from the panel: rebuilt one at a time per design, told to Panda
// at its next turn, and saved to History once the user pauses.
const probes = new Map(); // Only explicit face searches may start a probe.
const rebuilds = new Map(); // projectId -> { running: Promise, pending: edits[] | null }
const paramEdits = new Map(); // projectId -> [{ name, label, unit, from, to }] since Panda's last turn
const paramVersionTimers = new Map();

async function rebuildModel(id) {
    const dir = store.dir(id);
    const started = Date.now();
    // The user's own edit: the change report compares with the build before it,
    // not with the start of Panda's last turn (src/main/agent.js saves that).
    fs.rmSync(path.join(dir, ".panda", "turn_base.json"), { force: true });
    const r = await sandbox.run(dir, "python -W ignore model.py", { timeoutMs: 600000 });
    return { ...parseBuild(r.output, r.code), seconds: (Date.now() - started) / 1000 };
}

function noteParamEdits(id, changes) {
    const list = paramEdits.get(id) || [];
    for (const c of changes) {
        const known = list.find((e) => e.name === c.name);
        if (known) known.to = c.to;
        else list.push({ ...c });
    }
    paramEdits.set(id, list.filter((e) => e.from !== e.to));
    clearTimeout(paramVersionTimers.get(id));
    paramVersionTimers.set(id, setTimeout(() => saveParamVersion(id), 20000));
}

function describeEdits(list) {
    const fmt = (v) => String(+Number(v).toFixed(3));
    return list.map((e) => `${e.label || e.name} ${fmt(e.from)} → ${fmt(e.to)}${e.unit ? " " + e.unit : ""}`).join(", ");
}

function saveParamVersion(id) {
    clearTimeout(paramVersionTimers.get(id));
    paramVersionTimers.delete(id);
    const list = (paramEdits.get(id) || []).filter((e) => !e.saved);
    if (!list.length) return;
    try {
        store.snapshot(id, "Changed " + describeEdits(list), { kind: "params" });
        for (const e of list) e.saved = true;
    } catch (error) {
        console.error("Parameter version failed:", error.message);
    }
}

/** Edits since Panda's last turn, for its next one, then forgotten. */
function takeParamEdits(id) {
    saveParamVersion(id);
    const list = paramEdits.get(id) || [];
    paramEdits.delete(id);
    return list.length ? `The user changed these parameters in the parameters panel since your last turn (already written to the source and rebuilt): ${describeEdits(list)}. Keep these values unless asked otherwise.` : "";
}

// Range checks: after a build, build the design at each parameter's claimed
// min and max in the background (runtime/lib/sweep.py) so the panel can say which
// ranges hold. One at a time per design; Panda starting a turn stops it.
const sweeps = new Map(); // projectId -> { controller, again, done, total }

function runSweep(id) {
    if (sweeps.has(id)) {
        sweeps.get(id).again = true;
        return;
    }
    if (runs.has(id)) return;
    const dir = store.dir(id);
    if (!fs.existsSync(path.join(dir, "out/manifest.json"))) return;
    if (!fs.existsSync(path.join(dir, "params.py")) && !fs.existsSync(path.join(dir, "model.py"))) return;
    const fresh = readSweep(dir);
    if (fresh?.complete) return;
    const entry = { controller: new AbortController(), again: false, done: 0, total: 0 };
    sweeps.set(id, entry);
    send("params:sweep", { projectId: id, running: true, done: 0, total: 0 });
    let pending = "";
    sandbox
        .run(dir, "python -W ignore -m sweep --budget 300 --progress", {
            timeoutMs: 330000,
            echo: false,
            signal: entry.controller.signal,
            onOutput: (text) => {
                pending += text;
                const lines = pending.split(/\r?\n/);
                pending = lines.pop();
                for (const l of lines) {
                    const m = l.match(/^\[sweep\] (\d+)\/(\d+)/);
                    if (m) {
                        entry.done = +m[1];
                        entry.total = +m[2];
                        send("params:sweep", { projectId: id, running: true, done: entry.done, total: entry.total });
                    }
                }
            },
        })
        .catch((error) => console.error("Range check failed:", error.message))
        .finally(() => {
            sweeps.delete(id);
            send("params:sweep", { projectId: id, running: false });
            if (entry.again && !entry.controller.signal.aborted) runSweep(id);
        });
}

function stopSweep(id) {
    sweeps.get(id)?.controller.abort();
}

/** Ranges that failed the last range check, for Panda's next turn. */
function sweepContext(id) {
    const report = readSweep(store.dir(id));
    const bad = Object.entries(report?.params || {}).filter(([, r]) => r.safe);
    if (!bad.length) return "";
    const end = (r) => [r.min, r.max].filter((e) => e.ok === false).map((e) => `at ${e.value}: ${e.reason}`).join("; ");
    return "Range check (the app built the design at each parameter's stated min and max): these ranges do not hold. " +
        bad.map(([name, r]) => `${name} works ${r.safe[0]} to ${r.safe[1]}, fails ${end(r)}`).join(". ") +
        ". If your change touches these parameters or the user asks, make the ranges hold or narrow them to what works; otherwise leave them.";
}

async function setParams(id, edits, dragBasis) {
    if (runs.has(id)) return { error: "Panda is working on this design. Parameters unlock when it finishes." };
    const dir = store.dir(id);
    const info = await readParams(sandbox, dir, !!dragBasis);
    if (info.error || !info.file) return { error: info.error || "This design has no parameters." };
    if (dragBasis && dragBasis !== sweepBasis(dir)) return { error: "Design changed. Select the face again." };
    const file = path.join(dir, info.file);
    let original, result;
    try {
        original = fs.readFileSync(file, "utf8");
        result = applyEdits(original, { ...info, params: info.params.map((p) => ({ ...p, file: info.file })) }, edits);
    } catch (error) {
        return { error: error.message };
    }
    if (!result.changes.length) return { ok: true, changes: [], skipped: true };
    probes.get(id)?.abort();
    if (dragBasis) stopSweep(id);
    fs.writeFileSync(file, result.text);
    const basis = dragBasis ? sweepBasis(dir) : undefined;
    const build = await rebuildModel(id);
    if (build.ok) {
        noteParamEdits(id, result.changes);
        // A drag pays for one real build. Recheck ranges on the next panel open.
        if (!dragBasis) runSweep(id);
    } else if (dragBasis && fs.readFileSync(file, "utf8") === result.text) {
        fs.writeFileSync(file, original);
    }
    return { ...build, changes: result.changes, basis };
}

function registerIpc() {
    ipcMain.handle("model:bom", (_e, id) => bomOf(store.dir(id)));
    ipcMain.handle("params:read", async (_e, id, mode) => {
        try {
            const dir = store.dir(id);
            if (mode === "drag") {
                const basis = sweepBasis(dir);
                const info = await readParams(sandbox, dir, true);
                return { ...info, basis, sweep: readSweep(dir) };
            }
            const info = await readParams(sandbox, dir);
            if (info.error || !info.params?.length) return info;
            const sweep = readSweep(dir);
            // Opening the panel on a design whose ranges were never checked starts a check.
            if (mode !== "refresh" && !sweep?.complete) runSweep(id);
            const live = sweeps.get(id);
            return { ...info, sweep, sweeping: live ? { done: live.done, total: live.total } : null };
        } catch (error) {
            return { error: error.message };
        }
    });
    // Which parameters move the face under a point, and how fast (runtime/lib/probe.py).
    ipcMain.on("params:cancel-probe", (_e, id) => probes.get(id)?.abort());
    ipcMain.handle("params:probe", async (_e, id, request) => {
        if (runs.has(id)) return { error: "Panda is working on this design." };
        const dir = store.dir(id);
        const spec = {
            part: String(request?.part || ""),
            source: request?.source ? String(request.source) : null,
            point: (request?.point || []).slice(0, 3).map(Number),
            normal: (request?.normal || []).slice(0, 3).map(Number),
        };
        if (!spec.part || spec.point.length !== 3 || spec.normal.length !== 3 || [...spec.point, ...spec.normal].some((v) => !Number.isFinite(v))) return { error: "Bad request" };
        if (rebuilds.has(id) || probes.has(id)) return { error: "Another operation is still running." };
        if (request.basis !== sweepBasis(dir)) return { error: "Design changed. Select the face again." };
        stopSweep(id);
        const controller = new AbortController();
        probes.set(id, controller);
        const r = await sandbox.run(dir, `python -W ignore -m probe ${shq(JSON.stringify(spec))}`, {
            signal: controller.signal, timeoutMs: 20000, echo: false, onOutput: () => {},
        }).finally(() => probes.delete(id));
        if (controller.signal.aborted) return { error: "Search cancelled." };
        if (r.timedOut) return { error: "Search timed out. Try Parameters instead." };
        const line = r.output.split("\n").reverse().find((l) => l.trim().startsWith("{"));
        try {
            return line ? JSON.parse(line) : { error: "No answer from the probe" };
        } catch {
            return { error: "No answer from the probe" };
        }
    });
    ipcMain.handle("params:narrow", async (_e, id) => {
        if (runs.has(id)) return { error: "Panda is working on this design." };
        const dir = store.dir(id);
        const info = await readParams(sandbox, dir);
        const sweep = readSweep(dir);
        if (info.error || !info.file || !sweep) return { error: info.error || "Check the ranges first." };
        const ranges = Object.entries(sweep.params).filter(([, r]) => r.safe).map(([name, r]) => ({ name, lo: r.safe[0], hi: r.safe[1] }));
        const file = path.join(dir, info.file);
        const result = narrowRanges(fs.readFileSync(file, "utf8"), info, ranges);
        if (!result.changed.length) return { ok: true, changed: [] };
        fs.writeFileSync(file, result.text);
        // Only comments changed: the old result still describes the geometry, so carry it over.
        try {
            const report = JSON.parse(fs.readFileSync(path.join(dir, ".cache", "sweep.json"), "utf8"));
            report.basis = sweepBasis(dir);
            for (const r of ranges) {
                const entry = report.params[r.name];
                if (!entry) continue;
                entry.min = { value: r.lo, ok: true, reason: null };
                entry.max = { value: r.hi, ok: true, reason: null };
                entry.safe = null;
                entry.narrowed = true;
            }
            fs.writeFileSync(path.join(dir, ".cache", "sweep.json"), JSON.stringify(report, null, 1));
        } catch {}
        return { ok: true, changed: result.changed };
    });
    // Edits arriving while a rebuild runs are merged and applied once it finishes.
    ipcMain.handle("params:set", async (_e, id, edits, dragBasis) => {
        const state = rebuilds.get(id);
        if (state) {
            if (dragBasis) return { error: "A rebuild is in progress. Try again when it finishes." };
            state.pending = [...(state.pending || []).filter((e) => !edits.some((x) => x.name === e.name)), ...edits];
            return state.running.then(() => ({ queued: true }));
        }
        const entry = { pending: null, running: null };
        rebuilds.set(id, entry);
        entry.running = (async () => {
            let result = await setParams(id, edits, dragBasis);
            while (entry.pending) {
                const next = entry.pending;
                entry.pending = null;
                result = await setParams(id, next);
            }
            return result;
        })().finally(() => rebuilds.delete(id));
        return entry.running;
    });
    ipcMain.handle("app:info", () => ({
        efforts: EFFORTS,
        effort: loadSettings().effort,
        sandbox: sandbox.available(),
        sandboxInfo: { ...sandbox.describe(), problem: sandbox.problem() },
        runtime: runtimeInfo(),
        platform: process.platform,
        hasKey: !!apiKey(),
        openRouter: usingOpenRouter(),
        models: MODELS.map((m) => ({ ...m, context: contextWindow(m.id) })),
        model: loadSettings().model,
        root: store.root,
    }));
    ipcMain.handle("runtime:install", () => startRuntimeInstall());
    ipcMain.handle("settings:get", () => {
        const s = loadSettings();
        return {
            ...s,
            apiKey: s.apiKey ? "•".repeat(8) + s.apiKey.slice(-4) : "",
            envKey: !!envKey(),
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
        if (patch.apiBase !== undefined && patch.apiBase !== s.apiBase) loadContextWindows();
        return true;
    });

    ipcMain.handle("projects:list", () =>
        store.list().map(({ dir, ...m }) => {
            const thumb = store.thumb(m.id);
            return { ...m, running: runs.has(m.id), runningThread: runs.get(m.id)?.threadId || null, thumb: thumb?.data || null, thumbAt: thumb?.at || 0, modelAt: modelInfo(dir).version };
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
        store.clearVersionThumbs(id);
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

    ipcMain.handle("versions:list", (_e, id) => store.versionDetails(id));
    ipcMain.handle("versions:thumb", (_e, id, vid, data) => store.saveVersionThumb(id, vid, data));
    ipcMain.handle("versions:restore", (_e, id, vid) => {
        if (runs.has(id)) return { error: "Stop the agent before restoring a version." };
        const version = store.versions(id).find((v) => v.id === vid);
        if (!version) return { error: "Version not found" };
        store.snapshot(id, "Before restoring an earlier version", { kind: "before-restore" });
        store.restore(id, vid);
        const when = new Date(version.createdAt).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
        // The note goes to the chat in view; other chats learn of the change
        // when they next run (their files no longer match).
        const { thread, history, timeline } = store.load(id);
        timeline.push({ id: "restore" + Date.now(), kind: "note", text: `Restored the version from ${when}` });
        history.push({ role: "user", content: `[Note: I restored an earlier version of the design (${when}: ${version.label}). The files in the project folder now match that version; read them again before changing anything.]` });
        store.save(id, { history, timeline }, thread.id);
        if (history.length > 1) store.updateThread(id, thread.id, { files: store.hashFiles(store.dir(id)) });
        store.snapshot(id, `Restored version from ${when}`, { kind: "restore", from: vid });
        store.update(id, {});
        send("model:changed", { projectId: id, ...modelInfo(store.dir(id)) });
        send("files:changed", { projectId: id });
        return { ok: true };
    });
    ipcMain.handle("projects:create", () => {
        const { dir, ...meta } = store.create();
        return meta;
    });
    // Import from the home page: a new design built straight from other tools' 3D files, with no agent turn.
    ipcMain.handle("projects:import", async (_e, files) => {
        const picked = (Array.isArray(files) ? files : [])
            .filter((f) => f && typeof f.name === "string" && IMPORT_3D.test(f.name) && f.bytes instanceof ArrayBuffer && f.bytes.byteLength <= 50 * 1024 * 1024)
            .slice(0, 6);
        if (!picked.length) return { error: "Pick a STEP, IGES, BREP, FreeCAD, STL, 3MF, OBJ, PLY, glTF or OFF file under 50 MB." };
        if (!sandbox.available()) return { error: sandbox.problem() || "The CAD runtime is missing." };
        const title = path.basename(picked[0].name, path.extname(picked[0].name)).replace(/[_-]+/g, " ").trim();
        const { dir, ...meta } = store.create(title || "Imported design");
        const refs = picked.map((f) => saveRef(dir, f.name, Buffer.from(f.bytes)));
        const r = await sandbox.run(dir, `python -W ignore -m convert design ${refs.map(shq).join(" ")} 2>&1`, { timeoutMs: 600000, onOutput: null });
        const line = r.output.trim().split("\n").reverse().find((l) => l.startsWith("{"));
        let result = null;
        try {
            result = line ? JSON.parse(line) : null;
        } catch {}
        const skipped = (result?.skipped || []).map((s) => `${s.file}: ${s.reason}`);
        if (!result?.ok) {
            await shell.trashItem(dir).catch(() => fs.rmSync(dir, { recursive: true, force: true }));
            return { error: "Import failed. " + (skipped.join("; ") || r.output.trim().split("\n").slice(-1)[0] || "Unknown error").slice(0, 300) };
        }
        store.snapshot(meta.id, `Imported ${(result.files || []).join(", ")}`.slice(0, 140), { kind: "import" });
        return { ...meta, parts: result.parts.length, skipped };
    });
    ipcMain.handle("projects:open", (_e, id) => {
        // Open on the chat Panda is working in, else the one used last.
        const { meta, thread, timeline } = store.load(id, runs.get(id)?.threadId);
        // Designs made before version history start with their current state.
        if (!store.versions(id).length && !runs.has(id)) store.snapshot(id, "Current design", { kind: "initial" });
        watchProject(id);
        return {
            meta: { ...meta, canvas: meta.canvas || { ...DEFAULT_CANVAS }, dir: undefined, path: meta.dir },
            threads: store.threads(id),
            threadId: thread.id,
            timeline,
            context: estimateContext(store, id, thread.id, loadSettings().model),
            running: runs.get(id)?.threadId || false,
            runStarted: runs.get(id)?.started || null,
            model: modelInfo(meta.dir),
            progress: progress.get(id),
        };
    });

    // ---- Chat threads
    ipcMain.handle("threads:list", (_e, id) => store.threads(id));
    ipcMain.handle("threads:open", (_e, id, tid) => {
        store.setActiveThread(id, tid);
        const { thread, timeline } = store.load(id, tid);
        return { thread, timeline, context: estimateContext(store, id, thread.id, loadSettings().model), threads: store.threads(id) };
    });
    ipcMain.handle("threads:create", (_e, id) => {
        const thread = store.createThread(id);
        store.setActiveThread(id, thread.id);
        return { thread, threads: store.threads(id), context: estimateContext(store, id, thread.id, loadSettings().model) };
    });
    ipcMain.handle("threads:delete", async (_e, id, tid) => {
        if (runs.get(id)?.threadId === tid) return { error: "Stop the agent before deleting this chat." };
        const thread = store.threads(id).find((t) => t.id === tid);
        if (!thread) return { error: "Chat not found" };
        if (thread.messages) {
            const { response } = await dialog.showMessageBox(win, {
                type: "warning",
                buttons: ["Delete chat", "Cancel"],
                defaultId: 1,
                cancelId: 1,
                message: `Delete the chat “${thread.title}”?`,
                detail: "Its messages are removed for good. The design's files and version history stay as they are.",
            });
            if (response !== 0) return { cancelled: true };
        }
        const next = store.deleteThread(id, tid);
        const active = store.activeThread(id);
        return { threads: store.threads(id), threadId: active?.id || next.id };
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
        const ext = path.extname(file).slice(1).toLowerCase();
        if (IMAGE_TYPES[ext])
            return st.size > 60_000_000 ? { kind: "binary", size: st.size, reason: "large" } : { kind: "image", size: st.size, data: `data:${IMAGE_TYPES[ext]};base64,` + fs.readFileSync(file).toString("base64") };
        if (ext === "pdf") return st.size > 100_000_000 ? { kind: "binary", size: st.size, reason: "large" } : { kind: "pdf", size: st.size };
        if (BINARY_TYPES.has(ext)) return { kind: "binary", size: st.size };
        if (st.size > (ext === "json" || ext === "geojson" ? 32_000_000 : 8_000_000)) return { kind: "binary", size: st.size, reason: "large" };
        const buf = fs.readFileSync(file);
        // Text files have no NUL bytes; anything else (a binary PLY, a zip) would show as garbage.
        if (buf.subarray(0, 8192).includes(0)) return { kind: "binary", size: st.size };
        return { kind: "text", size: st.size, text: buf.toString("utf8") };
    });
    ipcMain.handle("files:binary", (_e, id, rel) => {
        const file = resolveIn(store.dir(id), rel);
        const buf = fs.readFileSync(file);
        return buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.byteLength);
    });
    // Exports are written into top-level folders of the design (stl/, step/, drawings/…;
    // EXPORT_FOLDERS), so the design folder holds everything people make from it.
    // Only files written here can be opened or revealed afterwards.
    const CONVERT_FORMATS = new Set(["iges", "brep", "3mf", "obj", "ply", "glb"]);
    const exported = new Set();
    const fileBase = (title) => String(title || "").replace(/[^\w -]+/g, "").trim().replace(/\s+/g, "-").slice(0, 40) || "panda";
    ipcMain.handle("files:export", async (_e, id, kind) => {
        const dir = store.dir(id);
        const parts = modelInfo(dir).parts.filter((p) => !p.reference);
        if (!parts.length) return { error: "Build the model first: there are no parts to export." };
        if (!EXPORT_FOLDERS[kind] || kind === "report") return { error: "Unknown export format." };
        const meta = store.meta(id);
        const base = fileBase(meta.title);
        const folder = EXPORT_FOLDERS[kind];
        const target = path.join(dir, folder);
        const written = [];
        const copy = (src, name) => {
            if (!fs.existsSync(src)) return;
            const out = path.join(target, name);
            fs.copyFileSync(src, out);
            written.push(out);
        };
        try {
            fs.mkdirSync(target, { recursive: true });
            if (kind === "drawings") {
                const r = await makeDrawings(id);
                if (r.error) return { error: r.error };
                const from = path.join(dir, "out", "drawings");
                copy(path.join(from, "drawings.pdf"), `${base}-drawings.pdf`);
                for (const p of parts) copy(path.join(from, `${p.name}.dxf`), `${base}-${p.name}.dxf`);
            } else if (kind === "bom") {
                const out = path.join(target, `${base}-bom.csv`);
                fs.writeFileSync(out, bomCsv(bomOf(dir)));
                written.push(out);
            } else if (kind === "step" || kind === "stl") {
                for (const p of parts) copy(path.join(dir, kind === "step" ? `out/step/${p.name}.step` : `out/print/${p.name}.stl`), `${base}-${p.name}.${kind}`);
            } else if (CONVERT_FORMATS.has(kind)) {
                // Other neutral formats are converted from the STEP files in the runtime.
                const from = path.join(dir, "out", "export", kind);
                fs.rmSync(from, { recursive: true, force: true });
                const colors = shades(themeOf(meta), parts.length).join(",");
                const r = await sandbox.run(dir, `python -W ignore -m convert export --fmt ${kind} --parts ${shq(parts.map((p) => p.name).join(","))} --colors ${shq(colors)} --out ${shq("out/export/" + kind)} --base ${shq(base)}`, { timeoutMs: 180000 });
                const line = r.output.trim().split("\n").reverse().find((l) => l.startsWith("{"));
                const result = line ? JSON.parse(line) : null;
                if (!result?.ok) return { error: "Export failed: " + (result?.error || r.output.trim().split("\n").slice(-1)[0] || "unknown error").slice(0, 300) };
                for (const f of fs.readdirSync(from)) copy(path.join(from, f), f);
            }
        } catch (error) {
            return { error: "Export failed: " + error.message };
        }
        if (!written.length) return { error: "Nothing was exported. Rebuild the model and try again." };
        // An earlier export may hold parts that no longer exist: remove our own files
        // (this design's name, the same file types) that this export did not write.
        const kept = new Set(written.map((f) => path.basename(f)));
        const types = new Set(written.map((f) => path.extname(f).toLowerCase()));
        for (const name of fs.readdirSync(target)) {
            if (kept.has(name) || !types.has(path.extname(name).toLowerCase())) continue;
            if (name.startsWith(base + "-") || name.startsWith(base + ".")) fs.rmSync(path.join(target, name), { force: true });
        }
        for (const f of written) exported.add(f);
        // The drawings PDF is the file people want to look at; otherwise one file or the folder.
        const primary = kind === "drawings" ? written[0] : written.length === 1 ? written[0] : null;
        return { ok: true, folder, files: written, primary };
    });
    ipcMain.handle("files:openExported", (_e, target, mode) => {
        if (!exported.has(target)) return false;
        if (mode === "reveal") shell.showItemInFolder(target);
        else shell.openPath(target);
        return true;
    });

    // UI studies and scripts in the Simulation skill share the sandbox and file format.
    const simulations = new Map();
    ipcMain.handle("simulation:request", async (_e, id, request) => {
        if (request.action === "suggest") return simulationSuggestions(store.meta(id), request, apiKey());
        if (!["load", "report"].includes(request.action)) return { error: "Unknown viewer action." };
        if (simulations.has(id)) return { error: "A simulation is already running." };
        const dir = store.dir(id);
        const worker = sandbox.worker(dir, "simulation.py");
        simulations.set(id, worker);
        try {
            const reply = await worker.request(request, 180000);
            if (reply.error || request.action !== "report") return reply;
            // Saved in reports/, named for the design, the study and the run.
            const study = fileBase(request.name).toLowerCase();
            const run = /^[a-z0-9]{6,}$/i.test(request.key || "") ? "-" + request.key.slice(0, 6) : "";
            const folder = EXPORT_FOLDERS.report;
            fs.mkdirSync(path.join(dir, folder), { recursive: true });
            const filePath = path.join(dir, folder, `${fileBase(store.meta(id).title)}-${study}${run}.pdf`);
            fs.copyFileSync(resolveIn(dir, "simulation/report.pdf"), filePath);
            exported.add(filePath);
            return { path: filePath, folder };
        } catch (error) {
            return { error: error.message };
        } finally {
            simulations.delete(id);
            worker.close();
        }
    });

    // Point at the model: name the B-rep face or edge under a clicked point.
    // Each exported part's features (out/features/<name>.json, written by panda.chain
    // runs): name, doc, lines, parameters, and whether it rebuilt in the last run.
    ipcMain.handle("model:features", (_e, id) => {
        const dir = path.join(store.dir(id), "out", "features");
        const out = {};
        try {
            for (const file of fs.readdirSync(dir)) {
                if (!file.endsWith(".json")) continue;
                try {
                    const { part, file: source, features } = JSON.parse(fs.readFileSync(path.join(dir, file), "utf8"));
                    if (Array.isArray(features)) out[file.slice(0, -5)] = { part, file: source, features };
                } catch {}
            }
        } catch {}
        return out;
    });

    ipcMain.handle("pick:query", async (_e, id, request) => {
        let worker = pickers.get(id);
        if (!worker?.alive) {
            for (const [other, w] of pickers) if (other !== id) (w.close(), pickers.delete(other));
            worker = sandbox.worker(store.dir(id), "pick.py");
            pickers.set(id, worker);
        }
        return worker.request(request, 60000);
    });

    // One run per design at a time: every chat edits the same files and sandbox.
    // A message to the chat that is running steers it instead of starting a turn.
    ipcMain.handle("agent:send", async (_e, payload) => {
        const { projectId } = payload;
        const threadId = payload.threadId || store.activeThread(projectId).id;
        const run = runs.get(projectId);
        if (run) {
            if (run.threadId !== threadId) {
                const title = store.threads(projectId).find((t) => t.id === run.threadId)?.title || "another chat";
                return { error: `Panda is working in “${title}”. Wait for it to finish or stop it first.` };
            }
            const text = String(payload.text || "").trim();
            if (!text) return { error: "Type a message to steer Panda." };
            const msg = { text, context: turnContext(projectId, payload.selections, false), picks: picksOf(payload.selections) };
            // Just finishing: the message becomes the next turn instead.
            if (run.inbox.closed) run.next = { ...payload, threadId };
            else if (run.inbox.deliver) run.inbox.deliver(msg);
            else run.inbox.queue.push(msg);
            return { ok: true, steered: true };
        }
        const key = apiKey();
        if (!key) return { error: "Add an API key in Settings (an OpenRouter key, or the token for your class or club gateway)." };
        startRun({ ...payload, threadId }, key);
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

    ipcMain.handle("window:state", () => windowState());
    ipcMain.on("window:control", (e, action, arg) => {
        const w = BrowserWindow.fromWebContents(e.sender);
        if (!w) return;
        if (action === "close") w.close();
        else if (action === "minimize") w.minimize();
        else if (action === "maximize") w.isMaximized() ? w.unmaximize() : w.maximize();
        // Centre the macOS traffic lights on the header that is showing (headers differ in height).
        else if (action === "lights" && IS_MAC && Number.isFinite(arg)) w.setWindowButtonPosition({ x: 20, y: Math.round(arg) });
    });
    // Edit commands from the app's context menu act on the focused field, as the keyboard shortcuts do.
    const EDIT = new Set(["undo", "redo", "cut", "copy", "paste", "selectAll"]);
    ipcMain.on("edit:run", (e, action, word) => {
        if (EDIT.has(action)) e.sender[action]();
        else if (action === "replace" && typeof word === "string") e.sender.replaceMisspelling(word);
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
            adblock.start().then(() => wc.loadURL("https://search.brave.com/").catch(() => {}));
        }
        browserVisible = visible;
        layoutBrowser();
    });
    ipcMain.handle("browser:navigate", async (_e, url) => {
        const target = /^https?:\/\//.test(url) ? url : /\.\w{2,}(\/|$)/.test(url) && !/\s/.test(url) ? "https://" + url : "https://search.brave.com/search?q=" + encodeURIComponent(url);
        await adblock.start();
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
}

app.whenReady().then(() => {
    if (!isFirst) return;
    try {
        migrate();
    } catch (error) {
        console.error("Migration skipped:", error.message);
    }
    nativeTheme.themeSource = loadSettings().theme;
    store = new Store(process.env.PANDA_PROJECTS || path.join(app.getPath("documents"), "Panda Build"));
    progress = new Progress(store, send);
    sandbox = new Sandbox({
        runtimeDir: SHIPPED_RUNTIME,
        pyDir: pyDir(),
        pythonDirs: app.isPackaged ? [path.join(runtimeData(), "python")] : [],
        setupHint: app.isPackaged ? "Install it from the home screen." : "Run npm run setup:runtime.",
    });
    applyApiBase();
    loadContextWindows();
    registerIpc();
    createWindow();
    // Bytecode for runtimes installed before installRuntime compiled it (once, in the background).
    setTimeout(() => compileRuntime(pyDir(), path.join(SHIPPED_RUNTIME, "lib")), 8000);
    });
app.on("window-all-closed", () => {
    for (const c of runs.values()) c.abort();
    sandbox?.killAll();
    app.quit();
});
