import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { watchTree } from "../src/main/watch-tree.js";

const wait = (ms) => new Promise((r) => setTimeout(r, ms));

test("watchTree keeps seeing a folder that is deleted and made again", async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-watch-"));
    const seen = [];
    const w = watchTree(dir, (file) => seen.push(file), (rel) => rel.startsWith(".panda"));
    try {
        for (let run = 1; run <= 5; run++) {
            fs.rmSync(path.join(dir, "out"), { recursive: true, force: true });
            fs.mkdirSync(path.join(dir, "out", "print"), { recursive: true });
            await wait(30);
            fs.writeFileSync(path.join(dir, "out", "arm.stl"), "run " + run);
            fs.writeFileSync(path.join(dir, "out", "print", "arm.stl"), "run " + run);
            fs.mkdirSync(path.join(dir, ".panda"), { recursive: true });
            fs.writeFileSync(path.join(dir, ".panda", "x.json"), "{}");
            await wait(120);
            const got = seen.splice(0);
            assert.ok(got.includes("out/arm.stl"), `run ${run}: ${got.join(" ")}`);
            assert.ok(got.includes("out/print/arm.stl"), `run ${run}: ${got.join(" ")}`);
            assert.ok(!got.some((f) => f.startsWith(".panda/")), `run ${run}: ${got.join(" ")}`);
        }
    } finally {
        w.close();
        fs.rmSync(dir, { recursive: true, force: true });
    }
});
