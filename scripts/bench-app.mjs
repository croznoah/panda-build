// Opens saved designs in the built app and measures how long each takes to
// appear (ModelView's panda:model-shown measure) and what every process uses.
// Usage: npm run build && node scripts/bench-app.mjs [appDir] [rounds]
// Copies the six heaviest designs under ~/Documents/Panda Build (without their
// version history) into test-output, so the real folder is never touched.
import { _electron as electron } from "playwright-core";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { appWindow } from "./app-window.mjs";

const appDir = path.resolve(process.argv[2] || ".");
const rounds = Number(process.argv[3] || 4);
const source = path.join(os.homedir(), "Documents", "Panda Build");
const work = path.resolve("test-output", "bench-app");
const projects = path.join(work, "projects");
const profile = path.join(work, "profile-" + Date.now());

const weight = (d) => {
    const out = path.join(source, d, "out");
    return fs.existsSync(out) ? fs.readdirSync(out).filter((f) => f.endsWith(".stl")).reduce((n, f) => n + fs.statSync(path.join(out, f)).size, 0) : 0;
};
const chosen = fs.readdirSync(source).filter((d) => fs.existsSync(path.join(source, d, ".panda", "project.json")))
    .sort((a, b) => weight(b) - weight(a)).slice(0, 6);
fs.rmSync(projects, { recursive: true, force: true });
for (const d of chosen)
    fs.cpSync(path.join(source, d), path.join(projects, d), {
        recursive: true,
        filter: (src) => !/[\\/]\.panda[\\/](versions|builds)([\\/]|$)/.test(src),
    });
fs.mkdirSync(profile, { recursive: true });

const app = await electron.launch({ args: ["--js-flags=--expose-gc", "--enable-precise-memory-info", appDir], cwd: appDir, env: { ...process.env, PANDA_PROJECTS: projects, PANDA_USER_DATA: profile } });
const win = await appWindow(app);
win.on("console", (m) => process.env.STAGES && m.text().startsWith("STAGES") && console.log(m.text()));
await win.setViewportSize?.({ width: 1560, height: 980 }).catch(() => {});
await win.waitForSelector(".drive, .editor", { timeout: 40000 });
await win.evaluate(() => localStorage.setItem("tutorialSeen", "1"));
await win.reload();
await win.waitForSelector(".drive", { timeout: 40000 });
await win.waitForTimeout(1500);

const titles = await win.evaluate(async () => (await window.panda.projects.list()).map((p) => p.title));
const times = Object.fromEntries(titles.map((t) => [t, []]));
const mb = (kb) => Math.round(kb / 1024);
async function memory() {
    const metrics = await app.evaluate(({ app }) => app.getAppMetrics());
    const by = {};
    for (const m of metrics) by[m.type] = (by[m.type] || 0) + m.memory.workingSetSize;
    // Live heap after a full collection (main process and renderer), not garbage awaiting GC.
    const heap = await win.evaluate(async () => {
        window.gc?.();
        await new Promise((r) => setTimeout(r, 200));
        return performance.memory?.usedJSHeapSize || 0;
    });
    const mainHeap = await app.evaluate(() => (global.gc?.(), process.memoryUsage().heapUsed));
    return { total: mb(Object.values(by).reduce((a, b) => a + b, 0)), renderer: mb(by.Tab || 0), gpu: mb(by.GPU || 0), browser: mb(by.Browser || 0), heap: Math.round(heap / 1e6), mainHeap: Math.round(mainHeap / 1e6) };
}
const idle = await memory();
let peak = idle.total;
for (let r = 0; r < rounds; r++) {
    for (const title of titles) {
        await win.evaluate(() => performance.clearMeasures("panda:model-shown"));
        const all = win.getByRole("button", { name: "All designs" });
        if (await all.count()) await all.first().click();
        await win.locator(".drive .card", { hasText: title }).first().click();
        const ms = await win.waitForFunction(() => performance.getEntriesByName("panda:model-shown").at(-1)?.duration, null, { timeout: 60000, polling: 16 });
        times[title].push(await ms.jsonValue());
        peak = Math.max(peak, (await memory()).total);
    }
}
await win.waitForTimeout(1500);
const after = await memory();
await app.close();

const median = (a) => [...a].sort((x, y) => x - y)[a.length >> 1];
let sum = 0;
console.log(`app: ${appDir}`);
for (const t of titles) {
    // The first open includes compiling shaders and the worker; report it apart.
    const warm = median(times[t].slice(1));
    sum += warm;
    console.log(`${t.slice(0, 40).padEnd(42)} first ${times[t][0].toFixed(0).padStart(5)} ms   warm median ${warm.toFixed(0).padStart(5)} ms`);
}
console.log(`sum of warm medians: ${sum.toFixed(0)} ms`);
console.log(`memory idle  : total ${idle.total} MB (renderer ${idle.renderer}, gpu ${idle.gpu}, main ${idle.browser}), JS heap renderer ${idle.heap} / main ${idle.mainHeap} MB`);
console.log(`memory after : total ${after.total} MB (renderer ${after.renderer}, gpu ${after.gpu}, main ${after.browser}), JS heap renderer ${after.heap} / main ${after.mainHeap} MB`);
console.log(`memory peak  : total ${peak} MB`);
fs.rmSync(profile, { recursive: true, force: true });
