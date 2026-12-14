import test from "node:test";
import assert from "node:assert/strict";
import { materialize, runTurn } from "../src/main/agent.js";
import { chatBlocks } from "../src/renderer/lib/chat-blocks.js";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

test("the active turn keeps a stable prefix across old text and image thresholds", () => {
    const history = Array.from({ length: 55 }, (_, i) => i % 2
        ? { role: "tool", content: "x".repeat(2500) }
        : { role: "user", content: [{ type: "image_url", image_url: { url: "data:image/jpeg;base64,AA==" } }] });
    const before = materialize(".", history.slice(0, 34));
    assert.deepEqual(materialize(".", history).slice(0, 34), before);
    assert.equal(materialize(".", history, 54)[1].content.includes("trimmed"), true);
    assert.deepEqual(materialize(".", history), history);
});

test("progress precedes cards, failed edits skip dependent actions, summaries end the turn", async t => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-test-"));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const state = { meta: { dir, title: "test" }, timeline: [], history: [] };
    const store = { load: () => state, meta: () => state.meta, save() {}, update() {}, saveImage: () => "render.jpg" };
    const calls = [
        ["edit_file", { path: "model.py", edits: [] }],
        ["bash", { command: "python model.py" }],
        ["render", {}],
    ].map(([name, args], index) => ({ index, id: String(index), function: { name, arguments: JSON.stringify(args) } }));
    const replies = [
        { content: "I’ll adjust the hole spacing.", tool_calls: calls },
        { tool_calls: [{ index: 0, id: "3", function: { name: "write_file", arguments: '{"path":"notes.md","content":"plan"}' } }] },
        { content: "Summary" },
    ];
    const routed = [];
    t.mock.method(globalThis, "fetch", async (_, options) => {
        routed.push(JSON.parse(options.body).model);
        const data = { choices: [{ delta: replies.shift() }], usage: { cost: 0.01, completion_tokens: 5 } };
        return new Response("data: " + JSON.stringify(data) + "\n");
    });
    fs.mkdirSync(path.join(dir, "out"));
    fs.writeFileSync(path.join(dir, "out/manifest.json"), "[]");
    let renders = 0;
    const ctx = { dir, focus() {}, render() { renders++; return { text: "views", buffer: Buffer.from("jpg") }; } };
    await runTurn({ store, ctx, model: "obsolete-preference", text: "adjust", emit() {}, signal: new AbortController().signal });
    const blocks = chatBlocks(state.timeline);
    assert.deepEqual(blocks.map(b => b.kind), ["user","assistant","tools","assistant","tools","assistant","turn"]);
    assert.equal(blocks[1].text, "I’ll adjust the hole spacing.");
    assert.equal(blocks[2].items[0].status, "failed");
    assert.equal(state.history.filter(m => m.role === "tool" && m.content.startsWith("Skipped")).length, 2);
    assert.equal(renders, 0);
    assert.deepEqual(routed, Array(3).fill("openai/gpt-6.2-sol"));
    assert.equal(blocks[5].text, "Summary");
    assert.equal(blocks[6].completion, 15);
    assert.equal(blocks[6].cost, 0.03);
    assert.equal(blocks[6].reviewer, undefined);
});

test("design names trim outside whitespace and preserve casing after the first letter", async t => {
    const { Store } = await import("../src/main/store.js");
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-names-"));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const store = new Store(dir);
    const project = store.create("  camera Mount V2  ");
    assert.equal(project.title, "Camera Mount V2");
    store.update(project.id, { title: "  étau M5  " });
    assert.equal(store.meta(project.id).title, "Étau M5");
    store.update(project.id, { title: "   " });
    assert.equal(store.meta(project.id).title, "Étau M5");
});
