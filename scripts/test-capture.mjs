// Checks the loopback capture endpoint: only extension origins may post, and a
// capture becomes a draft in the composer without starting the agent.
import { _electron as electron } from "playwright-core";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { appWindow } from "./app-window.mjs";
import sharp from "sharp";

const projects = path.resolve("test-output/capture-projects");
fs.rmSync(projects, { recursive: true, force: true });
const app = await electron.launch({ args: ["."], env: { ...process.env, PANDA_PROJECTS: projects, PANDA_USER_DATA: path.resolve("test-output/userdata-capture") } });
const win = await appWindow(app);
await win.waitForSelector(".drive, .editor", { timeout: 40000 });
const url = "http://localhost:7101/capture";
const ext = "chrome-extension://abcdefghijklmnopabcdefghijklmnop";
const image = "data:image/jpeg;base64," + (await sharp({ create: { width: 64, height: 48, channels: 3, background: "orange" } }).jpeg().toBuffer()).toString("base64");
const body = JSON.stringify({ ref: { url: "https://shop.example/p/latch", title: "Gate Latch 24416", specs: ["Length: 4.1 in"], dimLines: [], images: [] }, image, images: [image] });
const post = (headers) => fetch(url, { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body });

assert.equal((await post({ "X-Panda-Capture": "1" })).status, 403, "no origin is refused");
assert.equal((await post({ Origin: "https://evil.example", "X-Panda-Capture": "1" })).status, 403, "web origins are refused");
assert.equal((await post({ Origin: ext })).status, 400, "missing header is refused");
const ok = await post({ Origin: ext, "X-Panda-Capture": "1" });
assert.equal(ok.status, 200);
assert.equal(ok.headers.get("access-control-allow-origin"), ext);

await win.waitForSelector(".shared", { timeout: 8000 });
assert.match(await win.locator(".shared").innerText(), /Gate Latch 24416/);
await win.screenshot({ path: "test-output/capture-draft.png" });
assert.equal(await win.locator(".chat .composer .thumb").count(), 1, "duplicate image is merged");
assert.match(await win.locator(".chat .composer textarea").inputValue(), /printable/);
assert.equal(await win.locator(".tools, .group").count(), 0, "nothing ran");
await win.screenshot({ path: "test-output/capture-draft.png" });
console.log("Capture endpoint checks passed");
await app.close();
