// Paid, opt-in: real agent turns that design something new from an empty project.
//   node scripts/bench-new.mjs [prompt-name ...] [--budget 2] [--model id] [--effort medium]
// Measures what the feature structure costs on a first build: whether it builds,
// its checks, cost, time and steps, how the parts are split into features, and
// what lint finds. Runs the same way against an older commit (copy this file and
// scripts/bench-render.py into a worktree of it) to compare before and after.
import { planParts } from "../src/main/progress.js";
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { runTurn } from "../src/main/agent.js";
import { Sandbox } from "../src/main/sandbox.js";

// Easy to complex.
const PROMPTS = {
    "headphone-hook":
        "Design a headphone hook that screws under a desk with two M4 wood screws. The headband is 40 mm wide. Print in PLA.",
    "broom-holder":
        "Design a wall-mounted holder for a 28 mm diameter broom handle: a back plate with two countersunk M4 screw holes and a C-shaped clip that grips the handle. Print in PETG.",
    "pcb-enclosure":
        "Design an enclosure for a 70 x 50 mm circuit board, 20 mm tall with components: a box with four M3 standoffs for the board, a USB-C cutout on one end, vent slots, and a lid held by four M3 screws. Print in PLA.",
    "bench-vise":
        "Design a small 3D-printed bench vise that clamps to a desk edge up to 40 mm thick. Jaws 60 mm wide that open from 0 to 50 mm, driven by an M8 threaded rod with a printed knob, the moving jaw guided so it cannot twist. It should hold a part with 100 N of clamping force. Print in PETG on a 220 x 220 x 250 mm printer.",
    "cable-clip":
        "Design a desk cable clip that holds three 6 mm cables side by side so each one snaps in and out, stuck down with a 30 x 15 mm adhesive pad. Print in PETG.",
    "shelf-bracket":
        "Design a wall shelf bracket for a 200 mm deep shelf that carries 5 kg at its front edge, fixed to the wall with two M5 screws and to the shelf with two M4 wood screws. Print in PETG.",
    "hinged-box":
        "Design a small parts box, 80 x 60 x 40 mm outside, with a print-in-place hinged lid that opens to 110 degrees and a snap latch on the front. Print in PLA.",
    "gearbox":
        "Design a 10:1 two-stage spur gear reducer for a NEMA 17 stepper: module 1 printed gears, 8 mm output shaft on two 608 bearings, and a printed housing that bolts to the motor face. Print in PETG.",
};

const args = process.argv.slice(2);
const flag = (name) => (args.indexOf(name) >= 0 ? args[args.indexOf(name) + 1] : undefined);
const budget = Number(flag("--budget") || 2);
const only = args.filter((a, i) => !a.startsWith("--") && !(i > 0 && ["--budget", "--model", "--effort"].includes(args[i - 1])));
const names = only.length ? only : Object.keys(PROMPTS);
for (const n of names) if (!PROMPTS[n]) throw Error(`No prompt ${n}. Prompts: ${Object.keys(PROMPTS).join(", ")}`);

const ROOT = path.resolve(".");
const PY = path.join(ROOT, "runtime/py/bin/python");
const apiKey = process.env.OPENROUTER_API_KEY || readEnvKey();
if (!apiKey) throw Error("Set OPENROUTER_API_KEY (or put it in .env)");
const settings = (() => {
    try {
        const file = path.join(process.env.PANDA_USER_DATA || path.join(process.env.HOME || "", ".config", "Panda Build"), "settings.json");
        return JSON.parse(fs.readFileSync(file, "utf8"));
    } catch {
        return {};
    }
})();
const model = flag("--model") || settings.model;
const effort = flag("--effort") || settings.effort || "medium";
const sandbox = new Sandbox({ runtimeDir: path.join(ROOT, "runtime") });
if (!sandbox.available()) throw Error("Missing CAD sandbox");
const runDir = path.resolve(process.env.BENCH_OUT || "test-output", "new-" + new Date().toISOString().replace(/[:.]/g, "-"));
fs.mkdirSync(runDir, { recursive: true });

function readEnvKey() {
    for (const file of [".env", path.join(ROOT, "..", ".env")]) {
        try {
            const v = fs.readFileSync(file, "utf8").match(/^\s*OPENROUTER_API_KEY\s*=\s*(.*)\s*$/m)?.[1].trim().replace(/^["']|["']$/g, "");
            if (v) return v;
        } catch {}
    }
    return null;
}

function fakeStore(dir) {
    const state = { meta: { dir, title: "bench", cost: 0 }, timeline: [], history: [] };
    let images = 0;
    return {
        state,
        load: () => ({ meta: state.meta, thread: null, history: state.history, timeline: state.timeline }),
        meta: () => state.meta,
        save() {},
        update(_id, patch) {
            Object.assign(state.meta, patch);
        },
        updateThread() {},
        hashFiles: () => null,
        saveImage(_id, buffer, ext = "jpg") {
            const rel = path.join(".panda", "images", `${++images}.${ext}`);
            fs.mkdirSync(path.join(dir, ".panda", "images"), { recursive: true });
            fs.writeFileSync(path.join(dir, rel), buffer);
            return rel;
        },
    };
}

function render(dir) {
    let n = 0;
    return async (options) => {
        const file = path.join(dir, ".panda", `render-${++n}.jpg`);
        fs.mkdirSync(path.dirname(file), { recursive: true });
        const r = spawnSync(PY, ["-W", "ignore", path.join(ROOT, "scripts/bench-render.py"), dir, file, JSON.stringify(options)], { encoding: "utf8" });
        try {
            const out = JSON.parse(r.stdout.trim().split("\n").at(-1));
            return out.error ? out : { text: out.text, caption: out.caption, buffer: fs.readFileSync(file) };
        } catch {
            return { error: (r.stderr || r.stdout).slice(-400) };
        }
    };
}

// How the agent laid the design out: part files, features per file, lines.
function structure(dir) {
    const files = ["model.py", ...(fs.existsSync(path.join(dir, "parts")) ? fs.readdirSync(path.join(dir, "parts")).filter((f) => f.endsWith(".py")).map((f) => "parts/" + f) : [])];
    const out = {};
    for (const f of files) {
        try {
            const text = fs.readFileSync(path.join(dir, f), "utf8");
            out[f] = { lines: text.split("\n").length, features: (text.match(/@panda\.feature/g) || []).length };
        } catch {}
    }
    return out;
}

// Lint with this checkout's rules, so old and new designs are judged alike.
function lintCount(dir) {
    const files = Object.keys(structure(dir)).filter((f) => f.startsWith("parts/"));
    if (!files.length) return null;
    const lint = process.env.BENCH_LINT || path.join(ROOT, "runtime/lib/lint.py");
    if (!fs.existsSync(lint)) return null;
    const code = "import json, sys, lint; print(len(lint.lint_files(sys.argv[1:], sys.argv[1:])))";
    const r = spawnSync(PY, ["-W", "ignore", "-c", code, ...files], { cwd: dir, encoding: "utf8", env: { ...process.env, PYTHONPATH: path.dirname(lint) } });
    try {
        return Number(r.stdout.trim().split("\n").at(-1));
    } catch {
        return null;
    }
}

const results = [];
for (const name of names) {
    const dir = path.join(runDir, name);
    fs.mkdirSync(path.join(dir, ".panda"), { recursive: true });
    const store = fakeStore(dir);
    const ctx = { dir, sandbox, render: render(dir), onOutput() {}, plan: planParts, currentPlan: () => null, onImage() {}, onBuild() {}, onTool() {} };
    const started = Date.now();
    let totals, error = null;
    // Per request: cost, tokens and seconds; and the seconds each tool took.
    const steps = [], tools = {}, running = new Map();
    let last = { cost: 0, prompt: 0, cached: 0, completion: 0 }, toolSeconds = 0, stepStart = Date.now(), toolsAtStep = 0;
    const emit = (e) => {
        if (e.kind === "item" && e.item.kind === "tool") running.set(e.item.id, [e.item.name, Date.now()]);
        if (e.kind === "update" && running.has(e.id) && e.patch.status) {
            const [tool, t] = running.get(e.id);
            running.delete(e.id);
            toolSeconds += (Date.now() - t) / 1000;
            tools[tool] = (tools[tool] || 0) + (Date.now() - t) / 1000;
        }
        if (e.kind === "usage") {
            const d = Object.fromEntries(Object.keys(last).map((k) => [k, e.totals[k] - last[k]]));
            steps.push({ ...d, model: +((Date.now() - stepStart) / 1000 - (toolSeconds - toolsAtStep)).toFixed(1) });
            last = { ...e.totals };
            stepStart = Date.now();
            toolsAtStep = toolSeconds;
        }
    };
    try {
        totals = await runTurn({ store, projectId: "bench", text: PROMPTS[name], context: "", ctx, apiKey, emit, signal: AbortSignal.timeout(30 * 60000), budget, effort, ...(model ? { model } : {}) });
    } catch (e) {
        error = e.message;
    }
    const final = await sandbox.run(dir, "python -W ignore model.py", { timeoutMs: 600000 });
    let reqs = [];
    try {
        reqs = JSON.parse(fs.readFileSync(path.join(dir, "out/requirements.json"), "utf8"));
    } catch {}
    let parts = [];
    try {
        parts = JSON.parse(fs.readFileSync(path.join(dir, "out/manifest.json"), "utf8"));
    } catch {}
    const warnings = (final.output.match(/^\[warning\]/gm) || []).length;
    error ||= store.state.timeline.filter((i) => i.kind === "error").map((i) => i.text).join("; ") || null;
    const result = {
        route: (({ model: m, auto } = store.state.timeline.findLast((i) => i.kind === "turn") || {}) => (auto ? `${m.split("/")[1]} (${auto.reason}${auto.handedOver ? `; from ${auto.first.split("/")[1]}: ${auto.handedOver}` : ""})` : null))(),
        prompt: name, builds: final.code === 0, parts: parts.length, checks: `${reqs.filter((r) => r.passed).length}/${reqs.length}`,
        warnings, lint: lintCount(dir), structure: structure(dir), cost: totals?.cost ?? null,
        seconds: Math.round((Date.now() - started) / 1000), steps: totals?.steps ?? null, toolSeconds: Math.round(toolSeconds),
        cached: totals?.prompt ? +(totals.cached / totals.prompt).toFixed(2) : null, completion: totals?.completion ?? null, error,
    };
    results.push(result);
    const reply = store.state.timeline.filter((i) => i.kind === "assistant").at(-1)?.text || "";
    fs.writeFileSync(path.join(dir, "bench-result.json"), JSON.stringify({ ...result, reply, toolSeconds: tools, requests: steps, history: store.state.history }, null, 1));
    console.log(JSON.stringify(result));
}
console.log("\n| Prompt | Builds | Parts | Checks | Warnings | Lint | Features | Cost | Time | Steps |\n| --- | --- | ---: | --- | ---: | ---: | --- | ---: | ---: | ---: |");
for (const r of results) {
    const feats = Object.entries(r.structure).filter(([f]) => f.startsWith("parts/")).map(([f, s]) => `${f.slice(6, -3)} ${s.features}`).join(", ") || `model.py ${r.structure["model.py"]?.lines ?? 0} lines`;
    console.log(`| ${r.prompt}${r.route ? ` [${r.route}]` : ""} | ${r.builds ? "yes" : "no"} | ${r.parts} | ${r.checks} | ${r.warnings} | ${r.lint ?? "-"} | ${feats} | $${(r.cost ?? 0).toFixed(3)} | ${r.seconds} s | ${r.steps} |`);
}
console.log("\nRun folder:", runDir);
