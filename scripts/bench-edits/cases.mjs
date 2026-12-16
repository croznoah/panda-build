// Small-edit cases for scripts/bench-edits.mjs. Each check gets the case folder
// after the agent's turn (rebuilt) and returns true or a short reason it failed.
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";

const PY = path.resolve("runtime/py/bin/python");

// Run Python in the case folder and parse its last line as JSON.
function py(dir, code) {
    const r = spawnSync(PY, ["-W", "ignore", "-c", code], { cwd: dir, encoding: "utf8", env: { ...process.env, PYTHONPATH: path.resolve("runtime/lib") } });
    if (r.status) throw Error(r.stderr.slice(-400));
    return JSON.parse(r.stdout.trim().split("\n").at(-1));
}

// Radii (mm) of the round faces of an exported part above a height.
const radii = (dir, part, zmin = -1e9) => py(dir, `
import json
from build123d import import_step, GeomType
s = import_step("out/step/${part}.step")
out = []
for f in s.faces():
    if f.center().Z < ${zmin}: continue
    a = f.geom_adaptor()
    if f.geom_type == GeomType.CYLINDER: out.append(round(a.Cylinder().Radius(), 2))
    elif f.geom_type == GeomType.TORUS: out.append(round(a.Torus().MinorRadius(), 2))
print(json.dumps(sorted(set(out))))`);

// What the last build changed against the design before the request (the
// harness's scoring build runs after the turn, so "since_request" covers the turn).
const changes = (dir) => {
    const c = JSON.parse(fs.readFileSync(path.join(dir, "out/changes.json"), "utf8"));
    return c.since_request || c.since_last_run || c;
};
const only = (list, allowed) => list.every((x) => allowed.includes(x));

// X centres of planar faces facing ±X on an exported part, between two x values.
const xWalls = (dir, part, lo, hi) => py(dir, `
import json
from build123d import import_step, GeomType
s = import_step("out/step/${part}.step")
xs = sorted({round(f.center().X, 2) for f in s.faces() if f.geom_type == GeomType.PLANE and abs(f.normal_at().X) > 0.99 and ${lo} < f.center().X < ${hi}})
print(json.dumps(xs))`);

// Checks that passed before the request and fail now.
const broken = (dir) => (JSON.parse(fs.readFileSync(path.join(dir, "out/changes.json"), "utf8")).checks_since_request || [])
    .filter((c) => c.passed_before === true && c.passed === false)
    .map((c) => c.name);

export const CASES = [
    {
        name: "hinge-lip",
        fixture: "hinge",
        prompt: "Make the lid's locating lip 1 mm deeper.",
        check({ changedParts, changedFiles, parts0, parts1 }) {
            if (changedParts.join() !== "lid") return `parts changed: ${changedParts.join(", ") || "none"}`;
            const dz = parts1.lid.size[2] - parts0.lid.size[2];
            if (Math.abs(dz - 1) > 0.05) return `lid height changed by ${dz.toFixed(2)} mm, not 1`;
            if (!only(changedFiles, ["params.py", "parts/lid.py", "notes.md", "model.py"])) return `files: ${changedFiles.join(", ")}`;
            return true;
        },
    },
    {
        name: "bracket-seam",
        fixture: "bracket",
        prompt: "Make this rounding 2.5 mm.",
        // A point on the fillet where the boss meets the plate.
        picks: [{ part: "bracket", point: [8.44, 1, 8.44], tol: 0.05 }],
        check({ dir, changedParts, changedFiles }) {
            if (changedParts.sort().join() !== "bracket,bracket_2") return `parts changed: ${changedParts.join(", ") || "none"}`;
            const feats = Object.keys(changes(dir).bracket?.features || {});
            if (feats.join() !== "seam") return `features changed: ${feats.join(", ")}`;
            if (!radii(dir, "bracket").includes(2.5)) return `no 2.5 mm round on the bracket`;
            if (!only(changedFiles, ["params.py", "parts/bracket.py", "notes.md"])) return `files: ${changedFiles.join(", ")}`;
            return true;
        },
    },
    {
        name: "hinge-top-fillet",
        fixture: "hinge",
        prompt: "This edge rounding came out tiny. Make it 1 mm.",
        // A point on the rounded top edge of the lid, right side.
        picks: [{ part: "lid", point: [39.79, 0, 34.92], tol: 0.02 }],
        check({ dir, changedParts, files1 }) {
            if (changedParts.join() !== "lid") return `parts changed: ${changedParts.join(", ") || "none"}`;
            const top = radii(dir, "lid", 33);
            if (!top.some((r) => Math.abs(r - 1) <= 0.05)) return `no 1 mm round at the lid top (found ${top.join(", ")})`;
            if (!/@panda\.feature/.test(files1["parts/lid.py"] || "")) return "lid.py was not split into features";
            return true;
        },
    },
    {
        name: "bracket-slot",
        fixture: "bracket",
        // No parameter places the slot: Panda has to edit the slot feature (or add one).
        prompt: "Move the slot 5 mm closer to the boss.",
        check({ dir, changedParts, changedFiles }) {
            if (changedParts.sort().join() !== "bracket,bracket_2") return `parts changed: ${changedParts.join(", ") || "none"}`;
            const feats = Object.keys(changes(dir).bracket?.features || {});
            if (feats.join() !== "slot") return `features changed: ${feats.join(", ") || "none"}`;
            const walls = xWalls(dir, "bracket", 5, 29);
            if (walls.join() !== "14,20") return `slot walls at x = ${walls.join(", ")}, not 14 and 20`;
            if (!only(changedFiles, ["params.py", "parts/bracket.py", "notes.md"])) return `files: ${changedFiles.join(", ")}`;
            return true;
        },
    },
    {
        name: "hinge-wider",
        fixture: "hinge",
        // Spans parts: the lid has to follow the box and every fit check has to hold.
        prompt: "Make the box 10 mm wider.",
        check({ dir, changedParts, parts0, parts1 }) {
            if (changedParts.sort().join() !== "box,lid") return `parts changed: ${changedParts.join(", ") || "none"}`;
            for (const p of ["box", "lid"]) {
                const dx = parts1[p].size[0] - parts0[p].size[0];
                if (Math.abs(dx - 10) > 0.1) return `${p} width changed by ${dx.toFixed(2)} mm, not 10`;
            }
            const bad = broken(dir);
            if (bad.length) return `checks now failing: ${bad.join(", ")}`;
            return true;
        },
    },
];
