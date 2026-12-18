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

// Cylindrical faces of an exported part: radius and the point on the axis level
// with the face's centre (a hole split into halves gives the same point twice).
const cylinders = (dir, part) => py(dir, `
import json
from build123d import import_step, GeomType
s = import_step("out/step/${part}.step")
out = []
for f in s.faces():
    if f.geom_type == GeomType.CYLINDER:
        cyl = f.geom_adaptor().Cylinder()
        ax = cyl.Axis()
        p, d = ax.Location(), ax.Direction()
        c = f.center()
        t = (c.X - p.X()) * d.X() + (c.Y - p.Y()) * d.Y() + (c.Z - p.Z()) * d.Z()
        out.append({"r": round(cyl.Radius(), 2), "x": round(p.X() + t * d.X(), 1), "y": round(p.Y() + t * d.Y(), 1), "z": round(p.Z() + t * d.Z(), 1)})
print(json.dumps(out))`);

// Tags on an exported part's faces (panda.tag), from its feature map.
const tags = (dir, part) => Object.values(JSON.parse(fs.readFileSync(path.join(dir, `out/features/${part}.json`), "utf8")).tags || {});
const featuresChanged = (dir, part) => Object.keys(changes(dir)[part]?.features || {}).sort();
const near = (a, b, tol = 0.15) => Math.abs(a - b) <= tol;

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
    // ---- Gearbox: a 15-feature housing and a 6-feature cover sharing a bolt pattern.
    {
        name: "gb-centre-distance",
        fixture: "gearbox",
        prompt: "Increase the shaft centre distance to 70 mm.",
        check({ dir, changedParts }) {
            if (changedParts.join() !== "housing") return `parts changed: ${changedParts.join(", ") || "none"}`;
            const bores = [...new Set(cylinders(dir, "housing").filter((c) => near(c.r, 17.5)).map((c) => c.x))].sort((a, b) => a - b);
            if (bores.join() !== "-35,35") return `bores at x = ${bores.join(", ")}`;
            const bad = broken(dir);
            return bad.length ? `checks now failing: ${bad.join(", ")}` : true;
        },
    },
    {
        name: "gb-short-side-bolts",
        fixture: "gearbox",
        // The pattern is shared: both parts must change together and stay aligned.
        prompt: "Add a cover bolt in the middle of each short side of the flange.",
        check({ dir, changedParts }) {
            if (changedParts.sort().join() !== "cover,housing") return `parts changed: ${changedParts.join(", ") || "none"}`;
            const xy = (part, r) => [...new Set(cylinders(dir, part).filter((c) => near(c.r, r, 0.02)).map((c) => `${Math.round(c.x)},${Math.round(c.y)}`))].sort();
            const tapped = xy("housing", 1.65), clear = xy("cover", 2.25);
            if (tapped.length !== 10) return `${tapped.length} tapped holes in the housing, not 10`;
            if (tapped.join(" ") !== clear.join(" ")) return `cover holes ${clear.join(" ")} do not match housing ${tapped.join(" ")}`;
            if (!tapped.includes("75,0") || !tapped.includes("-75,0")) return `no holes at the short-side middles: ${tapped.join(" ")}`;
            const bad = broken(dir);
            return bad.length ? `checks now failing: ${bad.join(", ")}` : true;
        },
    },
    {
        name: "gb-boss-fillet",
        fixture: "gearbox",
        prompt: "Make this fillet 3 mm.",
        // On the fillet where the input shaft's boss meets the front wall.
        picks: [{ part: "housing", point: [-53.586, -45.586, 45], tol: 0.05 }],
        check({ dir, changedParts }) {
            if (changedParts.join() !== "housing") return `parts changed: ${changedParts.join(", ") || "none"}`;
            const feats = featuresChanged(dir, "housing");
            if (feats.join() !== "boss_fillets") return `features changed: ${feats.join(", ") || "none"}`;
            if (!radii(dir, "housing").includes(3)) return "no 3 mm round on the housing";
            return true;
        },
    },
    {
        name: "gb-one-foot-hole",
        fixture: "gearbox",
        // A tagged hole inside a pattern: only this one may change.
        prompt: "Make just this hole 11 mm. Leave the other foot holes as they are.",
        picks: [{ part: "housing", point: [35.5, -55, 4], tol: 0.05 }],
        check({ dir, changedParts }) {
            if (changedParts.join() !== "housing") return `parts changed: ${changedParts.join(", ") || "none"}`;
            const feet = cylinders(dir, "housing").filter((c) => c.z < 8 && Math.abs(c.y) > 50);
            const big = feet.filter((c) => near(c.r, 5.5, 0.02)), small = feet.filter((c) => near(c.r, 4.5, 0.02));
            if (big.length !== 1 || !near(big[0].x, 40, 1) || !near(big[0].y, -55, 1)) return `11 mm holes: ${JSON.stringify(big)}`;
            if (small.length !== 3) return `${small.length} foot holes left at 9 mm, not 3`;
            const feats = featuresChanged(dir, "housing");
            if (feats.join() !== "foot_holes") return `features changed: ${feats.join(", ") || "none"}`;
            return true;
        },
    },
    {
        name: "gb-thicker-walls",
        fixture: "gearbox",
        // Spans parts through an interface: the cover lip has to follow the cavity.
        prompt: "Make the walls 5 mm thick.",
        check({ dir, changedParts }) {
            if (changedParts.sort().join() !== "cover,housing") return `parts changed: ${changedParts.join(", ") || "none"}`;
            const lip = xWalls(dir, "cover", 60, 70);
            if (lip.join() !== "64.7") return `cover lip side at x = ${lip.join(", ")}, not 64.7`;
            const bad = broken(dir);
            return bad.length ? `checks now failing: ${bad.join(", ")}` : true;
        },
    },
    {
        name: "gb-drain-to-back",
        fixture: "gearbox",
        prompt: "Move the drain plug to the back wall.",
        check({ dir, changedParts }) {
            if (changedParts.join() !== "housing") return `parts changed: ${changedParts.join(", ") || "none"}`;
            const drain = cylinders(dir, "housing").filter((c) => near(c.r, 5, 0.02) || near(c.r, 8, 0.02));
            if (!drain.length || drain.some((c) => c.y < 0)) return `drain faces at y = ${drain.map((c) => c.y).join(", ")}`;
            const feats = featuresChanged(dir, "housing");
            if (!only(feats, ["drain_boss", "drain_hole"])) return `features changed: ${feats.join(", ")}`;
            const bad = broken(dir);
            return bad.length ? `checks now failing: ${bad.join(", ")}` : true;
        },
    },
    {
        name: "gb-four-ribs",
        fixture: "gearbox",
        prompt: "Put four ribs on each end wall instead of three.",
        check({ dir, changedParts }) {
            if (changedParts.join() !== "housing") return `parts changed: ${changedParts.join(", ") || "none"}`;
            // Each rib shows two side faces facing ±Y beyond the end walls.
            const sides = py(dir, `
import json
from build123d import import_step, GeomType
s = import_step("out/step/housing.step")
print(json.dumps(sum(1 for f in s.faces() if f.geom_type == GeomType.PLANE and abs(f.normal_at().Y) > 0.99 and abs(f.center().X) > 71 and 10 < f.center().Z < 70)))`);
            if (sides !== 16) return `${sides / 2} ribs, not 8`;
            const feats = featuresChanged(dir, "housing");
            if (feats.join() !== "end_ribs") return `features changed: ${feats.join(", ") || "none"}`;
            return true;
        },
    },
    {
        name: "horn-round-edges",
        fixture: "horntrigger",
        // A real request on a real part: the 2026-12-17 run took 362 s. A filleted
        // compliant lever is slow to build and measure, unlike the small fixtures.
        prompt: "Round all of the sharp edges",
        check({ dir, changedParts }) {
            if (!only(changedParts, ["horn_trigger", "spacer"]) || !changedParts.includes("horn_trigger")) return `parts changed: ${changedParts.join(", ") || "none"}`;
            // Before: 169 sharp edges on the body. Screw and nut seats may stay sharp.
            const sharp = py(dir, `
import json, panda
from build123d import import_step
print(json.dumps({p: len(panda.sharp_edges(import_step(f"out/step/{p}.step"))) for p in ("horn_trigger", "spacer")}))`);
            if (sharp.horn_trigger > 40 || sharp.spacer > 4) return `sharp edges left: ${sharp.horn_trigger} on the body, ${sharp.spacer} on the spacer`;
            const bad = broken(dir);
            return bad.length ? `checks now failing: ${bad.join(", ")}` : true;
        },
    },
];
