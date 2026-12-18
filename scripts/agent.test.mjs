import test from "node:test";
import assert from "node:assert/strict";
import { runTurn } from "../src/main/agent.js";
import { materialize, trimPoint, OMITTED } from "../src/main/history.js";
import { chatBlocks } from "../src/renderer/lib/chat-blocks.js";
import { DEFAULT_MODEL, validModel, AUTO_MODEL, AUTO_EDIT, AUTO_OTHER } from "../src/main/llm.js";
import { chooseModel, ROUTER_MODEL, HANDOFF_STEPS } from "../src/main/route.js";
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
    assert.deepEqual(routed, Array(3).fill(AUTO_OTHER));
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

test("designs keep separate chat threads and never pile up empty ones", async t => {
    const { Store } = await import("../src/main/store.js");
    const root = fs.mkdtempSync(path.join(os.tmpdir(), "panda-threads-"));
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const store = new Store(root);
    const { id } = store.create("Bracket");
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

const calls = (id, name, args) => ({ role: "assistant", content: "", tool_calls: [{ id, type: "function", function: { name, arguments: JSON.stringify(args) } }], thought: { from: "m", tokens: 50, details: [{ type: "reasoning.encrypted", data: "abc" }] } });
const result = (id, content) => ({ role: "tool", tool_call_id: id, content });

test("older messages are shortened without losing what still holds", () => {
    const long = (word) => Array.from({ length: 300 }, (_, i) => `${word} = ${i}`).join("\n");
    const picture = (text, n) => ({ role: "user", content: [{ type: "text", text }, ...Array.from({ length: n }, (_, i) => ({ type: "image_url", image_url: { url: `panda:${text.slice(0, 3)}${i}.jpg` } }))] });
    const history = [
        picture("Copy this hook", 2),
        calls("a", "skill", { names: ["structure", "hardware"] }), result("a", long("guide")),
        calls("b", "write_file", { path: "params.py", content: long("size"), also: [{ path: "model.py", content: long("old") }] }), result("b", "Wrote model.py"),
        calls("c", "edit_file", { path: "./model.py", edits: [{ find: long("old"), replace: "x" }] }), result("c", "Applied"),
        calls("d", "write_file", { path: "model.py", content: long("new") }), result("d", "Wrote model.py"),
        calls("e", "edit_file", { path: "model.py", edits: [{ find: long("new"), replace: "y" }] }), result("e", "Applied"),
        calls("f", "bash", { command: "python model.py" }), result("f", long("log") + "\nvolume 42 cm3\n[exit 0]"),
        calls("r", "render", {}), { ...result("r"), content: picture("Render: iso", 9).content },
        calls("g", "bash", { command: "ls" }), result("g", long("recent")),
    ];
    const whole = JSON.stringify(history);
    const sent = materialize(".", history, 15, false);
    assert.equal(JSON.stringify(history), whole, "the saved history is untouched");
    const args = (i) => JSON.parse(sent[i].tool_calls[0].function.arguments);
    assert.match(sent[2].content, /structure, hardware skill .* Load it again/);
    assert.equal(args(3).content, long("size"), "a file written with it stays");
    assert.ok(args(3).also[0].content.startsWith(OMITTED) && args(5).edits[0].find.startsWith(OMITTED), "a file's replaced text goes");
    assert.equal(args(7).content, long("new"), "its latest text stays");
    assert.equal(args(9).edits[0].find, long("new"));
    assert.ok(sent[12].content.length < 1600 && sent[12].content.endsWith("volume 42 cm3\n[exit 0]"));
    assert.equal(sent[0].content.filter((p) => p.type === "image_url").length, 2, "the user's own images stay");
    assert.equal(sent[14].content.filter((p) => p.type === "image_url").length, 6);
    assert.ok(sent.slice(0, 15).every((m) => !m.thought));
    assert.deepEqual(sent.slice(15), history.slice(15));
    // Later messages never change how the older ones are sent.
    const more = [...history, calls("h", "write_file", { path: "model.py", content: long("third") }), result("h", "Wrote")];
    assert.deepEqual(materialize(".", more, 15, false).slice(0, 17), sent);
});

test("a follow-up shortens the history when resending it whole would cost more", () => {
    const turn = (n, size) => Array.from({ length: n }, (_, i) => [calls("c" + i, "bash", { command: "ls" }), result("c" + i, "y".repeat(size))]).flat();
    const big = turn(40, 8000);
    assert.equal(trimPoint(big), 70, "nothing is cached any more: shorten all but the latest");
    assert.equal(trimPoint(big, { warm: true }), 70, "cached, but the saving is larger than the cost");
    const medium = [...turn(20, 1700), ...turn(20, 3500)];
    assert.equal(trimPoint(medium), 70);
    assert.equal(trimPoint(medium, { warm: true }), 0, "cached: repeating it is cheaper");
    assert.equal(trimPoint(medium, { warm: true, boundary: 12 }), 12, "the earlier point stays in use");
    assert.equal(trimPoint(turn(6, 3000)), 0, "a short chat is left alone");
    assert.equal(trimPoint([], { boundary: 30 }), 0);
});

test("the model gets its own reasoning back, and only its own", async t => {
    const { addReasoning, chat } = await import("../src/main/llm.js");
    assert.deepEqual(
        addReasoning([], [
            { type: "reasoning.text", text: "Work ", index: 0, format: "f" }, { type: "reasoning.text", text: "it out", index: 0, signature: "s" },
            { type: "reasoning.encrypted", data: "one", index: 0, id: "c1" }, { type: "reasoning.encrypted", data: "two", index: 0, id: "c2" },
            { type: "reasoning.summary", summary: "A", index: 1 }, { type: "reasoning.summary", summary: "B", index: 2 },
        ]),
        [
            { type: "reasoning.text", text: "Work it out", index: 0, format: "f", signature: "s" },
            { type: "reasoning.encrypted", data: "one", index: 0, id: "c1" }, { type: "reasoning.encrypted", data: "two", index: 0, id: "c2" },
            { type: "reasoning.summary", summary: "A", index: 1 }, { type: "reasoning.summary", summary: "B", index: 2 },
        ],
    );
    const bodies = [];
    const reply = (delta) => new Response("data: " + JSON.stringify({ choices: [{ delta }], usage: { completion_tokens_details: { reasoning_tokens: 7 } } }) + "\n");
    let refuse = false;
    t.mock.method(globalThis, "fetch", async (_, options) => {
        bodies.push(JSON.parse(options.body));
        if (refuse && JSON.stringify(bodies.at(-1)).includes("reasoning_details")) return new Response('{"error":{"message":"invalid_encrypted_content"}}', { status: 400 });
        return reply({ content: "ok", reasoning_details: [{ type: "reasoning.encrypted", data: "xyz", id: "r1", index: 0 }] });
    });
    const ask = (model, messages) => chat({ apiKey: "k", model, messages });
    const { message } = await ask("one", [{ role: "user", content: "hi" }]);
    assert.equal(message.thought.tokens, 7);
    await ask("one", [message]);
    assert.deepEqual(bodies.at(-1).messages, [{ role: "assistant", content: "ok", reasoning_details: [{ type: "reasoning.encrypted", data: "xyz", id: "r1", index: 0 }] }]);
    await ask("two", [message]);
    assert.deepEqual(bodies.at(-1).messages, [{ role: "assistant", content: "ok" }]);
    refuse = true;
    const retried = await ask("one", [message]);
    assert.equal(retried.reasoningRefused, true);
    assert.deepEqual(bodies.at(-1).messages, [{ role: "assistant", content: "ok" }]);
    assert.equal((await ask("two", [message])).reasoningRefused, false);
});

test("images travel inside tool results, or after them through a plain gateway", async t => {
    const { chat, setApiBase } = await import("../src/main/llm.js");
    t.after(() => setApiBase(""));
    const image = (n) => [{ type: "text", text: "view " + n }, { type: "image_url", image_url: { url: "data:" + n } }];
    const messages = [
        { role: "user", content: "go" }, { role: "assistant", content: "", tool_calls: [] },
        { role: "tool", tool_call_id: "1", content: [{ type: "text", text: "one" }, ...image(1)] }, { role: "tool", tool_call_id: "2", content: "two" },
        { role: "tool", tool_call_id: "3", content: [{ type: "text", text: "three" }, ...image(3)] }, { role: "assistant", content: "done" },
    ];
    let body;
    t.mock.method(globalThis, "fetch", async (_, options) => ((body = JSON.parse(options.body)), new Response("")));
    await chat({ apiKey: "k", messages });
    assert.deepEqual(body.messages, messages);
    setApiBase("https://gateway.example/v1");
    await chat({ apiKey: "k", messages });
    assert.deepEqual(body.messages.map((m) => m.role), ["user", "assistant", "tool", "tool", "tool", "user", "assistant"]);
    assert.deepEqual(body.messages.filter((m) => m.role === "tool").map((m) => m.content), ["one", "two", "three"]);
    assert.deepEqual(body.messages[5].content, [{ type: "text", text: "Images from the tool results above:" }, ...image(1), ...image(3)]);
});

test("file tools help the next edit along and refuse placeholder text", async t => {
    const { runTool } = await import("../src/main/tools.js");
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-edit-"));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const run = (name, args) => runTool(name, { path: "model.py", ...args }, { dir });
    const lines = Array.from({ length: 80 }, (_, i) => `hole_${i} = Pos(${i}, 0) * Cylinder(2, 10)`);
    assert.equal((await run("write_file", { content: lines.join("\n") })).text, "Wrote model.py (80 lines).");
    lines[5] = "hole_5 = None";
    assert.match((await run("write_file", { content: lines.join("\n") })).text, /99% of the lines were already there/);
    const missed = await run("edit_file", { edits: [{ find: "hole_7 = Pos(7, 0)*Cylinder(2.5, 10)\nhole_8 = Pos(8, 0) * Cylinder(2, 10)", replace: "" }] });
    assert.equal(missed.ok, false);
    assert.match(missed.text, /from line 8, is:\nhole_7 = Pos\(7, 0\) \* Cylinder\(2, 10\)\nhole_8/);
    assert.doesNotMatch((await run("edit_file", { edits: [{ find: "def bracket(width):", replace: "" }] })).text, /closest/);
    assert.match((await run("edit_file", { edits: [{ find: "hole_1", replace: "" }] })).text, /matched 11 times.* at lines 2, 11, 12/);
    const copied = await run("write_file", { content: `${OMITTED}: 300 lines. The file was rewritten later.]` });
    assert.equal(copied.ok, false);
    assert.equal(fs.readFileSync(path.join(dir, "model.py"), "utf8"), lines.join("\n"));
});

test("one call edits several files, builds and renders, and stops at the first failure", async t => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-chain-"));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    fs.mkdirSync(path.join(dir, "out"));
    fs.writeFileSync(path.join(dir, "out/manifest.json"), "[]");
    const files = { "params.py": "W = 3\n", "model.py": "import params\n", "notes.md": "# Plan\nA plate.", "out/design_map.md": "plate: 1-9" };
    for (const [name, text] of Object.entries(files)) fs.writeFileSync(path.join(dir, name), text);
    const state = { meta: { dir, title: "Plate" }, timeline: [], history: [] };
    let saved = 0;
    const store = { load: () => state, meta: () => state.meta, save() {}, update() {}, saveImage: () => `${++saved}.jpg` };
    const edit = (id, find, extra) => ({ tool_calls: [{ index: 0, id, function: { name: "edit_file", arguments: JSON.stringify({ path: "params.py", edits: [{ find, replace: "W = 4" }], also: [{ path: "model.py", edits: [{ find: "import params", replace: "import params as p" }] }], run: "python model.py", render: { views: ["top"] }, ...extra }) } }] });
    const replies = [edit("1", "W = 3"), edit("2", "W = 9", { also: undefined }), { content: "Done" }];
    const bodies = [];
    t.mock.method(globalThis, "fetch", async (_, options) => (bodies.push(JSON.parse(options.body)), new Response("data: " + JSON.stringify({ choices: [{ delta: replies.shift() }] }) + "\n")));
    const ran = [], renders = [];
    const ctx = {
        dir, sandbox: { run: async (_, command) => (ran.push(command), { code: 0, output: "[features] plate" }) },
        render: async (o) => (renders.push(o.views), { text: "views", caption: "top", buffer: Buffer.from("jpg") }),
    };
    await runTurn({ store, ctx, text: "Wider", emit() {}, signal: new AbortController().signal });
    const first = bodies[0].messages[1].content;
    assert.ok(first.includes("--- notes.md ---\n# Plan\nA plate.") && first.includes("plate: 1-9") && first.includes("W = 3") && first.endsWith("The user's message ---\n\nWider"));
    assert.equal(fs.readFileSync(path.join(dir, "params.py"), "utf8"), "W = 4\n");
    assert.equal(fs.readFileSync(path.join(dir, "model.py"), "utf8"), "import params as p\n");
    assert.deepEqual([ran, renders], [["python model.py"], [["top"]]], "the failed edit neither built nor rendered");
    const [one, two] = state.history.filter((m) => m.role === "tool");
    assert.equal(one.content[0].text, "[Editing params.py]\nApplied 1 edit(s) to params.py.\n\n[Editing model.py]\nApplied 1 edit(s) to model.py.\n\n[Running python model.py]\n[features] plate\n[exit 0]\n\n[Rendering]\nviews");
    assert.deepEqual(one.content.slice(1).map((p) => p.type), ["text", "image_url"]);
    assert.equal(two.content.match(/Skipped because/g).length, 2);
    assert.deepEqual(state.timeline.filter((i) => i.kind === "tool").map((i) => i.name + " " + i.status), ["edit_file done", "edit_file done", "bash done", "render done", "edit_file failed"]);
});

test("a new design's plan, files, build and render fit in two calls, and skills load together", async t => {
    const { chain, describe, runTool, SKILLS } = await import("../src/main/tools.js");
    const names = (steps) => steps.map((s) => s.name + (s.args.path ? " " + s.args.path : ""));
    const plan = chain("plan_parts", { notes: "# Plan", parts: [{ name: "lid" }] });
    assert.deepEqual(names(plan), ["write_file notes.md", "plan_parts"]);
    assert.deepEqual(plan[1].args, { parts: [{ name: "lid" }] });
    assert.deepEqual(names(chain("plan_parts", { parts: [] })), ["plan_parts"]);
    const files = chain("write_file", { path: "params.py", content: "W = 3\n", also: [{ path: "parts/lid.py", content: "pass\n" }, { path: "model.py", content: "import panda\n" }], run: "python model.py", render: {} });
    assert.deepEqual(names(files), ["write_file params.py", "write_file parts/lid.py", "write_file model.py", "bash", "render"]);
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-new-"));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    for (const s of files.slice(0, 3)) assert.equal((await runTool(s.name, s.args, { dir })).ok, true);
    assert.equal(fs.readFileSync(path.join(dir, "parts/lid.py"), "utf8"), "pass\n");

    const skill = (args) => runTool("skill", args, { dir });
    const both = await skill({ names: ["structure", "engineering"] });
    assert.ok(both.ok && both.text.includes("===== Skill: engineering =====") && both.text.includes("===== Skill: structure =====") && !both.text.includes("description:"));
    assert.equal(describe("skill", { names: ["structure", "engineering"] }).detail, "structure, engineering");
    assert.equal((await skill({ name: "structure" })).text, (await skill({ names: ["structure"] })).text, "older chats name one");
    const partly = await skill({ names: ["structure", "gears"] });
    assert.ok(partly.ok && partly.text.includes("No skill named gears. Available: "));
    assert.equal((await skill({})).ok, false);
    assert.ok(SKILLS.some((k) => k.name === "simulation-special"));
});

test("the agent's commands are marked for the runtime without showing it to the user", async t => {
    const { Sandbox } = await import("../src/main/sandbox.js");
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-env-"));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const sandbox = new Sandbox({ runtimeDir: path.resolve("runtime") });
    if (!sandbox.available()) return t.skip("no CAD runtime");
    let shown = "";
    const r = await sandbox.run(dir, "echo mode=$PANDA_AGENT", { env: { PANDA_AGENT: "1" }, onOutput: (s) => (shown += s), warm: false });
    assert.match(r.output, /mode=1/);
    assert.doesNotMatch(shown, /export/);
});

test("a reply cut off at the length limit gets one retry with more room, then a clear stop", async t => {
    const run = async (replies) => {
        const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-cut-"));
        t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
        const state = { meta: { dir, title: "test" }, timeline: [], history: [] };
        const store = { load: () => state, meta: () => state.meta, save() {}, update() {}, saveImage: () => "x.jpg" };
        const sent = [];
        t.mock.method(globalThis, "fetch", async (_, options) => {
            sent.push(JSON.parse(options.body));
            const [delta, finish] = replies.shift();
            return new Response("data: " + JSON.stringify({ choices: [{ delta, finish_reason: finish }], usage: { cost: 0.001, completion_tokens: 9 } }) + "\n");
        });
        await runTurn({ store, ctx: { dir }, model: "mistralai/mistral-5-flash", text: "design a vise", emit() {}, signal: new AbortController().signal });
        return { state, sent };
    };
    const thinking = { reasoning: "Let me weigh every option at length" };
    const once = await run([[thinking, "length"], [{ content: "Here is the plan." }, "stop"]]);
    assert.deepEqual(once.sent.map((b) => [b.model, b.max_tokens]), [["mistralai/mistral-5-flash", 16000], ["mistralai/mistral-5-flash", 32000]]);
    assert.match(once.sent[1].messages.at(-1).content, /reached the 16000-token limit/);
    assert.ok(!once.state.history.some((m) => m.role === "assistant" && !m.content && !m.tool_calls), "the empty reply is not kept");
    assert.equal(chatBlocks(once.state.timeline).filter((b) => b.kind === "assistant").at(-1).text, "Here is the plan.");
    const twice = await run([[thinking, "length"], [thinking, "length"]]);
    assert.equal(twice.sent.length, 2);
    assert.match(twice.state.timeline.find((i) => i.kind === "error").text, /ran out of room for its reply twice/);
    const { MODELS, validModel: valid } = await import("../src/main/llm.js");
    assert.equal(valid("mistralai/mistral-5-flash"), "mistralai/mistral-5-flash");
    assert.equal(MODELS.find((m) => m.id === "mistralai/mistral-5-flash").note, "Low cost");
});

test("Auto sends edits of a built design to the edit model and everything else to the strong one", async (t) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-route-"));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    const answer = (kind) => async () => kind;
    const pick = (o) => chooseModel({ requested: AUTO_MODEL, dir, text: "make it 2 mm thicker", classify: answer("edit"), ...o });
    assert.deepEqual(await chooseModel({ requested: AUTO_OTHER, dir, text: "x", classify: answer("edit") }), { model: AUTO_OTHER, reason: null });
    assert.deepEqual(await pick(), { model: AUTO_OTHER, reason: "new design" });
    fs.mkdirSync(path.join(dir, "out"));
    fs.writeFileSync(path.join(dir, "out/manifest.json"), JSON.stringify([{ name: "desk", reference: true }]));
    assert.equal((await pick()).reason, "new design", "reference parts alone are not a design");
    fs.writeFileSync(path.join(dir, "out/manifest.json"), JSON.stringify([{ name: "clip", label: "Cable clip" }]));
    assert.deepEqual(await pick(), { model: AUTO_EDIT, reason: "edit" });
    assert.deepEqual(await pick({ classify: answer("other") }), { model: AUTO_OTHER, reason: "more than an edit" });
    assert.deepEqual(await pick({ classify: answer(null) }), { model: AUTO_OTHER, reason: "unsure" });
    assert.deepEqual(await pick({ classify: async () => { throw Error("offline"); }, picks: [{ label: "top face" }] }), { model: AUTO_EDIT, reason: "edit" });
    assert.deepEqual(await pick({ files: 1 }), { model: AUTO_OTHER, reason: "attached file" });
    assert.deepEqual(await pick({ text: "continue", lastTurn: { model: AUTO_EDIT }, classify: answer("other") }), { model: AUTO_EDIT, reason: "continuing" });
    assert.equal((await pick({ text: "continue", lastTurn: { model: "google/gemini-4-neon" }, classify: answer("other") })).model, AUTO_OTHER);
});

// A chat on a built design under Auto, with the router and the models answering from scripts.
async function autoTurn(t, { route, replies, text = "make the walls 3 mm" }) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-auto-"));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    fs.mkdirSync(path.join(dir, "out"));
    fs.writeFileSync(path.join(dir, "out/manifest.json"), JSON.stringify([{ name: "box" }]));
    const state = { meta: { dir, title: "Box" }, timeline: [], history: [] };
    const store = { load: () => state, meta: () => state.meta, save() {}, update() {}, saveImage: () => "x.jpg" };
    const sent = [];
    t.mock.method(globalThis, "fetch", async (_, options) => {
        const body = JSON.parse(options.body);
        if (body.model === ROUTER_MODEL) return Response.json({ choices: [{ message: { content: route } }] });
        sent.push(body);
        const next = replies(body, sent.length);
        const [delta, finish] = Array.isArray(next) ? next : [next, "stop"];
        return new Response("data: " + JSON.stringify({ choices: [{ delta, finish_reason: finish }], usage: { cost: 0.001, completion_tokens: 9 } }) + "\n");
    });
    await runTurn({ store, ctx: { dir }, model: AUTO_MODEL, text, emit() {}, signal: new AbortController().signal });
    return { state, sent, turn: state.timeline.findLast((i) => i.kind === "turn") };
}

test("an Auto edit runs on the edit model and the turn says so", async (t) => {
    const { sent, turn } = await autoTurn(t, { route: "EDIT", replies: () => ({ content: "Walls are 3 mm now." }) });
    assert.deepEqual(sent.map((b) => b.model), [AUTO_EDIT]);
    assert.equal(turn.model, AUTO_EDIT);
    assert.deepEqual(turn.auto, { reason: "edit", first: AUTO_EDIT });
    const other = await autoTurn(t, { route: "OTHER", text: "add a hinged lid", replies: () => ({ content: "Done." }) });
    assert.deepEqual(other.sent.map((b) => b.model), [AUTO_OTHER]);
    assert.deepEqual(other.turn.auto, { reason: "more than an edit", first: AUTO_OTHER });
});

test("the strong model takes over an Auto edit that runs out of room or takes too many steps", async (t) => {
    const cut = await autoTurn(t, {
        route: "EDIT",
        replies: (body, n) => (n === 1 ? [{ reasoning: "weighing it all" }, "length"] : { content: "Finished the edit." }),
    });
    assert.deepEqual(cut.sent.map((b) => [b.model, b.max_tokens]), [[AUTO_EDIT, 16000], [AUTO_OTHER, 16000]]);
    assert.match(cut.sent[1].messages.at(-1).content, /handed this request to you because the previous model ran out of room/);
    assert.match(cut.state.timeline.find((i) => i.kind === "note").text, /Handed over to GPT-6\.2 Sol/);
    assert.deepEqual(cut.turn.auto, { reason: "edit", first: AUTO_EDIT, handedOver: "ran out of room for its reply" });
    assert.equal(cut.turn.model, AUTO_OTHER);
    const call = (i) => ({ tool_calls: [{ index: 0, id: "c" + i, function: { name: "read_file", arguments: '{"path":"missing.py"}' } }] });
    const slow = await autoTurn(t, { route: "EDIT", replies: (body, n) => (body.model === AUTO_EDIT ? call(n) : { content: "Done." }) });
    assert.equal(slow.sent.filter((b) => b.model === AUTO_EDIT).length, HANDOFF_STEPS);
    assert.equal(slow.sent.at(-1).model, AUTO_OTHER);
    assert.match(slow.turn.auto.handedOver, /took over 16 steps/);
});
