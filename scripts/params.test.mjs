import test from "node:test";
import assert from "node:assert/strict";
import { parseParams, applyParams } from "../src/main/params.js";

const src = [
    "from build123d import *",
    'ROD_D = 9.50             # rod diameter 0.375" (drawing)',
    "N_HOLES = 4",
    "TAIL_T = 5.08  # thickness",
    "lower = 3",
    "DERIVED = ROD_D * 2",
    "OFFSET = -2.5",
    "    INDENTED = 3",
    "ROD_D = 1  # a second assignment is ignored",
].join("\n");

test("top-level UPPER_CASE number literals are parameters", () => {
    const p = parseParams(src);
    assert.deepEqual(p.map((x) => x.name), ["ROD_D", "N_HOLES", "TAIL_T", "OFFSET"]);
    assert.equal(p[0].value, 9.5);
    assert.equal(p[0].comment, 'rod diameter 0.375" (drawing)');
    assert.equal(p[1].decimals, 0);
});

test("applying values keeps spacing, comments and number style", () => {
    const out = applyParams(src, { ROD_D: 10, N_HOLES: 6, OFFSET: -3, TAIL_T: 5.1 }).split("\n");
    assert.equal(out[1], 'ROD_D = 10.00             # rod diameter 0.375" (drawing)');
    assert.equal(out[2], "N_HOLES = 6");
    assert.equal(out[3], "TAIL_T = 5.1  # thickness");
    assert.equal(out[6], "OFFSET = -3.0");
    assert.equal(out[8], "ROD_D = 1  # a second assignment is ignored");
    assert.throws(() => applyParams(src, { DERIVED: 1 }), /Unknown parameter/);
});
