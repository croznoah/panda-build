import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { Sandbox } from "../src/main/sandbox.js";

// The unsandboxed ("direct") mode is what Windows uses. It runs here on the
// host Python so its environment and network block are tested on Linux too.
const direct = new Sandbox({ runtimeDir: path.resolve("runtime") });
direct.mode = "direct";

test("direct mode runs in the project folder with the CAD runtime", { skip: !fs.existsSync(direct.hostPython) }, async (t) => {
    const work = fs.mkdtempSync(path.join(os.tmpdir(), "panda-direct-"));
    t.after(() => fs.rmSync(work, { force: true, recursive: true }));
    const r = await direct.run(work, "pwd; python -c 'import panda, standards; print(\"ok\", standards.metric(\"M6\").pitch)' && echo hi > made.txt", { onOutput: null });
    assert.equal(r.code, 0, r.output);
    assert.match(r.output, new RegExp(work.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")));
    assert.match(r.output, /ok 1\.0/);
    assert.ok(fs.existsSync(path.join(work, "made.txt")));
});

test("direct mode blocks Python networking", { skip: !fs.existsSync(direct.hostPython) }, async (t) => {
    const work = fs.mkdtempSync(path.join(os.tmpdir(), "panda-direct-"));
    t.after(() => fs.rmSync(work, { force: true, recursive: true }));
    const r = await direct.run(work, `python -c "import urllib.request; urllib.request.urlopen('https://example.com', timeout=3)"`, { onOutput: null });
    assert.notEqual(r.code, 0);
    assert.match(r.output, /Network access is disabled|gaierror|URLError/);
});

test("macOS profile keeps the home folder private and allows the project", () => {
    const mac = new Sandbox({ runtimeDir: path.resolve("runtime"), platform: "darwin" });
    const profile = mac.seatbeltProfile("/Users/x/Documents/Panda Build/p1", "/tmp/p1", false);
    assert.match(profile, /\(deny file-read\* \(subpath ".*"\)\)/);
    assert.match(profile, /allow file-write\* \(subpath "\/Users\/x\/Documents\/Panda Build\/p1"\)/);
    assert.match(profile, /\(deny network\*\)/);
    assert.doesNotMatch(mac.seatbeltProfile("/w", "/t", true), /deny network/);
});
