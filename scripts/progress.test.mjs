import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { Progress, stageOf, planParts, intentOf, changeOf, detailsOf } from "../src/main/progress.js";

test("stageOf maps tool calls to the method's stages", () => {
    assert.equal(stageOf("web_search", { query: "x" }), "research");
    assert.equal(stageOf("browser_open", {}), "research");
    assert.equal(stageOf("rectify", {}), "measure");
    assert.equal(stageOf("edit_file", { path: "notes.md" }), "plan");
    assert.equal(stageOf("plan_parts", {}), "plan");
    assert.equal(stageOf("write_file", { path: "model.py" }), "model");
    assert.equal(stageOf("edit_file", { path: "parts/lid.py" }), "model");
    assert.equal(stageOf("edit_file", { path: "params.py" }), "model");
    assert.equal(stageOf("edit_file", { path: "refs/parts/x.py.txt" }), null);
    assert.equal(stageOf("bash", { command: "python model.py" }), "model");
    assert.equal(stageOf("render", {}), "verify");
    assert.equal(stageOf("bash", { command: "ls out" }), null);
    assert.equal(stageOf("read_file", { path: "model.py" }), null);
});

test("planParts checks names and sizes", () => {
    const [p] = planParts([{ name: "arm", size: [80, 20, 30], center: [0, 40, 15] }]);
    assert.deepEqual(p, { name: "arm", label: "", size: [80, 20, 30], center: [0, 40, 15], reference: false });
    assert.deepEqual(planParts([{ name: "plate", size: [60, 4, 90] }])[0].center, [0, 0, 45]);
    assert.throws(() => planParts([]), /non-empty/);
    assert.throws(() => planParts([{ name: "a b", size: [1, 1, 1] }]), /panda\.export/);
    assert.throws(() => planParts([{ name: "a", size: [1, 0, 1] }]), /size/);
});

test("intentOf turns what Panda said into a caption", () => {
    assert.equal(intentOf("I’ll now add the captive nut slot. Then rebuild."), "Add the captive nut slot");
    assert.equal(intentOf("Let me fix the dovetail clearance"), "Fix the dovetail clearance");
    assert.equal(intentOf("Widening the cradle to 50 mm."), "Widening the cradle to 50 mm");
    assert.equal(intentOf("I'll fix the `back_plate` print pose so it prints **flat**."), "Fix the back_plate print pose so it prints flat");
    assert.equal(intentOf(""), "");
});

test("changeOf says what a rebuild changed", () => {
    const a = [{ name: "arm", size: [80, 20, 30] }];
    assert.equal(changeOf(null, a), "First build: Arm");
    assert.equal(changeOf(a, [{ name: "arm", size: [85, 20, 30] }]), "Arm now 85 × 20 × 30 mm");
    assert.equal(changeOf(a, [...a, { name: "plate", label: "Back plate", size: [60, 4, 90] }]), "Added Back plate");
    assert.equal(changeOf(a, a), "Same sizes, details changed");
    // With the runtime's report, a same-size build names the features it changed.
    const details = detailsOf({ since_last_run: { arm: { status: "changed", features: { boss_fillets: { moved: 2 } }, volume_cm3: 0.64 }, plate: { status: "unchanged" } } }, a);
    assert.equal(details[0].features[0].name, "boss fillets");
    assert.equal(details[1].status, "unchanged");
    assert.equal(changeOf(a, a, details), "Changed boss fillets on Arm");
    assert.equal(changeOf(a, a, detailsOf({ since_last_run: { arm: { status: "rebuilt, no geometry change" } } }, a)), "No geometry change");
    assert.equal(detailsOf(null, a), null);
});

test("Progress keeps one build per changed model and starts over each turn", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-progress-"));
    const sent = [];
    const progress = new Progress({ dir: () => dir }, (channel, payload) => sent.push(payload.progress));
    const write = (size) => {
        fs.mkdirSync(path.join(dir, "out"), { recursive: true });
        fs.writeFileSync(path.join(dir, "out/manifest.json"), JSON.stringify([{ name: "arm", size }]));
        fs.writeFileSync(path.join(dir, "out/arm.stl"), "solid " + size.join(","));
        fs.writeFileSync(path.join(dir, "out/requirements.json"), JSON.stringify([{ passed: true }, { passed: size[0] >= 80 }]));
    };
    progress.start("p");
    progress.stage("p", "bash", { command: "python -c 'check clearance'" });
    assert.equal(progress.get("p").stage, "research");
    progress.stage("p", "skill", {});
    progress.stage("p", "write_file", { path: "model.py" });
    progress.stage("p", "skill", {});
    assert.equal(progress.get("p").stage, "model");
    assert.deepEqual(progress.get("p").visited, ["research", "model"]);
    write([70, 20, 30]);
    assert.equal(progress.build("p", "First go").n, 1);
    assert.equal(progress.build("p", "Nothing changed"), null);
    write([85, 20, 30]);
    const second = progress.build("p", "Longer arm");
    assert.deepEqual(second.checks, { passed: 2, total: 2, failing: [] });
    assert.ok(fs.existsSync(path.join(dir, ".panda/builds/1/out/arm.stl")));
    assert.equal(fs.readFileSync(path.join(dir, ".panda/builds/1/out/arm.stl"), "utf8"), "solid 70,20,30");
    progress.plan("p", [{ name: "arm", size: [80, 20, 30], center: [0, 0, 15] }]);
    progress.start("p");
    const fresh = progress.get("p");
    assert.equal(fresh.builds.length, 0);
    assert.equal(fresh.plan, null);
    assert.ok(!fs.existsSync(path.join(dir, ".panda/builds")));
    // The next turn's first build is compared with the design as the turn found it.
    write([90, 20, 30]);
    assert.equal(progress.build("p", "Longer still").change, "Arm now 90 × 20 × 30 mm");
    assert.ok(sent.length > 3);
    fs.rmSync(dir, { recursive: true, force: true });
});
