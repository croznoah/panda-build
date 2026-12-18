// Paid, opt-in: real agent turns that make small edits to saved designs.
//   OPENROUTER_API_KEY=... node scripts/bench-edits.mjs [case ...] [--dry] [--budget 1]
// Each case copies a fixture from scripts/bench-edits/<fixture>/ into test-output/,
// builds it once (the baseline), then runs one agent turn with the real prompt,
// tools, sandbox and model. Selections are made with runtime/lib/pick.py, as a
// click in the viewer would. Renders come from scripts/bench-render.py (the app
// draws with three.js; there is no window here). Scores: the case's own check,
// which files changed, which parts' geometry changed, cost and time.
// --dry builds the baselines and prints each case's message and selection only.
import { planParts } from "../src/main/progress.js";
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { runTurn } from "../src/main/agent.js";
import { Sandbox } from "../src/main/sandbox.js";
import { CASES } from "./bench-edits/cases.mjs";

const args = process.argv.slice(2);
const dry = args.includes("--dry");
const budgetAt = args.indexOf("--budget");
const budget = budgetAt >= 0 ? Number(args[budgetAt + 1]) : 1;
const only = args.filter((a, i) => !a.startsWith("--") && !(i > 0 && ["--budget", "--model", "--effort"].includes(args[i - 1])));
const cases = CASES.filter((c) => !only.length || only.includes(c.name));
if (!cases.length) throw Error(`No such case. Cases: ${CASES.map((c) => c.name).join(", ")}`);
const apiKey = process.env.OPENROUTER_API_KEY || readEnvKey();
if (!dry && !apiKey) throw Error("Set OPENROUTER_API_KEY (or put it in .env)");

// The model and effort from the app's settings, unless --model / --effort say otherwise.
const settings = (() => {
    try {
        const file = path.join(process.env.PANDA_USER_DATA || path.join(process.env.HOME || "", ".config", "Panda Build"), "settings.json");
        const s = JSON.parse(fs.readFileSync(file, "utf8"));
        return { model: s.model, effort: s.effort };
    } catch {
        return {};
    }
})();
const flag = (name) => (args.indexOf(name) >= 0 ? args[args.indexOf(name) + 1] : undefined);
const model = flag("--model") || settings.model;
const effort = flag("--effort") || settings.effort || "medium";
const ROOT = path.resolve(".");
const PY = path.join(ROOT, "runtime/py/bin/python");
const sandbox = new Sandbox({ runtimeDir: path.join(ROOT, "runtime") });
if (!sandbox.available()) throw Error("Missing CAD sandbox");
const runDir = path.resolve("test-output", "edits-" + new Date().toISOString().replace(/[:.]/g, "-"));
fs.mkdirSync(runDir, { recursive: true });

function readEnvKey() {
    try {
        // Same rule as the app (src/main/main.js): quotes around the value are not part of it.
        return fs.readFileSync(".env", "utf8").match(/^\s*OPENROUTER_API_KEY\s*=\s*(.*)\s*$/m)?.[1].trim().replace(/^["']|["']$/g, "");
    } catch {
        return null;
    }
}

function copyFixture(name, dest) {
    fs.cpSync(path.join(ROOT, "scripts/bench-edits", name), dest, { recursive: true });
}

function snapshotFiles(dir) {
    const out = {};
    const walk = (rel) => {
        for (const e of fs.readdirSync(path.join(dir, rel), { withFileTypes: true })) {
            const r = path.join(rel, e.name);
            if (/^(out|\.cache|\.panda|refs)(\/|$)|__pycache__/.test(r)) continue;
            if (e.isDirectory()) walk(r);
            else out[r] = fs.readFileSync(path.join(dir, r), "utf8");
        }
    };
    walk("");
    return out;
}

function manifest(dir) {
    try {
        return Object.fromEntries(JSON.parse(fs.readFileSync(path.join(dir, "out/manifest.json"), "utf8")).map((p) => [p.name, p]));
    } catch {
        return {};
    }
}

function geometryChanged(before, after) {
    const names = new Set([...Object.keys(before), ...Object.keys(after)]);
    return [...names].filter((n) => {
        const a = before[n], b = after[n];
        if (!a || !b) return true;
        return Math.abs(a.volume_cm3 - b.volume_cm3) > 1e-3 || a.size.some((v, i) => Math.abs(v - b.size[i]) > 1e-3);
    });
}

// The selection text the app adds (src/main/main.js turnContext), made with pick.py.
function selectionContext(dir, picks) {
    if (!picks?.length) return "";
    const input = picks.map((p, i) => JSON.stringify({ id: i, part: p.part, point: p.point, tol: p.tol ?? 0.5 })).join("\n") + "\n";
    const r = spawnSync(PY, ["-W", "ignore", path.join(ROOT, "runtime/lib/pick.py")], { cwd: dir, input, encoding: "utf8", env: { ...process.env, PYTHONPATH: path.join(ROOT, "runtime/lib") } });
    const replies = r.stdout.trim().split("\n").filter(Boolean).map((l) => JSON.parse(l));
    const lines = ["The user selected these on the model (\"this\", \"here\" and \"these\" in the message refer to them). Each starts with its part (parts/<part>.py); when it names a feature and its lines, that feature function is what to change. Coordinates are in mm in the assembled frame:"];
    replies.forEach((rep, i) => {
        if (rep.error) throw Error(`pick ${JSON.stringify(picks[i])}: ${rep.error}`);
        lines.push(`- ${rep.description} (clicked at ${picks[i].point.map((v) => Number(v).toFixed(1)).join(", ")})`);
    });
    return lines.join("\n");
}

function fakeStore(dir) {
    const state = { meta: { dir, title: "bench", cost: 0 }, timeline: [], history: [] };
    let images = 0;
    return {
        state,
        load: () => ({ meta: state.meta, thread: null, history: state.history, timeline: state.timeline }),
        meta: () => state.meta,
        save() {},
        update(_id, patch) { Object.assign(state.meta, patch); },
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
        let out;
        try {
            out = JSON.parse(r.stdout.trim().split("\n").at(-1));
        } catch {
            return { error: (r.stderr || r.stdout).slice(-400) };
        }
        if (out.error) return out;
        return { text: out.text, caption: out.caption, buffer: fs.readFileSync(file) };
    };
}

const results = [];
for (const c of cases) {
    const dir = path.join(runDir, c.name);
    copyFixture(c.fixture, dir);
    const base = await sandbox.run(dir, "python -W ignore model.py", { timeoutMs: 600000 });
    if (base.code !== 0) throw Error(`${c.name}: baseline build failed\n${base.output.slice(-1500)}`);
    const files0 = snapshotFiles(dir);
    const parts0 = manifest(dir);
    const context = selectionContext(dir, c.picks);
    console.log(`\n=== ${c.name}: ${c.prompt}${context ? "\n" + context : ""}`);
    if (dry) continue;
    const store = fakeStore(dir);
    const tools = [];
    const ctx = {
        dir, sandbox, render: render(dir),
        onOutput() {}, plan: planParts, currentPlan: () => null, onImage() {}, onBuild() {},
        onTool: (name, a) => tools.push(name === "bash" ? `bash(${String(a.command).slice(0, 60)})` : name === "read_file" || name === "edit_file" || name === "write_file" ? `${name}(${a.path}${a.offset ? `:${a.offset}+${a.limit ?? ""}` : ""})` : name),
    };
    const started = Date.now();
    let totals, error = null;
    try {
        totals = await runTurn({ store, projectId: "bench", text: c.prompt, context, picks: (c.picks || []).map((p) => ({ label: p.part })), ctx, apiKey, emit() {}, signal: AbortSignal.timeout(20 * 60000), budget, effort: c.effort || effort, ...(model ? { model } : {}) });
    } catch (e) {
        error = e.message;
    }
    // Score against a fresh build of what the agent left.
    const final = await sandbox.run(dir, "python -W ignore model.py", { timeoutMs: 600000 });
    const files1 = snapshotFiles(dir);
    const changedFiles = Object.keys({ ...files0, ...files1 }).filter((f) => files0[f] !== files1[f]).sort();
    // The runtime's face-level report sees moves that keep volume and size (a slot
    // shifted along the plate); volume and size catch the rest.
    let report = {};
    try {
        const c = JSON.parse(fs.readFileSync(path.join(dir, "out/changes.json"), "utf8"));
        report = c.since_request || c.since_last_run || {};
    } catch {}
    const changedParts = [...new Set([...geometryChanged(parts0, manifest(dir)), ...Object.keys(report).filter((n) => ["changed", "added", "removed"].includes(report[n].status))])];
    let check;
    try {
        check = final.code === 0 ? c.check({ dir, files0, files1, parts0, parts1: manifest(dir), changedParts, changedFiles }) : "final build failed";
    } catch (e) {
        check = "check threw: " + e.message;
    }
    const reply = store.state.timeline.filter((i) => i.kind === "assistant").at(-1)?.text || "";
    error ||= store.state.timeline.filter((i) => i.kind === "error").map((i) => i.text).join("; ") || null;
    const result = {
        route: (({ model: m, auto } = store.state.timeline.findLast((i) => i.kind === "turn") || {}) => (auto ? `${m.split("/")[1]} (${auto.reason}${auto.handedOver ? `; from ${auto.first.split("/")[1]}: ${auto.handedOver}` : ""})` : null))(),
        model: model || "default", case: c.name, ok: check === true, check: check === true ? "pass" : check, error,
        cost: totals?.cost ?? null, seconds: Math.round((Date.now() - started) / 1000), steps: totals?.steps ?? null,
        model_s: totals?.model_ms != null ? Math.round(totals.model_ms / 1000) : null, tool_s: totals?.tool_ms != null ? Math.round(totals.tool_ms / 1000) : null,
        prompt: totals?.prompt ?? null, cached: totals?.prompt ? +(totals.cached / totals.prompt).toFixed(2) : null, completion: totals?.completion ?? null,
        changedFiles, changedParts, tools,
        // The slowest tool calls, for finding where a turn's time went.
        slowest: store.state.timeline.filter((i) => i.kind === "tool" && i.ms >= 3000).sort((x, y) => y.ms - x.ms).slice(0, 12).map((i) => `${Math.round(i.ms / 100) / 10}s ${i.name} ${String(i.args?.command || i.detail || "").split("\n").slice(0, 3).join(" / ").slice(0, 90)}`),
    };
    results.push(result);
    fs.writeFileSync(path.join(dir, "bench-result.json"), JSON.stringify({ ...result, reply, history: store.state.history }, null, 1));
    console.log(JSON.stringify(result, null, 1));
    console.log("Reply:", reply.slice(0, 1200));
}
if (!dry) {
    console.log("\n| Case | Result | Cost | Time | Model | Tools | Steps | Files changed | Parts changed |\n| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |");
    for (const r of results) console.log(`| ${r.case}${r.route ? ` [${r.route}]` : ""} | ${r.ok ? "pass" : r.check} | $${(r.cost ?? 0).toFixed(3)} | ${r.seconds} s | ${r.model_s ?? "?"} s | ${r.tool_s ?? "?"} s | ${r.steps} | ${r.changedFiles.join(", ")} | ${r.changedParts.join(", ") || "none"} |`);
    console.log("\nRun folder:", runDir);
}
