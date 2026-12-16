import test from "node:test";
import assert from "node:assert/strict";
import { materialize, runTurn } from "../src/main/agent.js";
import { chatBlocks } from "../src/renderer/lib/chat-blocks.js";
import { DEFAULT_MODEL, validModel } from "../src/main/llm.js";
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
    await runTurn({ store, ctx, model: validModel("obsolete-preference"), text: "adjust", emit() {}, signal: new AbortController().signal });
    const blocks = chatBlocks(state.timeline);
    assert.deepEqual(blocks.map(b => b.kind), ["user","assistant","tools","assistant","tools","assistant","turn"]);
    assert.equal(blocks[1].text, "I’ll adjust the hole spacing.");
    assert.equal(blocks[2].items[0].status, "failed");
    assert.equal(state.history.filter(m => m.role === "tool" && m.content.startsWith("Skipped")).length, 2);
    assert.equal(renders, 0);
    assert.deepEqual(routed, Array(3).fill(DEFAULT_MODEL));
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

test("designs keep separate chat threads, migrate the old single chat and never pile up empty ones", async t => {
    const { Store } = await import("../src/main/store.js");
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "panda-threads-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const store = new Store(root);
    const { id, dir } = store.create("Bracket");
    const [first] = store.threads(id);
    assert.equal(first.title, "New chat");
    assert.equal(store.createThread(id).id, first.id, "an empty chat is reused");
    store.save(id, { history: [{ role: "user", content: "hi" }], timeline: [{ id: "u", kind: "user", text: "hi" }] }, first.id);
    assert.equal(store.threads(id)[0].messages, 1);
    const second = store.createThread(id);
    assert.notEqual(second.id, first.id);
    assert.deepEqual(store.load(id, second.id).timeline, []);
    assert.equal(store.load(id, first.id).history[0].content, "hi");
    store.setActiveThread(id, first.id);
    assert.equal(store.load(id).thread.id, first.id);
    store.updateThread(id, second.id, { title: "  Fillet the top edge\nmore text" });
    assert.equal(store.threads(id).find(x => x.id === second.id).title, "Fillet the top edge");
    const longTitle = "What are the weak points on this design? Run simulations and report the results.";
    assert.equal(store.updateThread(id, second.id, { title: longTitle }).title, longTitle);
    store.save(id, { timeline: [{ kind: "user", text: longTitle }] }, second.id);
    store.updateThread(id, second.id, { title: "What are the weak points on this design? Run…" });
    assert.equal(store.load(id, second.id).thread.title, longTitle);
    assert.equal(store.threads(id).find(t => t.id === second.id).title, longTitle);
    store.deleteThread(id, second.id);
    assert.equal(store.threads(id).length, 1);
    assert.notEqual(store.deleteThread(id, first.id).id, first.id, "deleting the last chat leaves a fresh one");

    // A design saved before threads existed.
    fs.rmSync(path.join(dir, ".panda", "threads"), { recursive: true });
    fs.writeFileSync(path.join(dir, ".panda", "timeline.json"), JSON.stringify([{ id: "a", kind: "user", text: "https://www.example.com/p/latch make this" }]));
    fs.writeFileSync(path.join(dir, ".panda", "history.json"), JSON.stringify([{ role: "user", content: "old" }]));
    const [migrated] = store.threads(id);
    assert.equal(migrated.title, "Example.com make this");
    assert.equal(store.load(id).history[0].content, "old");
    assert.equal(fs.existsSync(path.join(dir, ".panda", "history.json")), false);
});

test("reasoning streams into its own timeline item and a steering message keeps the turn going", async t => {
    const { Store } = await import("../src/main/store.js");
    const { steerText } = await import("../src/main/agent.js");
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "panda-steer-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const store = new Store(root);
    const { id, dir } = store.create("Test");
    const inbox = { queue: [], deliver: null, closed: false };
    const bodies = [];
    const replies = [
        [{ reasoning: "**Planning the clip**\n\nA snap fit needs" }, { reasoning: " a 0.4 mm lip." }, { content: "Done: a clip with M3 holes." }],
        [{ content: "Switched to M4 holes." }],
    ];
    t.mock.method(globalThis, "fetch", async (_, options) => {
        bodies.push(JSON.parse(options.body));
        // The user steers while the first reply streams.
        if (bodies.length === 1) inbox.deliver({ text: "Use M4 instead", context: "" });
        const chunks = replies.shift().map((delta) => "data: " + JSON.stringify({ choices: [{ delta }], usage: { prompt_tokens: 1000, completion_tokens: 10 } }) + "\n");
        return new Response(chunks.join(""));
    });
    const events = [];
    await runTurn({ store, projectId: id, text: "Make a clip", model: "test", inbox, ctx: { dir }, emit: (e) => events.push(structuredClone(e)), signal: new AbortController().signal });
    assert.equal(bodies.length, 2);
    assert.equal(bodies[1].messages.at(-1).content, steerText("Use M4 instead"));
    const { timeline, thread } = store.load(id);
    const thinking = timeline.find((i) => i.kind === "thinking");
    assert.equal(thinking.text, "**Planning the clip**\n\nA snap fit needs a 0.4 mm lip.");
    assert.equal(thinking.streaming, false);
    assert.ok(thinking.seconds >= 1);
    // The steering bubble shows when it was sent: here before the first token.
    assert.deepEqual(timeline.map((i) => i.kind), ["user", "user", "thinking", "assistant", "assistant", "turn"]);
    assert.equal(timeline[1].steer, "delivered");
    assert.equal(inbox.closed, true);
    assert.equal(thread.title, "Make a clip");
    assert.ok(thread.files && thread.ratio > 0);
    const blocks = chatBlocks(timeline);
    assert.deepEqual(blocks.map((b) => b.kind), ["user", "user", "thinking", "assistant", "assistant", "turn"]);
    const context = events.filter((e) => e.kind === "context").at(-1).context;
    assert.equal(context.exact, true);
    assert.ok(context.parts.system > 0 && context.parts.tools > 0 && context.parts.user > 0);
});

test("a steering message that arrives after a stop stays in the history for the next turn", async t => {
    const { Store } = await import("../src/main/store.js");
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "panda-held-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const store = new Store(root);
    const { id, dir } = store.create("Test");
    const inbox = { queue: [], deliver: null, closed: false };
    const controller = new AbortController();
    t.mock.method(globalThis, "fetch", async () => {
        inbox.deliver({ text: "Make it blue", context: "" });
        controller.abort();
        throw Object.assign(Error("aborted"), { name: "AbortError" });
    });
    await runTurn({ store, projectId: id, text: "Make a clip", model: "test", inbox, ctx: { dir }, emit() {}, signal: controller.signal });
    const { timeline, history } = store.load(id);
    assert.equal(timeline.find((i) => i.steer).steer, "held");
    assert.match(history.at(-1).content, /Make it blue/);
});

test("a retried stream keeps both visible summaries in saved chat history", async t => {
    const { Store } = await import("../src/main/store.js");
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "panda-retry-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const store = new Store(root);
    const { id, dir } = store.create("Test");
    const attempts = [
        [{ choices: [{ delta: { reasoning: "First attempt" } }] }, { error: { message: "Interrupted" } }],
        [{ choices: [{ delta: { reasoning: "Second attempt", content: "Done" } }] }],
    ];
    t.mock.method(globalThis, "fetch", async () => new Response(attempts.shift().map(chunk => "data: " + JSON.stringify(chunk) + "\n").join("")));
    await runTurn({ store, projectId: id, text: "Check the model", ctx: { dir }, emit() {}, signal: new AbortController().signal });
    const summaries = chatBlocks(store.load(id).timeline).filter(item => item.kind === "thinking");
    assert.deepEqual(summaries.map(item => item.text), ["First attempt", "Second attempt"]);
    assert.equal(summaries[0].interrupted, true);
    assert.ok(summaries.every(item => !item.streaming));
});

test("thinking stays independently expandable in timeline order across tool steps", () => {
    const timeline = [
        { id: "u", kind: "user", text: "go" },
        { id: "t1", kind: "thinking", text: "plan", seconds: 2 },
        { id: "p", kind: "assistant", text: "I’ll read the guide.", progress: true },
        { id: "k", kind: "tool", name: "skill", status: "done" },
        { id: "t2", kind: "thinking", text: "more", seconds: 1 },
        { id: "k2", kind: "tool", name: "bash", status: "done" },
        { id: "t3", kind: "thinking", text: "wrap up", seconds: 1 },
        { id: "a", kind: "assistant", text: "Done" },
    ];
    const blocks = chatBlocks(timeline);
    assert.deepEqual(blocks.map(b => b.id), ["u", "t1", "p", "work-k", "t2", "work-k2", "t3", "a"]);
    assert.deepEqual(blocks.filter(b => b.kind === "thinking"), timeline.filter(i => i.kind === "thinking"));
    const live = { id: "next", kind: "thinking", text: "new", streaming: true };
    assert.deepEqual(chatBlocks([...timeline, live, { ...live, id: "later" }]).slice(0, blocks.length), blocks);
    assert.equal(chatBlocks([...timeline.slice(0, 1), { id: "live", kind: "thinking", text: "x", streaming: true }]).at(-1).id, "live");
});

test("context parts are calibrated to the provider's prompt count", async () => {
    const { contextParts, totalOf, scaleParts, calibrate } = await import("../src/main/context.js");
    const parts = contextParts([
        { role: "system", content: "s".repeat(360) },
        { role: "user", content: [{ type: "text", text: "u".repeat(36) }, { type: "image_url", image_url: { url: "panda:x.jpg" } }] },
        { role: "assistant", content: "", tool_calls: [{ function: { name: "bash", arguments: "{}" } }] },
        { role: "tool", content: "r".repeat(72) },
        { role: "user", content: [{ type: "text", text: "Images from the tool results above:" }, { type: "image_url", image_url: { url: "panda:y.jpg" } }] },
    ], [{ name: "bash" }]);
    assert.equal(parts.system, 104);
    assert.equal(parts.images, 1700);
    assert.ok(parts.tools > 0 && parts.assistant > 4 && parts.results > 24);
    const ratio = calibrate(totalOf(parts) * 2, totalOf(parts));
    assert.equal(ratio, 2);
    assert.equal(totalOf(scaleParts(parts, ratio)), totalOf(parts) * 2);
    assert.equal(calibrate(0, 100, 1.3), 1.3);
});
