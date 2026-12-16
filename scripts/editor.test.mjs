import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "three";
import { Viewer, layoutPrint } from "../src/renderer/lib/viewer.js";
import { md } from "../src/renderer/lib/markdown.js";
import { chatBlocks, groupWork } from "../src/renderer/lib/chat-blocks.js";

test("Markdown tables scroll independently and preserve alignment and safe inline formatting", () => {
    const html = md("| Part | Load |\n| --- | ---: |\n| **Case** | 10 N |\n| <script> | 12 N |");
    assert.match(html, /<div class="md-table"><table>/);
    assert.match(html, /<th align="right">Load<\/th>/);
    assert.match(html, /<td align="right">10 N<\/td>/);
    assert.match(html, /<strong>Case<\/strong>/);
    assert.doesNotMatch(html, /<script>/);
});

const command = { kind: "tool", id: "a", name: "bash" };
const answer = { kind: "assistant", id: "b", text: "Finished" };
const review = { kind: "tool", id: "c", name: "review", status: "done" };

test("review precedes the answer, preserving the stored timeline", () => {
    const timeline = [command, answer, review];
    const blocks = chatBlocks(timeline);
    assert.deepEqual(blocks[0].items, [command, review]);
    assert.equal(blocks[1], answer);
    assert.equal(timeline[1], answer);
    assert.equal(chatBlocks([command, answer, { ...review, status: "running" }]).length, 1);
});

test("work notes and revised drafts stay in the log while questions and errors remain visible", () => {
    const note = { ...answer, id: "note" };
    const draft = { ...answer, id: "draft", superseded: true };
    const blocks = chatBlocks([note, command, draft, review, answer, { kind: "turn" }, { kind: "user" }, { kind: "question" }, { kind: "error" }]);
    assert.deepEqual(blocks[0].items, [note, command, draft, review]);
    assert.deepEqual(blocks.map((b) => b.kind), ["tools", "assistant", "turn", "user", "question", "error"]);
});

function part(name, w, d, h) {
    const geometry = new THREE.BoxGeometry(w, d, h);
    geometry.translate(15, -8, 24);
    geometry.computeBoundingBox();
    return { name, geometry };
}
const latch = [part("plate", 104, 56, 24), part("bolt", 162, 60.35, 9.2), part("keeper", 19.3, 48.2, 22.8)];

function footprints(parts) {
    return parts.map((p) => p.geometry.boundingBox.clone().applyMatrix4(new THREE.Matrix4().makeRotationZ(p.rotation)).translate(p.offset));
}

test("latch fits a 220 mm bed at full scale, centered with 8 mm gaps", () => {
    const parts = layoutPrint(latch);
    assert.deepEqual(parts.map((p) => p.name), latch.map((p) => p.name));
    const boxes = footprints(parts);
    const bounds = new THREE.Box3();
    for (const [i, box] of boxes.entries()) {
        assert.equal(box.min.z, 0);
        assert.equal(parts[i].overflow, false);
        bounds.union(box);
        for (const other of boxes.slice(0, i)) assert.ok(!other.clone().expandByScalar(7.999).intersectsBox(box));
    }
    for (const axis of ["x", "y"]) {
        assert.ok(bounds.max[axis] <= 110);
        assert.ok(Math.abs(bounds.min[axis] + bounds.max[axis]) < 1e-6);
    }
});

test("print placement respects rectangular beds and reports overflow", () => {
    const canvas = { w: 100, d: 200, h: 150 };
    const [bolt] = layoutPrint([latch[1]], canvas);
    assert.equal(bolt.rotation, Math.PI / 2);
    assert.equal(bolt.overflow, false);
    assert.equal(layoutPrint([part("wide", 210, 140, 20)], canvas)[0].overflow, true);
    assert.equal(layoutPrint([part("tall", 20, 20, 151)], canvas)[0].overflow, true);
});

test("hiding even the last visible part keeps the plate and framing bounds fixed", () => {
    const viewer = Object.create(Viewer.prototype);
    viewer.scene = new THREE.Scene();
    viewer.canvas = { w: 220, d: 220, h: 250 };
    let frames = 0;
    viewer.frameAll = () => frames++;
    viewer.show(layoutPrint(latch));
    const grid = viewer.grid;
    const bounds = new THREE.Box3().setFromObject(viewer.group);
    for (const hidden of [new Set(["bolt"]), new Set(latch.map((p) => p.name)), new Set()]) {
        viewer.setHidden(hidden);
        for (const child of viewer.group.children) assert.equal(child.visible, !hidden.has(child.name));
        assert.equal(viewer.grid, grid);
        assert.ok(new THREE.Box3().setFromObject(viewer.group).equals(bounds));
    }
    assert.equal(frames, 1);
});

test("the live agent streams its final answer with no review step", async (t) => {
    const { Store } = await import("../src/main/store.js");
    const { runTurn } = await import("../src/main/agent.js");
    const fs = await import("node:fs");
    const root = fs.mkdtempSync("/tmp/panda-answer-");
    t.after(() => fs.rmSync(root, { recursive: true, force: true }));
    const store = new Store(root);
    const { id, dir } = store.create("Test");
    const responses = [
        { tool_calls: [{ id: "write", function: { name: "write_file", arguments: JSON.stringify({ path: "out/manifest.json", content: "[]" }) } }] },
        { content: "Final answer" },
    ];
    let calls = 0;
    t.mock.method(globalThis, "fetch", async () => {
        calls++;
        return new Response("data: " + JSON.stringify({ choices: [{ delta: responses.shift() }] }) + "\n");
    });
    let renders = 0;
    const events = [];
    await runTurn({
        store, projectId: id, text: "Make a part", model: "test", signal: new AbortController().signal,
        ctx: { dir, focus() {}, render: async () => (renders++, { text: "Test", buffer: Buffer.from("test") }) },
        emit: (event) => events.push(structuredClone(event)),
    });
    assert.equal(calls, 2);
    assert.equal(renders, 0);
    assert.equal(events.some((e) => e.kind === "delta"), true);
    const { timeline } = store.load(id);
    assert.deepEqual(timeline.map((item) => item.name || item.kind), ["user", "write_file", "assistant", "turn"]);
    assert.equal(timeline[2].text, "Final answer");
});

test("a completed reply folds its work and leaves the final message and checks in place", () => {
    const activity = [
        { kind: "thinking", id: "t", text: "Plan" },
        { kind: "assistant", id: "p", progress: true, text: "Checking" },
        { kind: "tool", id: "a", name: "render" },
    ];
    const answer = { kind: "assistant", id: "r", text: "Done" };
    const checks = { kind: "checks", id: "c" };
    const turn = { kind: "turn", id: "end", seconds: 143 };
    const [live, reply] = groupWork(chatBlocks([...activity, answer]));
    assert.equal(live.turn, undefined);
    assert.equal(reply, answer);
    const finished = groupWork(chatBlocks([...activity, answer, checks, turn]));
    assert.deepEqual(finished, [{ ...live, turn }, answer, checks]);
    assert.deepEqual(live.items.map(item => item.kind), ["thinking", "assistant", "tools"]);
    assert.deepEqual(groupWork([answer, turn]), [answer, turn]);
    for (const kind of ["error", "note", "question"]) {
        const end = { kind };
        const rows = groupWork(chatBlocks([...activity, end, turn]));
        assert.equal(rows[0].turn, undefined);
        assert.deepEqual(rows.slice(-2), [end, turn]);
    }
});

test("steering stays visible and work does not spill across turns", () => {
    const thought = { kind: "thinking", id: "t", text: "Plan" };
    const steer = { kind: "user", id: "s", steer: "delivered" };
    const progress = { kind: "assistant", id: "p", text: "First draft" };
    const answer = { kind: "assistant", id: "r", text: "Revised" };
    const turn = { kind: "turn", seconds: 0 };
    const next = { kind: "user", id: "u" };
    const rows = groupWork([thought, progress, steer, answer, turn, next, { ...thought, id: "t2" }]);
    assert.deepEqual(rows.map(row => row.kind), ["user", "work", "assistant", "user", "work"]);
    assert.equal(rows[0], steer);
    assert.deepEqual(rows[1].items, [thought, progress]);
    assert.equal(rows[1].turn, turn);
    assert.equal(rows[4].turn, undefined);
});
