import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import * as THREE from "three";
import { applyEdits, formatValue, parseBuild } from "../src/main/params.js";
import { replyMismatches, planDeviation } from "../src/main/checks.js";
import { bomOf, bomCsv } from "../src/main/bom.js";
import { jointPoses, explodePoses, clashAt } from "../src/renderer/lib/assembly.js";

const SOURCE = `# == Plate ==
PLATE_T = 4.0  # [mm] Plate thickness (2..8)
HOLES = 4  # [count] Screw holes
PLATE_W = PLATE_T * 10
`;
const INFO = {
    file: "params.py",
    params: [
        { name: "PLATE_T", value: 4.0, integer: false, editable: true, line: 2, col: 10, end_col: 13, label: "Plate thickness", unit: "mm" },
        { name: "HOLES", value: 4, integer: true, editable: true, line: 3, col: 8, end_col: 9, label: "Screw holes", unit: "" },
        { name: "PLATE_W", value: 40.0, integer: false, editable: false, line: 4, col: 10, end_col: 22, label: "Plate w", unit: "mm" },
    ],
};

test("edits replace only the literal and keep comments", () => {
    const { text, changes } = applyEdits(SOURCE, INFO, [{ name: "PLATE_T", value: 5.5 }, { name: "HOLES", value: 6.4 }]);
    assert.match(text, /^PLATE_T = 5\.5  # \[mm\] Plate thickness \(2\.\.8\)$/m);
    assert.match(text, /^HOLES = 6  # \[count\]/m);
    assert.deepEqual(changes.map((c) => [c.name, c.to]), [["PLATE_T", 5.5], ["HOLES", 6]]);
});

test("derived values and stale positions are refused", () => {
    assert.throws(() => applyEdits(SOURCE, INFO, [{ name: "PLATE_W", value: 50 }]), /worked out/);
    assert.throws(() => applyEdits(SOURCE.replace("4.0", "4.5"), INFO, [{ name: "PLATE_T", value: 6 }]), /changed/);
});

test("floats keep a decimal point", () => {
    assert.equal(formatValue(5, false), "5.0");
    assert.equal(formatValue(0.30000000000000004, false), "0.3");
    assert.equal(formatValue(7.6, true), "8");
});

test("build output is summarised", () => {
    const out = "[part] arm: built in 1.2 s\n[part] base: cached\n[warning] fillet 3 mm could not apply\n[requirement] FAIL Thinnest wall, arm: 1.1 mm (>= 1.6 mm)\n";
    const r = parseBuild(out, 0);
    assert.deepEqual(r.rebuilt, ["arm"]);
    assert.deepEqual(r.cached, ["base"]);
    assert.equal(r.requirements[0].passed, false);
    const bad = parseBuild('Traceback (most recent call last):\n  File "/work/parts/arm.py", line 12, in build\nValueError: bad radius\n', 1);
    assert.match(bad.error, /ValueError: bad radius \(parts\/arm\.py, line 12\)/);
});

test("replies that contradict the checks are caught, rounding is not", () => {
    const reqs = [
        { name: "Thinnest wall, lid", value: 1.24, unit: "mm", op: ">=", target: 1.6, passed: false },
        { name: "Fits printer bed X", value: 180, unit: "mm", op: "<=", target: 220, passed: true },
    ];
    assert.equal(replyMismatches("Thinnest wall, lid: 1.2 mm. Fits printer bed X at 180 mm.", reqs).length, 0);
    const wrong = replyMismatches("All checks pass. Thinnest wall, lid is 1.8 mm.", reqs);
    assert.deepEqual(wrong.map((w) => w.kind).sort(), ["claim", "value"]);
});

test("parts far from the plan are named", () => {
    const plan = { parts: [{ name: "arm", size: [80, 20, 10] }, { name: "base", size: [60, 60, 5] }] };
    const notes = planDeviation(plan, [{ name: "arm", size: [140, 20, 10] }, { name: "base", size: [62, 61, 5] }]);
    assert.equal(notes.length, 1);
    assert.match(notes[0], /^arm came out 140 x 20 x 10 mm.*\(X differs\)/);
});

test("bill of materials merges hardware and writes CSV", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "bom-"));
    fs.mkdirSync(path.join(dir, "out"));
    fs.writeFileSync(path.join(dir, "out/manifest.json"), JSON.stringify([{ name: "lid", size: [50, 40, 3], volume_cm3: 4.2 }, { name: "bottle", reference: true }]));
    fs.writeFileSync(path.join(dir, "out/assembly.json"), JSON.stringify({ hardware: [{ name: "M3 screw", qty: 2, spec: "M3x8" }, { name: "M3 screw", qty: 2, spec: "M3x8" }, { name: "Magnet, note", qty: 1 }] }));
    const bom = bomOf(dir);
    assert.deepEqual(bom.printed.map((p) => p.name), ["lid"]);
    assert.equal(bom.hardware[0].qty, 4);
    const csv = bomCsv(bom).split("\n");
    assert.equal(csv[1], "Printed,Lid,1,50 x 40 x 3 mm,4.2,,");
    assert.equal(csv[3], 'Hardware,"Magnet, note",1,,,,');
    fs.rmSync(dir, { recursive: true });
});

test("joint chains pose children with their parents", () => {
    const joints = [
        { name: "hinge", parent: "base", child: "lid", kind: "revolute", origin: [0, 0, 10], axis: [1, 0, 0], range: [0, 90], rest: 0 },
        { name: "slide", parent: "lid", child: "latch", kind: "slider", origin: [0, 0, 0], axis: [0, 1, 0], range: [0, 5], rest: 0 },
    ];
    const poses = jointPoses(joints, { hinge: 90, slide: 5 });
    const p = new THREE.Vector3(0, 10, 10).applyMatrix4(poses.get("lid"));
    assert.deepEqual(p.toArray().map((v) => +v.toFixed(6)), [0, 0, 20]);
    // The latch slides 5 mm along +Y in the lid's frame, then turns with it: +Z.
    const q = new THREE.Vector3(0, 0, 10).applyMatrix4(poses.get("latch"));
    assert.deepEqual(q.toArray().map((v) => +v.toFixed(6)), [0, 0, 15]);
    assert.equal(jointPoses(joints, {}).size, 0);
    assert.equal(clashAt({ clashes: [{ from: 60, to: 90 }] }, 75).from, 60);
    const ex = explodePoses([{ name: "a", box: new THREE.Box3(new THREE.Vector3(-10, -1, -1), new THREE.Vector3(-8, 1, 1)) }, { name: "b", box: new THREE.Box3(new THREE.Vector3(8, -1, -1), new THREE.Vector3(10, 1, 1)) }], 1);
    assert.ok(new THREE.Vector3().applyMatrix4(ex.get("a")).x < 0 && new THREE.Vector3().applyMatrix4(ex.get("b")).x > 0);
    // A stack: the bottom part stays on the bed, the top one lifts.
    const stack = explodePoses([{ name: "base", box: new THREE.Box3(new THREE.Vector3(-5, -5, 0), new THREE.Vector3(5, 5, 10)) }, { name: "lid", box: new THREE.Box3(new THREE.Vector3(-5, -5, 10), new THREE.Vector3(5, 5, 12)) }], 1);
    assert.equal(stack.has("base"), false);
    assert.ok(new THREE.Vector3().applyMatrix4(stack.get("lid")).z > 0);
});
