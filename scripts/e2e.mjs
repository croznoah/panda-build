// Drives the built app with Playwright. Usage:
//   node scripts/e2e.mjs smoke
//   node scripts/e2e.mjs tabs
//   node scripts/e2e.mjs hardware
//   node scripts/e2e.mjs run "<prompt>" [maxMinutes]
import { _electron as electron } from "playwright-core";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { appWindow } from "./app-window.mjs";

const [mode = "smoke", prompt = "", minutes = "25"] = process.argv.slice(2);
const out = path.resolve("test-output", new Date().toISOString().replace(/[:.]/g, "-"));
fs.mkdirSync(out, { recursive: true });
const bench = mode === "bench";
const isolated = bench || mode === "hardware" || mode === "tabs";
const profile = isolated ? path.join(out, "profile") : path.resolve("test-output/userdata");
const projects = isolated ? path.join(out, "projects") : process.env.PANDA_PROJECTS || path.resolve("test-output/projects");
if (bench) {
    if (!prompt || process.argv[5]) throw Error('Usage: node scripts/e2e.mjs bench "prompt" minutes');
    fs.mkdirSync(profile);
    fs.writeFileSync(path.join(profile, "settings.json"), JSON.stringify({ effort: "medium", budget: 1.5 }));
}
fs.mkdirSync(projects, { recursive: true });
const app = await electron.launch({
    args: ["."],
    env: { ...process.env, PANDA_PROJECTS: projects, PANDA_USER_DATA: profile },
});
app.process().stdout.on("data", (d) => process.env.DEBUG && process.stdout.write("[main] " + d));
app.process().stderr.on("data", (d) => /Error|error:/.test(String(d)) && !/ozone|portal|Vulkan|dbus/i.test(String(d)) && console.log("[main:err] " + String(d).trim().slice(0, 500)));
const win = await appWindow(app);
const errors = [];
win.on("console", (m) => m.type() === "error" && errors.push(m.text()));
win.on("pageerror", (e) => errors.push(String(e)));
await win.setViewportSize?.({ width: 1560, height: 980 }).catch(() => {});
try {
    await win.waitForSelector(".drive, .editor", { timeout: 40000 });
    // Fresh profiles start in the tour, covered separately by tutorial-e2e.mjs.
    await win.waitForFunction(() => localStorage.getItem("tutorialSeen") || document.querySelector("#tutorial-title"));
    if (await win.locator("#tutorial-title").count()) await win.keyboard.press("Escape");
} catch (error) {
    console.log("UI DID NOT LOAD. url:", win.url(), "\nerrors:", errors.join("\n"));
    console.log((await win.content().catch(() => "")).slice(0, 1500));
    await app.close();
    process.exit(1);
}
const setTheme = async (t) => {
    await win.evaluate((t) => localStorage.setItem("theme", t), t);
    await win.reload();
    await win.waitForSelector(".drive, .editor", { timeout: 20000 });
    await win.waitForTimeout(900);
};
if (process.env.THEME) await setTheme(process.env.THEME);
let n = 0;
const shot = async (name) => {
    const file = path.join(out, `${String(++n).padStart(2, "0")}-${name}.png`);
    await win.screenshot({ path: file });
    console.log("shot", file);
};
const tabBtn = (name) => win.locator(".panel .bar").getByRole("tab", { name, exact: true });
await win.waitForTimeout(800);
await shot("drive");

async function rename(name) {
    await win.getByRole("tab", { name: "Properties" }).click();
    const field = win.getByLabel("Design name", { exact: true });
    await field.fill(name);
    await field.press("Enter");
    await win.locator(".design-tab.active .select", { hasText: name }).waitFor();
}

if (mode === "hardware") {
    win.setDefaultTimeout(10000);
    await win.getByRole("button", { name: /^New design/ }).click();
    await rename("Hardware test");
    if (await tabBtn("Hardware").count()) throw Error("Unexpected hardware tab");
    const dir = path.join(projects, fs.readdirSync(projects).find(d => fs.existsSync(path.join(projects, d, ".panda"))));
    execFileSync(path.resolve("runtime/py/bin/python"), ["-B", "-c", `
from build123d import Box, Pos
import catalog, panda
points = [(x, y, 5) for x in (-15, 15) for y in (-10, 10)]
plate = Pos(0,0,2.5) * Box(40,30,5)
for x,y,z in points:
    plate -= Pos(x,y,z) * catalog.cutter("screw.socket_head.M3x12", 5, allowance=0.2)
panda.export(plate, "base_plate")
panda.hardware("screw.socket_head.M3x12", 4, parts=["base_plate"], points=points, fit=dict(depth=5, head=True, max_gap=0.15))
panda.hardware("insert.heat_set.M3x4.6x5.7x4", 4)
panda.hardware("Ball bearing", 2, "608-2RS")
panda.hardware("electric.stepper.SY42STH47-1206A", 1)
panda.hardware("frame.hinge.GN136-ST-40-40-B", 1)
panda.hardware("electric.servo.HD-1900A", 1)
`], { cwd: dir, env: { ...process.env, PYTHONPATH: path.resolve("runtime/lib") } });
    const measured = JSON.parse(fs.readFileSync(path.join(dir, "out/requirements.json")));
    if (!measured.some(r => r.name.includes("radial gap")) || measured.some(r => !r.passed)) throw Error("Hardware fit regression");
    const dot = tabBtn("Hardware").locator(".badge");
    await dot.waitFor();
    if ((await tabBtn("Hardware").innerText()).trim() !== "Hardware") throw Error("Unexpected tab count");
    // Reloading the design's details (a rename, the end of a turn) keeps the dot.
    await rename("Hardware test 2");
    await win.waitForTimeout(700);
    if (!(await dot.count())) throw Error("Reloading the design cleared the hardware dot");
    await tabBtn("Hardware").click();
    await dot.waitFor({ state: "detached" });
    const first = win.locator("article").filter({ hasText:"Socket head cap screw" }).first();
    await first.locator("canvas").press("ArrowRight");
    if (await win.locator("article :is(a,input,button:not(.locate))").count()) throw Error("Unexpected hardware action");
    await first.getByText("M3 × 12 mm · ISO 4762").waitFor();
    await win.waitForTimeout(500);
    await shot("hardware");
    if (!(await first.getByText("Used in base plate").count())) throw Error("Hardware card does not name its part");
    await first.getByRole("button", { name: "Show on model" }).click();
    await win.locator(".mount").nth(3).waitFor();
    await win.waitForTimeout(650);
    await shot("locations");
    const file = path.join(dir, "out/assembly.json");
    const data = JSON.parse(fs.readFileSync(file));
    data.hardware[0].qty = 8;
    fs.writeFileSync(file, JSON.stringify(data));
    await dot.waitFor();
    await tabBtn("Hardware").click();
    await dot.waitFor({ state: "detached" });
    await first.getByText("× 8").waitFor();
    await tabBtn("Model").click();
    fs.writeFileSync(file, JSON.stringify({ ...data, joints: [] }));
    await tabBtn("Model").locator(".badge").waitFor({ state: "detached" });
    await win.waitForTimeout(700);
    if (await dot.count()) throw Error("Unchanged hardware triggered a dot");
    await tabBtn("Hardware").click();
    fs.unlinkSync(file);
    await tabBtn("Hardware").waitFor({ state:"detached" });
    await win.locator('.panel [aria-label="Model"][aria-selected=true]').waitFor();
    if (errors.length) throw Error(errors.join("\n"));
} else if (mode === "tabs") {
    win.setDefaultTimeout(6000);
    const plus = win.getByRole("button", { name: "All designs" });
    const blank = win.getByRole("button", { name: /^New design/ });
    const tabs = win.locator(".design-tab");
    const draft = win.locator(".composer.floating textarea");
    await blank.click();
    await draft.fill("First draft");
    await rename("Base");
    await plus.click();
    await blank.click();
    await rename("Cover");
    await win.waitForTimeout(350);
    await shot("two-tabs");
    await win.getByRole("tab", { name: "Chat", exact: true }).click();
    // Exercise the real renderer event handlers without starting a paid run.
    const state = await win.evaluate(async () => {
        const project = (await window.panda.projects.list()).find(p => p.title === "Cover");
        return { projectId: project.id, threadId: (await window.panda.projects.open(project.id)).threadId };
    });
    const emit = event => app.evaluate(({ BrowserWindow }, payload) => {
        BrowserWindow.getAllWindows().find(w => w.isVisible()).webContents.send("agent:event", payload);
    }, { ...state, ...event });
    await emit({ kind: "thread", thread: { id: state.threadId, title: "What are the weak points on this design? Run a simulation." } });
    await emit({ kind: "running", running: true, started: Date.now() - 42000 });
    await emit({ kind: "usage", totals: { cost: 0.08 }, seconds: 42 });
    await emit({ kind: "item", item: { kind: "tool", name: "render", label: "Rendering model", status: "running", id: "test" } });
    const indicator = tabs.last().locator(".favicon .working-dots");
    await indicator.waitFor();
    await win.locator(".chat-col .live", { hasText: "Rendering model" }).waitFor();
    await win.waitForTimeout(400);
    await shot("working-thread");
    await tabs.first().locator(".select").click();
    await win.locator(".design-tab.active", { hasText: "Base" }).waitFor();
    await indicator.waitFor();
    await win.locator(".chat-col .live").waitFor({ state: "detached" });
    await emit({ kind: "running", running: false });
    await indicator.waitFor({ state: "detached" });
    await tabs.last().locator(".favicon svg").waitFor();
    await win.getByLabel("Design name", { exact: true }).waitFor({ state: "visible" });
    await win.getByRole("tab", { name: "Chat", exact: true }).click();
    if (await draft.inputValue() !== "First draft") throw Error("Lost draft");
    await plus.click();
    const coverCard = win.locator(".card", { hasText: "Cover" });
    await coverCard.getByText("Open", { exact: true }).waitFor();
    await win.waitForTimeout(600);
    await emit({ kind: "running", running: true });
    await coverCard.getByText("Working", { exact: true }).waitFor();
    await coverCard.screenshot({ path: path.join(out, "open-working-grid.png") });
    await win.locator('[title="List view"]').click();
    const coverRow = win.locator(".row", { hasText: "Cover" });
    await coverRow.getByText("Open", { exact: true }).waitFor();
    await coverRow.getByText("Working", { exact: true }).waitFor();
    await win.waitForTimeout(500);
    await coverRow.screenshot({ path: path.join(out, "open-working-list.png") });
    await emit({ kind: "running", running: false });
    await coverRow.getByText("Working", { exact: true }).waitFor({ state: "detached" });
    await win.locator('[title="Grid view"]').click();
    // A design has one tab: opening it again goes back to that tab and keeps its draft.
    await win.locator(".card", { hasText: "Base" }).first().click();
    await win.locator(".design-tab.active", { hasText: "Base" }).waitFor();
    await win.waitForTimeout(400);
    if (await tabs.count() !== 2) throw Error("Opening an open design added a tab");
    if (await draft.inputValue() !== "First draft") throw Error("Lost draft when reopening");
    await tabs.last().locator(".close").click();
    await tabs.nth(1).waitFor({ state: "detached" });
    // A double click opens one tab, not two.
    await plus.click();
    await win.locator(".card", { hasText: "Cover" }).dblclick();
    await win.locator(".design-tab.active", { hasText: "Cover" }).waitFor();
    await win.waitForTimeout(600);
    if (await tabs.count() !== 2) throw Error(`Expected two tabs after a double click, got ${await tabs.count()}`);
    await tabs.first().locator(".close").click();
    await win.locator(".design-tab.active", { hasText: "Cover" }).waitFor();
    await tabs.first().locator(".close").click();
    await win.locator(".drive").waitFor();
    if (await win.locator(".card .statuses").count()) throw Error("Closed designs still marked open");
    if (await win.locator(".card").count() !== 2) throw Error("Expected two saved designs");
} else if (mode === "smoke") {
    await setTheme(process.env.THEME === "dark" ? "light" : "dark");
    await shot("drive-other-theme");
    await setTheme(process.env.THEME || "light");
    await win.getByRole("button", { name: /^New design/ }).click();
    await win.waitForSelector(".editor", { timeout: 10000 });
    await win.waitForTimeout(700);
    await shot("editor-empty");
    await rename("Smoke test part");
    await win.getByRole("tab", { name: "Chat", exact: true }).click();
    const dir = path.join(projects, fs.readdirSync(projects).find(d => fs.existsSync(path.join(projects, d, ".panda"))));
    execFileSync(path.resolve("runtime/py/bin/python"), ["-B", "-c", "from build123d import *; import panda; panda.export(Box(80,50,6) - Pos(25,0,0)*Cylinder(5,10) - Pos(-25,0,0)*Cylinder(5,10), 'base'); panda.export(Pos(0,0,23)*Cylinder(10,40) - Pos(0,0,23)*Cylinder(5,42), 'post')"],
        { cwd: dir, env: { ...process.env, PYTHONPATH: path.resolve("runtime/lib") } });
    await tabBtn("Model").click();
    await win.waitForTimeout(1500);
    await shot("model");
    const box = await win.locator(".model .canvas canvas, .canvas canvas").first().boundingBox();
    const cx = box.x + box.width / 2, cy = box.y + box.height / 2;
    await win.mouse.move(cx, cy);
    await win.mouse.down();
    for (let i = 1; i <= 20; i++) await win.mouse.move(cx + i * 15, cy, { steps: 1 });
    await win.mouse.up();
    await win.waitForTimeout(900);
    await shot("orbit-drag");
    const iso = win.getByRole("button", { name: "Isometric view" });
    await iso.click();
    await win.waitForTimeout(800);
    await win.getByRole("button", { name: "Top view", exact: true }).click();
    await win.waitForTimeout(900);
    await shot("view-top");
    await win.getByRole("tab", { name: "Properties" }).click();
    await win.getByRole("switch", { name: "Show edges" }).click();
    await win.getByRole("tab", { name: "Chat" }).click();
    if (await win.getByRole("button", { name: "Fit to view" }).count()) throw Error("Unexpected fit button");
    await win.waitForTimeout(800);
    await iso.click();
    await win.waitForTimeout(900);
    await win.keyboard.press("Control+b");
    await win.waitForTimeout(700);
    await shot("chat-collapsed");
    await win.keyboard.press("Control+b");
    await win.waitForTimeout(700);
    await win.getByRole("button", { name: "All designs" }).click();
    await win.waitForSelector(".drive", { timeout: 10000 });
    await win.waitForTimeout(2500);
    await shot("drive-with-thumb");
    await win.locator(".card").first().click();
    await win.waitForSelector(".editor", { timeout: 10000 });
    await win.waitForTimeout(800);
    await win.locator(".side-head button", { hasText: "History" }).click();
    await win.waitForTimeout(800);
    await shot("history");
    await win.locator(".side-head button", { hasText: "Properties" }).click();
    await win.waitForTimeout(500);
    const preview = win.locator(".model .part img").first();
    const before = await preview.getAttribute("src");
    await win.locator('.props button.swatch[aria-checked="false"]').first().click();
    await win.waitForFunction(src => {
        const image = document.querySelector(".model .part img");
        return image?.naturalWidth > 0 && image.src !== src;
    }, before);
    await win.waitForTimeout(1500);
    await shot("properties");
    await win.locator(".side-head button", { hasText: "Chat" }).click();
    await win.waitForTimeout(400);
    await win.locator(".chat .composer .trigger").click();
    await win.waitForTimeout(400);
    await shot("model-menu");
    const picker = win.locator(".picker");
    const initial = await picker.boundingBox();
    await picker.getByRole("menuitem").click();
    await win.waitForTimeout(350);
    const expanded = await picker.boundingBox();
    if (expanded.height <= initial.height || Math.abs(expanded.y + expanded.height - initial.y - initial.height) > 1)
        throw Error("Effort menu should expand upwards");
    await shot("effort-menu");
    await win.keyboard.press("Escape");
    await win.waitForTimeout(300);
    await win.keyboard.press("Escape");
    await tabBtn("Files").click();
    await win.waitForTimeout(800);
    await shot("files");
    await tabBtn("Browser").click();
    await win.waitForTimeout(800);
    await win.waitForFunction(async () => (await window.panda.browser.state()).url.startsWith("https://duckduckgo.com/"));
    await shot("browser");
    await win.locator('button[title="Settings"], .actions button[title="More"]').first().click();
    await win.waitForTimeout(400);
    await shot("menu");
    await win.keyboard.press("Escape");
    await win.getByRole("button", { name: "All designs" }).click();
    await win.waitForSelector(".drive", { timeout: 10000 });
    await win.getByRole("button", { name: /^New design/ }).click();
    await win.waitForSelector(".editor", { timeout: 10000 });
    await win.waitForTimeout(800);
    await win.getByRole("button", { name: "All designs" }).click();
    await win.waitForSelector(".drive", { timeout: 10000 });
    await win.waitForTimeout(1200);
    await shot("drive-blank-card");
}

if (bench || mode === "run" || mode === "followup") {
    if (mode === "followup") {
        await win.locator(".card").first().click();
        await win.waitForSelector(".editor", { timeout: 20000 });
        await win.waitForTimeout(800);
        await win.locator(".composer.floating textarea").fill(prompt);
    } else {
        await win.getByRole("button", { name: /^New design/ }).click();
        await win.waitForSelector(".editor", { timeout: 20000 });
        await win.waitForTimeout(800);
        await win.locator(".composer.floating textarea").fill(prompt);
    }
    await win.keyboard.press("Enter");
    await win.waitForSelector(".editor", { timeout: 20000 });
    const started = Date.now();
    let last = 0;
    for (;;) {
        await win.waitForTimeout(5000);
        const live = await win.locator(".composer.floating button.send.stop").count();
        if (Date.now() - last > 60000) {
            last = Date.now();
            await shot("progress");
        }
        if (!live && Date.now() - started > 15000) break;
        if (Date.now() - started > Number(minutes) * 60000) {
            console.log("TIMEOUT: stopping");
            await win.locator("button.send.stop").click().catch(() => {});
            await win.waitForTimeout(3000);
            break;
        }
    }
    if (bench) {
        await shot("complete");
        const project = fs.readdirSync(projects).find(d => fs.existsSync(path.join(projects, d, ".panda/threads/index.json")));
        const threads = path.join(projects, project, ".panda/threads");
        const [thread] = JSON.parse(fs.readFileSync(path.join(threads, "index.json")));
        const timeline = JSON.parse(fs.readFileSync(path.join(threads, thread.id, "timeline.json")));
        const hardwareTab = await tabBtn("Hardware").count();
        if (hardwareTab) {
            await tabBtn("Hardware").click();
            await win.locator("article").first().waitFor();
            await win.waitForTimeout(700);
            await shot("hardware");
        }
        const turn = timeline.findLast(x => x.kind === "turn");
        const compares = timeline.filter(x => x.name === "compare").length;
        const skills = timeline.filter(x => x.name === "skill").map(x => x.detail);
        console.log(JSON.stringify({ turn, skills, compares, errors, hardwareTab }));
        if (!turn || errors.length || timeline.some(x => x.kind === "error")) process.exitCode = 1;
        await app.close();
        process.exit(process.exitCode || 0);
    }
    for (const tab of ["Model", "Browser", "Files"]) {
        await tabBtn(tab).click();
        await win.waitForTimeout(1200);
        await shot("final-" + tab.toLowerCase());
    }
    await tabBtn("Model").click();
    await win.locator(".side-head button", { hasText: "History" }).click();
    await win.waitForTimeout(900);
    await shot("final-history");
    if (mode === "followup" && (await win.locator(".history .version").count()) > 1) {
        await win.locator(".history .version").nth(1).locator(".entry").click();
        await win.waitForTimeout(1500);
        await shot("preview-old-version");
        await win.locator(".history .version").nth(1).locator("button", { hasText: "Restore" }).click();
        await win.waitForTimeout(2500);
        await shot("restored");
    }
    const text = await win.locator(".chat .scroll").innerText();
    fs.writeFileSync(path.join(out, "chat.txt"), text);
    console.log("CHAT TAIL:\n" + text.slice(-3000));
    await win.getByRole("button", { name: "All designs" }).click();
    await win.waitForTimeout(2500);
    await shot("final-drive");
}
if (errors.length) console.log("RENDERER ERRORS:\n" + errors.join("\n"));
fs.writeFileSync(path.join(out, "errors.txt"), errors.join("\n"));
await app.close();
console.log("OUTPUT", out);
