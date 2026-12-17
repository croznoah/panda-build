import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import * as THREE from "three";
import { applyEdits, formatValue, parseBuild, narrowRanges, sweepBasis } from "../src/main/params.js";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { measureBetween } from "../src/renderer/lib/measure.js";
import { replyMismatches, planDeviation } from "../src/main/checks.js";
import { bomOf, bomCsv } from "../src/main/bom.js";
import { updateRevisions, identities, revLetter, prefixOf } from "../src/main/revisions.js";
import { jointPoses, explodePoses, clashAt, drivenValues } from "../src/renderer/lib/assembly.js";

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
    assert.equal(csv[1], "Printed,,,,Lid,1,50 x 40 x 3 mm,4.2,,");
    assert.equal(csv[3], 'Hardware,,,,"Magnet, note",1,,,,');
    fs.rmSync(dir, { recursive: true });
});

test("copies of a part count toward it and groups stay together", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "bom-"));
    fs.mkdirSync(path.join(dir, "out"));
    fs.writeFileSync(path.join(dir, "out/manifest.json"), JSON.stringify([
        { name: "foot_0", group: "Feet" }, { name: "plate", group: "Frame" }, { name: "foot_1", group: "Feet", instance_of: "foot_0" }, { name: "foot_2", group: "Feet", instance_of: "foot_0" }, { name: "peg", group: "Feet" },
    ]));
    const bom = bomOf(dir);
    assert.deepEqual(bom.printed.map((p) => [p.name, p.qty]), [["foot_0", 3], ["peg", 1], ["plate", 1]]);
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

test("revisions move on when a part's geometry changes and come back with it", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rev-"));
    fs.mkdirSync(path.join(dir, "out"));
    const write = (w) => fs.writeFileSync(path.join(dir, "out/manifest.json"), JSON.stringify([{ name: "base", size: [w, 40, 10], volume_cm3: w / 10 }, { name: "pin", size: [8, 8, 30], volume_cm3: 1.5 }, { name: "pin_2", size: [8, 8, 30], volume_cm3: 1.5, instance_of: "pin" }, { name: "wall", reference: true }]));
    write(60);
    updateRevisions(dir, "Pin Block", "1");
    assert.deepEqual(identities(dir), { base: { number: "PB-001", rev: "A" }, pin: { number: "PB-002", rev: "A" }, pin_2: { number: "PB-002", rev: "A" } });
    write(70);
    updateRevisions(dir, "Pin Block", "2");
    assert.equal(identities(dir).base.rev, "B");
    assert.equal(identities(dir).pin.rev, "A");
    write(60);
    updateRevisions(dir, "Pin Block", "3");
    assert.equal(identities(dir).base.rev, "A");
    write(80);
    updateRevisions(dir, "Pin Block", "4");
    assert.equal(identities(dir).base.rev, "C");
    assert.equal(revLetter(7), "H");
    assert.equal(revLetter(8), "J");
    assert.equal(revLetter(24), "AA");
    assert.equal(prefixOf("Two-Compartment Hinged Pill Box"), "TCHP");
    fs.rmSync(dir, { recursive: true });
});

test("a better volume measurement keeps the revision, a real change does not", () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rev-"));
    fs.mkdirSync(path.join(dir, "out"));
    const save = (part, version) => {
        fs.writeFileSync(path.join(dir, "out/manifest.json"), JSON.stringify([{ name: "leaf", size: [50, 40, 3], solids: 1, ...part }]));
        updateRevisions(dir, "Hinge", version);
        return identities(dir).leaf.rev;
    };
    assert.equal(save({ volume_cm3: 24.871 }, "1"), "A");
    assert.equal(save({ volume_cm3: 24.872, volume_was_cm3: 24.871 }, "2"), "A");
    assert.equal(save({ volume_cm3: 24.9, volume_was_cm3: 24.899 }, "3"), "B");
    assert.equal(save({ volume_cm3: 24.872, volume_was_cm3: 24.871 }, "4"), "A");
    fs.rmSync(dir, { recursive: true });
});

test("narrowing a range rounds inward and keeps the rest of the comment", () => {
    const text = "WALL = 2.4  # [mm] Wall thickness (1.2..4) design\nKN = 3  # [count] Knuckles (2..7)\n";
    const info = { params: [{ name: "WALL", line: 1, end_col: 11 }, { name: "KN", line: 2, end_col: 6, integer: true }] };
    const r = narrowRanges(text, info, [{ name: "WALL", lo: 1.6, hi: 2.625 }, { name: "KN", lo: 2.4, hi: 5.6 }]);
    assert.deepEqual(r.changed, ["WALL", "KN"]);
    assert.equal(r.text, "WALL = 2.4  # [mm] Wall thickness (1.6..2.62) design\nKN = 3  # [count] Knuckles (3..5)\n");
});

test("the sweep basis hashes the same files the same way as the Python side", () => {
    const python = fileURLToPath(new URL("../runtime/py/bin/python", import.meta.url));
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "basis-"));
    fs.mkdirSync(path.join(dir, "parts", "sub"), { recursive: true });
    fs.mkdirSync(path.join(dir, "parts", "__pycache__"));
    fs.writeFileSync(path.join(dir, "params.py"), "A = 1  # [mm] A (0..2)\n");
    fs.writeFileSync(path.join(dir, "model.py"), "import panda\n");
    fs.writeFileSync(path.join(dir, "parts", "box.py"), "def build(): pass\n");
    fs.writeFileSync(path.join(dir, "parts", "sub", "x.py"), "X = 1\n");
    fs.writeFileSync(path.join(dir, "parts", "__pycache__", "box.py"), "ignored\n");
    const before = sweepBasis(dir);
    if (fs.existsSync(python)) {
        const lib = fileURLToPath(new URL("../runtime/lib", import.meta.url));
        const py = execFileSync(python, ["-c", "import sweep; print(sweep.basis())"], { cwd: dir, env: { ...process.env, PYTHONPATH: lib } }).toString().trim().split("\n").pop();
        assert.equal(py, before);
    }
    fs.writeFileSync(path.join(dir, "parts", "box.py"), "def build(): return 1\n");
    assert.notEqual(sweepBasis(dir), before);
    fs.rmSync(dir, { recursive: true });
});

test("two clicked points give distance, parts and the gap between parallel faces", () => {
    const m = measureBetween({ point: [0, 0, 0], normal: [0, 0, 1] }, { point: [3, 4, 10], normal: [0, 0, -1] });
    assert.equal(+m.distance.toFixed(4), +Math.hypot(3, 4, 10).toFixed(4));
    assert.deepEqual([m.dx, m.dy, m.dz], [3, 4, 10]);
    assert.equal(m.gap, 10);
    assert.equal(m.angle, null);
    const a = measureBetween({ point: [0, 0, 0], normal: [1, 0, 0] }, { point: [5, 0, 0], normal: [0, 1, 0] });
    assert.equal(+a.angle.toFixed(3), 90);
});

test("a follower joint moves by its ratio of the leader's move", () => {
    const joints = [
        { name: "a", parent: "frame", child: "ga", kind: "revolute", origin: [0, 0, 0], axis: [0, 0, 1], range: [0, 360], rest: 0 },
        { name: "b", parent: "frame", child: "gb", kind: "revolute", origin: [30, 0, 0], axis: [0, 0, 1], range: [-720, 720], rest: 10, follows: "a", ratio: -2 },
    ];
    assert.deepEqual(drivenValues(joints, { a: 45, b: 999 }), { a: 45, b: 10 - 90 });
    const q = new THREE.Vector3(40, 0, 0).applyMatrix4(jointPoses(joints, { a: 45 }).get("gb"));
    // gb turns -90 degrees about (30, 0): (40, 0) goes to (30, -10).
    assert.deepEqual(q.toArray().map((v) => +v.toFixed(6) + 0), [30, -10, 0]);
});
