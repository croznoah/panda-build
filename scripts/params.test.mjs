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

test("section headers group parameters; annotations give units, ranges and sources", async () => {
    const { parseParams, parseDerived } = await import("../src/main/params.js");
    const src = [
        "# --- Main body ---",
        "BODY_W = 40.0  # [mm, 20..80] body width (drawing)",
        "TILT_ANGLE = 8  # spout tilt (measured from ref 03)",
        "N_RIBS = 6  # rib count (est.)",
        "# === Threads ===",
        "PITCH = 5.0  # thread pitch (ISO 261)",
        "HALF_W = BODY_W / 2  # half width",
        "FLAGS = (1, 2)",
        "def build():",
        "    pass",
    ].join("\n");
    const p = parseParams(src);
    assert.deepEqual(p.map((x) => [x.name, x.group, x.unit, x.source]), [
        ["BODY_W", "Main body", "mm", "drawing"],
        ["TILT_ANGLE", "Main body", "°", "measured"],
        ["N_RIBS", "Main body", "", "estimated"],
        ["PITCH", "Threads", "mm", "standard"],
    ]);
    assert.equal(p[0].min, 20);
    assert.equal(p[0].max, 80);
    assert.equal(p[0].note, "body width");
    assert.equal(p[1].note, "spout tilt");
    assert.equal(p[2].estimated, true);
    assert.deepEqual(parseDerived(src).map((d) => [d.name, d.expr, d.group]), [["HALF_W", "BODY_W / 2", "Threads"]]);
});
