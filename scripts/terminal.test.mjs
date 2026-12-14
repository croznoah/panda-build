import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { stripVTControlCharacters } from "node:util";
import { Sandbox } from "../src/main/sandbox.js";

const sandbox = new Sandbox({ runtimeDir: path.resolve("runtime") });

test("interactive Bash keeps state, resizes its PTY and handles Ctrl+C", {
    skip: !sandbox.available(), timeout: 15000,
}, async t => {
    const work = fs.mkdtempSync(path.join(os.tmpdir(), "panda-shell-"));
    t.after(() => fs.rmSync(work, { force: true, recursive: true }));
    let output = "";
    const { promise: exited, resolve: onExit } = Promise.withResolvers();
    const shell = sandbox.openShell(work, {
        cols: 80, rows: 24, onExit, onData: data => { output += data; },
    });
    t.after(() => shell.close());
    const input = data => shell.send({ data });
    async function expect(pattern) {
        for (let i = 0; i < 80; i++) {
            if (pattern.test(stripVTControlCharacters(output))) break;
            await delay(50);
        }
        assert.match(stripVTControlCharacters(output), pattern);
        output = "";
    }
    await expect(/\/work ❯/);
    input("mkdir sub && cd sub\r");
    await expect(/\/work\/sub ❯/);
    shell.send({ cols: 103, rows: 32 });
    input("pwd; stty size\r");
    await expect(/\/work\/sub\r?\n32 103/);
    input("sleep 30\r");
    await expect(/sleep 30\r?\n/);
    input("\x03");
    await expect(/\/work\/sub ❯/);
    input("exit\r");
    await exited;
    assert.deepEqual(fs.readdirSync(work), ["sub"]);
});
