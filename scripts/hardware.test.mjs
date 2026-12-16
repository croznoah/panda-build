import test from "node:test";
import assert from "node:assert/strict";
import { hardwareRows } from "../src/hardware.js";
import { hardwareModel } from "../src/renderer/lib/hardware-preview.js";

test("legacy hardware is grouped by specification, retaining placements", () => {
    const rows = hardwareRows([
        null,
        {},
        { name: "unused", qty: 0 },
        { name: "Nut", spec: "M3", qty: 2, parts: ["plate"] },
        {
            name: "Nut",
            spec: "M3",
            parts: ["arm"],
            points: [
                [1, 2, 3],
                [null, 0, 1],
            ],
        },
        { name: "Nut", spec: "M4" },
    ]);
    assert.equal(rows.length, 2);
    assert.equal(rows[0].qty, 3);
    assert.deepEqual(rows[0].parts, ["plate", "arm"]);
    assert.deepEqual(rows[0].points, [[1, 2, 3]]);
    assert.notEqual(rows[0].key, rows[1].key);
});

test("common legacy parts render finite meshes and unrecognised parts have a fallback", () => {
    for (const name of [
        "M4 x 16 countersunk screw",
        "M3 socket screw",
        "M3 nut",
        "M3 washer",
        "608 bearing",
        "Heat-set insert",
        "Disc magnet",
    ]) {
        const model = hardwareModel(hardwareRows([{ name }])[0]);
        assert.ok(model.children.length);
        for (const mesh of model.children) assert.ok(mesh.geometry.attributes.position.array.every(Number.isFinite));
    }
    assert.equal(hardwareModel(hardwareRows([{ name: "Custom hinge" }])[0]), null);
    // The spec describes how it mounts, not what it is.
    assert.equal(hardwareModel(hardwareRows([{ name: "Stepper motor", spec: "4× M3 x 8 socket screws on 31 mm square" }])[0]), null);
});

import { spawnSync } from "node:child_process";
import { Box3 } from "three";

test("every catalog family produces a finite preview from its ID without name matching", () => {
    const py = spawnSync(
        "python3",
        [
            "-B",
            "-c",
            `
import catalog, json
print(json.dumps([catalog.get(k+"."+v[2]) for k,v in catalog.FAMILIES.items()] + [catalog.get(k) for k in catalog.PRESETS]))
`,
        ],
        { cwd: "runtime/lib", encoding: "utf8" },
    );
    assert.equal(py.status, 0, py.stderr);
    const entries = JSON.parse(py.stdout);
    assert.ok(entries.length >= 88);
    for (const entry of entries) {
        const [row] = hardwareRows([{ ...entry, name: "Component", spec: "Size" }]);
        const model = hardwareModel(row);
        assert.ok(model?.children.length, row.catalog_id);
        model.updateMatrixWorld();
        const box = new Box3().setFromObject(model);
        assert.ok(!box.isEmpty() && [...box.min, ...box.max].every(Number.isFinite), row.catalog_id);
    }
});
