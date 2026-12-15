import test from "node:test";
import assert from "node:assert/strict";
import { summarize, turnsOf, kindOf, simVerdict } from "../src/main/versions.js";

test("summarize takes the first sentence and drops markdown", () => {
    assert.equal(
        summarize("I have upgraded both screw-on thread interfaces for stronger engagement and verified motion:\n\n- **Spout**: 2.5 turns"),
        "Upgraded both screw-on thread interfaces for stronger engagement and verified motion",
    );
    assert.equal(summarize("I've made the **bracket** 2.5 mm thicker. It now holds 40 N."), "Made the bracket 2.5 mm thicker.");
    assert.equal(summarize("### Parts\n\nThe hook is done and printable."), "The hook is done and printable.");
    assert.equal(summarize(""), "");
    assert.ok(summarize("word ".repeat(80)).length <= 181);
});

test("turnsOf pairs each message with the reply that ended its turn", () => {
    const turns = turnsOf([
        { id: "u1", kind: "user", text: "make a hook", time: 10 },
        { id: "a0", kind: "assistant", text: "Looking at it" },
        { id: "t", kind: "tool" },
        { id: "s1", kind: "user", text: "make it bigger", steer: "delivered", time: 12 },
        { id: "a1", kind: "assistant", text: "Done: a big hook." },
        { id: "x", kind: "turn" },
        { id: "u2", kind: "user", text: "thanks", time: 20 },
    ]);
    assert.deepEqual(turns, [
        { userId: "u1", text: "make a hook", time: 10, reply: "Done: a big hook." },
        { userId: "u2", text: "thanks", time: 20, reply: "" },
    ]);
});

test("kindOf recognises restores and copies saved before kinds existed", () => {
    assert.equal(kindOf({ label: "Before restoring an earlier version" }), "before-restore");
    assert.equal(kindOf({ label: "Restored version from Dec 14, 2:01 PM" }), "restore");
    assert.equal(kindOf({ label: "Copied from Hook" }), "copy");
    assert.equal(kindOf({ label: "make the hook thicker" }), "turn");
    assert.equal(kindOf({ label: "x", kind: "restore" }), "restore");
});

test("simVerdict judges a study like the Simulation tab", () => {
    const study = { type: "Static", title: "Push", part: "bar" };
    assert.equal(simVerdict({ id: "1", study, metrics: { "Min strength ratio": 0.14 } }).level, "bad");
    assert.equal(simVerdict({ id: "1", study, metrics: { "Min strength ratio": 2.3 } }).text, "Holds · 2.3× margin");
    assert.equal(simVerdict({ id: "1", study, metrics: { "Min strength ratio": 0.2, "Ratio away from supports": 1.2 }, checks: {} }).level, "fair");
    assert.equal(simVerdict({ id: "1", study: { type: "PrintWarp" }, metrics: { "Bottom warp mm": 0.05 } }).level, "good");
    assert.equal(simVerdict({ id: "1", study: { type: "Modal" }, metrics: {} }).text, "Results saved");
    assert.equal(simVerdict(null), null);
});
