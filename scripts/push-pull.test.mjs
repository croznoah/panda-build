import test from "node:test";
import assert from "node:assert/strict";
import { facePlane, faceLinks, dragTarget, planeKey, usableLinks } from "../src/renderer/lib/push-pull.js";

const box = { min: { x: -30, y: -20, z: 0 }, max: { x: 30, y: 20, z: 5 } };
const plate = { name: "plate", info: { face_params: { "+z": ["THICKNESS", 1] } } };
const width = { name: "WIDTH", value: 60, unit: "mm", editable: true, min: 40, max: 100 };
const link = { name: "WIDTH", rate: 0.5, expected: [-30, 30] };
const info = {
    params: [width, { name: "THICKNESS", value: 5, unit: "mm", editable: true }],
    faceLinks: { plate: { "+x": [link] } },
};
const side = { part: "plate", local: [30, 2, 2], normal: [1, 0, 0] };

test("the same plane reuses a search, other parts and planes do not", () => {
    assert.equal(planeKey(side), planeKey({ ...side, local: [30, 8, 1] }));
    assert.equal(planeKey(side, 2), planeKey({ ...side, local: [32, 8, 1] }));
    assert.notEqual(planeKey(side), planeKey({ ...side, part: "other" }));
    assert.notEqual(planeKey(side), planeKey({ ...side, normal: [-1, 0, 0] }));
});

test("only exterior planes with matching geometry get sweep links", () => {
    const face = facePlane(side, box);
    assert.deepEqual(faceLinks(plate, face, info), [link]);
    assert.deepEqual(faceLinks(plate, { ...face, min: -28 }, info), []);
    assert.deepEqual(faceLinks(plate, facePlane({ ...side, local: [20, 0, 0] }, box), info), []);
    assert.deepEqual(faceLinks({ ...plate, reference: true }, face, info), []);
    const top = facePlane({ ...side, normal: [0, 0, 1], local: [0, 0, 5] }, box);
    assert.deepEqual(faceLinks(plate, top, info), [{ name: "THICKNESS", rate: 1 }]);
    assert.deepEqual(usableLinks([{ ...link, rate: 0 }, { ...link, name: "MISSING" }], info), []);
    for (const p of [{ ...width, editable: false }, { ...width, unit: "°" }]) {
        assert.deepEqual(usableLinks([link], { params: [p] }), []);
    }
});

test("snapping preserves off-grid values and previews the actual bounded movement", () => {
    const target = (mm, fine = false, p = width) => dragTarget({ candidates: [link], pick: 0, mm, fine }, { params: [p] });
    assert.equal(target(0, false, { ...width, value: 60.32 }).value, 60.32);
    assert.equal(target(0.02).value, 60);
    assert.equal(target(0.02, true).value, 60.04);
    assert.equal(target(2).value, 64);
    assert.equal(target(-200).mm, -10);
    assert.equal(target(200).limited, true);
    assert.equal(target(200).value, 100);
    assert.equal(target(0.3, true, { ...width, integer: true }).value, 61);
});
