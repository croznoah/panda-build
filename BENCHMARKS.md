# Panda Build cost tests · December 14, 2026

Eight saved initial designs averaged $1.282 across 190 builder calls. The later cap thread edit was excluded. Older timelines lacked model IDs and completion counts. New turns record the preset, builder, reviewer, effort, completion tokens and review cost. Review cost is included in the turn total. (2026-12-14: the independent reviewer was removed. The agent now checks its own work with the recreate skill and the compare overlay, so the review figures below are historical.)

## Complete runs

| Task | Pipeline | Cost | Builder calls | Time | Result |
| --- | --- | ---: | ---: | ---: | --- |
| GoPro Technic mount, saved | Reported Neon | $0.8764 | 13 | 422 s | 3-hole base |
| Same prompt | Neon medium | $0.4931 | 7 | 272 s | 7-hole base, passed review |
| Same prompt | Sol medium | $0.1900 | 19 | 144 s | 3-hole base, passed review |
| Hook from supplied dimensions | Sol + Neon review | $0.0780 | 7 | 72 s | 50.3 × 11.2 × 100.5 mm, passed review |
| Plate with centered hole | Sol medium | $0.0166 | 5 | 14 s | Passed review |

The mount prompt was “I want you to build a gopro mount lego technic piece”. Both new mounts were single watertight solids, with reported zero interference against their modeled camera tabs. Sol used a narrower base and recommended localized print support. A separate Neon check of the Sol result using the saved review render accepted it for an additional $0.0411. The hybrid experiment used Neon for independent review. The app now uses Sol for both roles.

One sample per configuration. Research, design choices and provider caching vary. No physical fit or load tests were run. The 44% saving on the Neon mount is a single observation. The old trimming threshold was never reached on that particular task.

## Context and batching

The agent can batch independent checks and send edits, execution and renders together. An unsuccessful edit or model run blocks dependent actions within that batch. The prompt still calls for comparisons and independent review. Normal builds keep previous requests intact. Large contexts above 96k reported prompt tokens can be compacted after 24 additional history entries. Prior turns are eligible for compaction at the next prompt.

In a live Neon replay of the 4-inch hook, the request before the trimming boundary warmed the cache. The next request with the previous trimming logic cost $0.1099 with 3,569 cached tokens. Keeping the earlier tool outputs intact cost $0.0172 with 63,567 cached tokens. Both probes used a 64-token response limit. This measures input reuse at one boundary.

## Modeling from the same saved notes

Each trial used the same notes for that part and a fresh offline CAD sandbox. The model generated a Python script and could retry once after a failed build if spend was still below $0.25. Costs include retries. Percentages are mesh intersection volume divided by union volume against the saved STL in the same coordinate frame. Small differences in a screw seat or a bore can matter even with high overlap.

| Model | Hook cost / overlap | Mount cost / overlap |
| --- | --- | --- |
| Sol medium | $0.0342 / 97.89% | $0.0266 / 97.65% |
| Opus medium | $0.1377 / 97.83% | $0.1083 / 97.79% |
| Neon low | $0.2171 / 97.59% after retry | $0.1451 / 97.88% |
| Neon medium | $0.4313 / 97.90% after retry | $0.2504 / truncated at 16k tokens |

This single-script task omits research, tool-driven iteration and review. Neon medium succeeded on the full mount with tools. The results do not establish model equivalence.

## Edit speed on a real filleted part · December 18, 2026

"Round all of the sharp edges" on the horn trigger (a filleted compliant lever, case `horn-round-edges`, fixture saved from the design just before the request). Mistral 5 Flash, medium. In the app on December 17 it took 362 s; replayed, about 300 s of that was Panda's Python. Each `model.py` run measured the same part's volume about a dozen times at 1–3 s each, and the model checked its work with scripts comparing every edge with every face (7–12 s a pass).

After keeping volumes by B-rep (`exact_volume.py`) and adding `panda.sharp_edges`:

| Run | Result | Cost | Time | Model | Tools | Steps |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | pass | $0.025 | 331 s | 89 s | 236 s | 28 |
| 2 | pass | $0.007 | 118 s | 25 s | 86 s | 9 |
| 3 | pass | $0.007 | 120 s | 27 s | 85 s | 13 |
| 4 | pass | $0.005 | 86 s | 22 s | 58 s | 7 |

Run 1 wandered (timing fillet trials, many renders). On the six small-edit cases the same day turns took 7–17 s, about half model and half tools, so the slow turns come from heavy geometry and extra checking, not per-step overhead. Renders here use scripts/bench-render.py and run slower than the app's (about 0.5 s). Turns now record `model_ms` and `tool_ms`, and each tool call its `ms`.

## Small edits to existing designs · December 16, 2026

Real agent turns on saved designs built from named features (`node scripts/bench-edits.mjs`). Each case asks for one change, sometimes with a click on the model, and checks the geometry afterwards: the right size or position, only the expected parts and features changed (from the face-level change report), and no check that passed before now fails. Neon medium (first written up as Sol by mistake; the saved results say `google/gemini-4-neon`).

| Case | Design | Result | Cost | Time |
| --- | --- | --- | ---: | ---: |
| Lid lip 1 mm deeper | Hinged box | pass | $0.112 | 50 s |
| Seam fillet to 2.5 mm (clicked) | Bracket | pass | $0.058 | 19 s |
| Tiny lid top fillet to 1 mm (clicked; lid had no features) | Hinged box | pass | $0.272 | 105 s |
| Slot 5 mm closer to the boss (no parameter for it) | Bracket | pass | $0.083 | 58 s |
| Box 10 mm wider, lid follows | Hinged box | pass | $0.087 | 38 s |
| Shaft centre distance to 70 mm | Gearbox | pass ×2 | $0.192, $0.111 | 86 s, 54 s |
| Bolt in the middle of each short flange side (shared pattern) | Gearbox | pass ×2 | $0.233, $0.248 | 120 s, 135 s |
| Boss fillet to 3 mm (clicked) | Gearbox | pass ×2 | $0.065, $0.064 | 32 s, 28 s |
| Only this foot hole to 11 mm (clicked, one of four) | Gearbox | pass ×2 | $0.117, $0.091 | 40 s, 36 s |
| Walls 5 mm thick, cover lip follows | Gearbox | pass ×2 | $0.084, $0.067 | 38 s, 44 s |
| Drain plug to the back wall | Gearbox | pass ×2 | $0.107, $0.101 | 36 s, 48 s |
| Four ribs per end wall instead of three | Gearbox | pass ×2 | $0.060, $0.057 | 40 s, 27 s |

The gearbox is a 15-feature housing and a 6-feature cover sharing a bolt pattern. Its 14 runs averaged $0.114. Splitting the 100-line lid into features first cut the top-fillet case from $0.53 to $0.27. In the centre-distance case Panda noticed the boss fillet no longer fit and explained why; in the bolt case it changed the shared pattern so both parts moved together and noticed the new holes land on a rib.

## New designs with and without features · December 16, 2026

The same prompts from an empty project, on the commit before feature-level parts (86f512f) and after (`node scripts/bench-new.mjs`). One run each. The model was not recorded; the format of the tool-call IDs says Neon.

| Prompt | Version | Checks | Features | Lint | Cost | Time |
| --- | --- | --- | --- | ---: | ---: | ---: |
| Broom handle holder | before | 9/9 | none (287-line model.py) | — | $0.807 | 221 s |
| Broom handle holder | after | 9/9 | 6 | 0 | $0.912 | 382 s |
| PCB enclosure | before | 17/17 | none | 30 | $0.605 | 335 s |
| PCB enclosure | after | 16/16 | 15 (box 8, lid 4, board 3) | 0 | $0.819 | 415 s |

First builds cost about 20% more and take 1–2 minutes longer. Most of the broom holder's extra time went to `python -m sweep`, which found five parameter ranges that broke the design; Panda fixed them. The before version ships with five broken ranges of its own (swept afterwards with the old runtime). The rest is the longer structure skill and splitting parts into features, which later edits recover.

## Repeating tests

Run the offline tests with `node --test scripts/*.test.mjs`. The following commands spend OpenRouter credits. The first sends the selected design notes plus any retry context. The second runs the built desktop app with a fresh profile and project under test-output. Its $1.50 budget is checked between steps and can be exceeded by an in-flight request.

```sh
node --env-file=.env scripts/bench-cad.mjs "/path/to/project" low medium
npm run build
node scripts/e2e.mjs bench "I want you to build a gopro mount lego technic piece" 12
```

The edit and new-design benchmarks read the key from `.env`. `--dry` builds the fixtures and prints each case's message without calling the model. `scripts/import-bench.mjs` copies a finished case into the app's projects folder so it opens like any design.

```sh
node scripts/bench-edits.mjs [case ...]
node scripts/bench-new.mjs [broom-holder|pcb-enclosure]
node scripts/import-bench.mjs "Title" test-output/<run>/<case>
```

## Performance: Rust and WebAssembly kernels · December 16, 2026

Before is commit 73753be. Every result is bit-identical to the old code, or within 1e-13 relative where floating-point sums are reordered. Set `PANDA_NATIVE=0` to run the numpy paths again.

| What | Before | After | Gain |
|---|---|---|---|
| Parse, normals and edges, 65 saved STLs (767k triangles) | 1054 ms | 182 ms (BVH included) | 5.8x |
| Same, heaviest design | 119 ms | 21 ms | 5.7x |
| Hover raycast, 58k triangles | 1.38 ms/ray | 0.0023 ms/ray | 606x |
| Open six designs in the app (sum of warm medians) | 766–802 ms | 502–546 ms | 1.5x |
| Drop test, b95251 box | 37.3 s | 12.8 s | 2.9x |
| Static studies, b95251 (4 studies) | 9.95 s | 6.95 s | 1.4x |
| Simulation test suite (68 tests) | 72.9 s | 66.9 s | 1.1x |
| Cold model build, heaviest design | 4.47 s | 3.66 s | 1.2x |
| Sandboxed `import panda` | 2.81 s | 1.00 s | 2.8x |
| App memory at idle (all processes) | 954–1000 MB | 759–838 MB | −170 MB |
| Main process at idle | 446–452 MB | 273–280 MB | −39% |

Reproduce with `node --expose-gc scripts/bench-mesh.mjs`, `node scripts/bench-app.mjs <appDir> 4`, `runtime/py/bin/python scripts/bench_sim.py <design>` and `scripts/test_native.py`.

### Round 2: solver and assembly

Before is commit 75cc8ee. Every study and its peak memory were measured in their own process.

| What | Before | After | Gain |
|---|---|---|---|
| Drop test, b95251 box | 13.2 s, 1305 MB | 7.7 s, 1193 MB | 1.7x, −112 MB |
| Static, b95251 box | 1.77 s, 919 MB | 1.24 s, 876 MB | 1.4x, −43 MB |
| Static, 686152 horn trigger | 1.39 s, 566 MB | 1.15 s, 528 MB | 1.2x, −38 MB |
| Airflow tests (tunnel + duct) | 22.7–23.2 s, 2.86–2.88 GB | 16.2–17.1 s, 2.83 GB | 1.4x |
| Simulation test suite (68 tests) | 70.4 s | 50.8 s | 1.4x |
| Same, Rust kernels off | 72.9 s | 61.8 s | 1.2x |
| One solve, 105k-unknown stiffness matrix | 70 ms | 20–22 ms | 3.3x |
| Refactor of the same pattern | 0.74 s | 0.26 s | 2.8x |
| Solver memory, same matrix | 762 MB | 400 MB | −47% |
| Element stiffness assembly, b95251 | 0.62 s | 0.15 s | 4.2x |

What changed:
- `linsolve.py` calls PARDISO directly. Symmetric matrices are factored as symmetric (`mtype -2`). Index arrays are built once per sparsity pattern. A released factorization keeps its ordering for the next matrix with the same pattern. Each solve does one step of iterative refinement instead of two (two after perturbed pivots).
- Element stiffness assembly and the airflow Navier-Stokes element terms run in Rust and are summed straight into a cached CSR pattern.

Studies match the previous version to round-off: at most 7e-12 relative on all metrics. The one exception is the horn trigger static study, at 1.6e-10. That study's stiffness matrix is poorly conditioned, and the LU and symmetric factorizations differ at that level. Both pass the same residual check.

### Round 3: clearance, blend and fillet checks · December 17, 2026

Profiling cold builds of all 20 saved designs put 48% of build time in exact distance checks (`clearance()` and `blend()`'s seam search). Booleans were 17% and fillets 1%. Before is commit 4523c1b. Each design was built cold twice; the table shows the faster run.

| Design | Before | After | Gain |
|---|---|---|---|
| 12bd78 gate latch | 71.1 s | 27.0 s | 2.6x |
| ef6b4e horn button | 15.6 s | 8.9 s | 1.8x |
| The other 18 | 53.7 s | 54.0 s | same |
| All 20 | 140.4 s | 89.9 s | 1.6x |

Peak memory is unchanged.

What changed:
- `shape_distance.distance` replaces `Shape.distance_to`. OpenCascade checks every vertex of one shape against the other solid (to return 0 for a part inside another), at 0.25 s a vertex against a large spline face. The new code measures face to face, then checks one vertex per connected piece, or every vertex when the gap is within 2e-3 mm. On the latch's two slowest clearance checks: 32.0 s → 3.5 s and 14.8 s → 2.5 s.
- `blend()`'s seam search checks only faces whose bounding box holds the point, and asks the cheaper of the two parts first: 7.0 s → 0.8 s on the latch.
- Fillet retries in `blend()`, `fillet()` and `chamfer()` measure the base shape once, check volume before the box, and box only the faces the fillet made. A shape's box is the union of its faces' boxes, so the result is the same.
- OpenCascade's multithreaded distance was 5x faster still, but it is not used. Once build123d's parallel meshing has started OpenCascade's thread pool, any forked child that uses threads hangs, and Panda forks for part builds and fillet attempts.

All 48 distance checks, 3 seam searches and 42 fillet checks across the 20 designs gave the same results as before, the build output matched except for timing lines, and the exported meshes were byte-identical. `scripts/test_shape_distance.py` holds the new code to the old on solids, spline lofts, contained parts, points, edges and gaps near the 1e-3 mm tolerance.

### Round 4: `sweep_morph` surfaces · December 17, 2026

Before is commit d8ba9f8. Only the gate latch uses `sweep_morph`; the other 19 designs build the same output in the same time.

| 12bd78 gate latch | Before | After |
|---|---|---|
| Cold build | 26.6 s | 4.9 s |
| Peak memory | 2542 MB | 529 MB |
| Striker BREP file | 8.8 MB | 0.5 MB |
| Control points on the striker's main face | 1555 x 76 | 67 x 73 |
| All 20 designs | 89.2 s | 67.7 s |

`sweep_morph` fitted each section with its own point spacing, so OpenCascade's loft merged the knots of every section into one very heavy face, and each boolean, distance and export on the part paid for it. The sections now share one spacing, and Panda fits an exact cubic through them instead of calling the loft.

OpenCascade's loft also only approximates its sections. On a rod much like the striker it missed the intended shape by 0.83 mm, with no error; the new surface is within 0.013 mm there. On the striker itself both are within about 0.02 mm of the intended shape, the two clearances are the same (0.435 and 0.197 mm, confirmed on fine meshes), and its reported volume goes from 8.092 to 8.091 cm³. `scripts/test_sweep_morph.py` checks eight morphs against the ideal shape.

### Volume accuracy · December 17, 2026

build123d's `Shape.volume` samples each face a fixed number of times. `runtime/lib/exact_volume.py` replaces it with OpenCascade's Gauss-Kronrod integration at 1e-4, which samples until the result settles. Errors against known volumes:

| Shape | Before | After |
|---|---|---|
| Box, sphere, torus | 0 % | 0 % |
| Extruded five-lobe spline | +3.96 % | +0.003 % |
| `sweep_morph`, round to 24 x 3 blade | +1.18 % | -0.0001 % |
| `sweep_morph`, round to square | -0.27 % | 0.0000 % |

`VolumeProperties` with a tolerance was tried first and rejected: on the five-lobe extrusion it was 53 % low at 1e-3 and 45 % high at 1e-5.

Of 65 exported parts in the saved designs, two show a different volume: the gate latch striker (8.091 → 8.102 cm³) and a hinge leaf (24.871 → 24.872). Cold builds of all 20 designs take 66.2 s, from 67.8 s. The latch is slower, 4.8 s → 6.1 s, because each measurement of its striker takes about 0.16 s.

### Round 5: bounding boxes and a warm Python · December 17, 2026

Before is commit 867f983. All 20 saved designs, run through the app's sandbox, and three slow versions from the middle of agent sessions.

| | Before | Boxes only | Boxes and warm Python |
|---|---|---|---|
| First build, all 20 designs | 69.9 s | 61.8 s | 38.5 s |
| Build again with nothing changed, all 20 | 42.8 s | | 19.1 s |
| `python -c 'from build123d import *; …'` | | 1.02 s | 0.09 s |
| ef6b4e horn button, slow version | 28.3 s | | 15.6 s |
| 686152 horn trigger, two slow versions | 60.5 s, 113.3 s | | 41.8 s, 86.0 s |
| Parameter edit in the app, one filleted box | | 1.2 s | 0.23 s |

**Boxes.** OpenCascade searches numerically for the extent of every sphere and torus patch, so of nearly every fillet. `runtime/lib/exact_box.py` computes those directly, skips a spline face whose control points already lie inside the rest of the box, and remembers each face's box, so a box after a cut or fillet measures only the new faces. On 38 exported parts: 2.10 s → 0.31 s, and 0.01 s the second time.
- Every box is within 1e-7 mm of OpenCascade's, the tolerance of its own search. On 3 of 3,000 random patches OpenCascade stopped 0.009 to 0.028 mm short; sampled points confirm the new value. `scripts/test_exact_box.py` covers both.
- Manifests, STEP files and assembled STLs are identical. Nine print STLs are triangulated differently, because the part is centred 1e-7 mm elsewhere: same volume, area and bounds, all watertight.
- Keeping an export's mesh for the print STL would halve meshing. It is not done, because the print files would change.

**Warm Python.** Importing build123d takes about a second, and every command paid it. On Linux the next command's sandbox now starts ahead of time with a Python that has the libraries loaded (`runtime/lib/warm.py`). `python` in the command hands itself over and a fork runs it. Each command still gets its own sandbox, which ends with it.
- `scripts/warm.test.mjs` runs 51 commands both ways and compares output and exit codes: tracebacks, signals, stdin, `-m`, warnings, limits, pipes. It also covers timeouts, Stop, a killed warm process, replaced folders and isolation.
- Python starts as usual for anything a fork cannot reproduce: other flags, changed environment variables or limits, extra open files, or a project file named like a library.
- A waiting sandbox holds about 225 MB. At most two wait, each for up to 10 minutes, and none when less than 3 GB is free. `PANDA_WARM=0` turns it off.
- Not on macOS or Windows: Windows cannot fork, and forking is untested on macOS.
- `time python …` in a command reports no CPU time, as the work happens in another process. Elapsed time is right.
- Simulations gain nothing: they load in 0.15 s without build123d. They now keep OpenBLAS to one thread even when numpy was loaded first; before that fix a warm study was no slower but differed in the last digit.

**Open files.** Commands in the sandbox inherited about 90 files the app had open, among them the browser profile's databases and sockets. They are now closed before the sandbox starts (`scripts/sandbox.test.mjs`).

### Round 6: model time and cost · December 17, 2026

Commands are now a small part of a turn, so this round is about what goes to and from the model. Before, for Sol, is a run earlier the same day, before edits, build and render went in one call; for Neon it is commit 518831b. (This table first used the December 16 runs as Sol's before. Those were Neon, so it overstated the gain.) Medium effort, one run each, so expect noise of tens of percent. Every run passed its geometry check.

| Edit | Model | Before | After |
|---|---|---|---|
| Lid lip 1 mm deeper | Sol | $0.128, 66 s | $0.036, 15 s |
| Bolt in the middle of each short flange side | Sol | $0.125, 79 s | $0.047, 35 s |
| Drain plug to the back wall | Sol | $0.092, 63 s | $0.028, 18 s |
| Tiny lid top fillet to 1 mm | Sol | not measured | $0.090, 61 s |
| Bolt in the middle of each short flange side | Neon | $0.300, 136 s | $0.209, 96 s |

The bolt and drain runs on Sol came before the last two changes below (the cache fix and the narrower split rule), and the Neon run before the last one. New designs are in round 7.

- **Reasoning goes back to the model** with its tool calls (`reasoning_details`). Without it, any user message after a tool call made Gemini charge full price for everything since the system prompt.
- **Images are part of the tool result.** They used to follow in a user message, so on Neon every render reset the cache: in a scripted conversation 55% of input was cached, and steps with an image fell back to the system prompt. Now each step reuses the whole previous request, apart from an occasional miss on Google's side (one of nine requests). A `session_id` made no difference and is not sent.
- **One edit call carries the whole change**: several files, then `run`, then `render`. Sol batches reads but sends each edit, build and render as its own request whatever the prompt says.
- **New chats on an existing design start with** notes.md, design_map.md and params.py.
- **Follow-ups shorten the old history** when resending it would cost more (`src/main/history.js`). Replayed over the 21 saved chats, the next message would send 633k tokens instead of 1,273k. The latest text of every file and the user's images are kept.
- **Known errors print their fix** (`runtime/lib/error_hints.py`): a function's arguments, the right module, what to use instead of a fillet that does not fit.
- **A size change no longer splits a part into features first** when a parameter alone does it. That rule had made the lid lip edit take 14 to 18 steps.
- **Stale parts, fixed.** Editing a helper imported as `from parts._common import …`, or a parameter only that helper reads, did not rebuild the parts using it. The benchmark showed Neon clearing the cache by hand to get around it.

### Round 7: new designs · December 17, 2026

Four designs from scratch, easy to complex, on Sol at medium effort with `scripts/bench-new.mjs`. "Start" is commit 444838b. One run each, so differences under about 30% are noise. Every run built, with every check passing.

| Design | Start | Rerun 1 | Rerun 2 | Rerun 3 |
|---|---|---|---|---|
| Headphone hook | $0.123, 85 s, 11 steps | $0.132, 84 s, 10 | $0.168, 134 s, 13 | $0.126, 90 s, 11 |
| Broom holder | $0.151, 113 s, 14 steps | | | |
| PCB enclosure | $0.159, 133 s, 14 steps | $0.180, 105 s, 8 | $0.167, 162 s, 9 | |
| Bench vise, with FEA | $0.436, 314 s, 29 steps | | $0.380, 307 s, 15 | $0.433, 335 s, 21 |

The broom holder and enclosure were $0.912 and $0.819 on December 16, but on Neon, so that drop is mostly the change of model. How much rounds 5 and 6 saved on new designs is not known. **This round made no measurable difference to cost or time.** It takes fewer, larger steps, but with over 90% of input cached a step costs little. What is left is the model writing the design: 40 to 50% of the cost is output tokens and about 85% of the time is the model.

A vise run between reruns 2 and 3 cost $0.352 because a prompt change made it skip the FEA check. The prompt now asks for a study of the load-carrying parts of a new design.

- **`panda.requirement` takes names** ("Material", "PETG", "is", "PETG"). It crashed the build in two of the four designs. A yes/no check with target False also passed or failed the wrong way round.
- **Several skills load in one call, and `write_file` takes several files.** `plan_parts` writes notes.md too.
- **Less noise.** `panda.holes` printed a line per cylindrical face on every call, fillets included; one enclosure build returned 24,000 characters. Holes are now grouped by size and passing hardware checks share a line.
- **Answers without a script.** Builds report bed contact, support, thinnest wall and weight of new printed parts (`[print]`, agent only, 1 s on the vise and nothing when unchanged). `sweep` says which check fails and the range that works. The structure skill lists Panda's signatures, which a test compares with the code.
- **The simulation skill is split.** Drops, creep, contact, heat, fluids and so on moved word for word to `simulation-special`. The harness's plan hook returned nothing, so the model was told its plan had failed; runs before rerun 2 include that.

### Other models · December 17, 2026

The same scratch and edit prompts on two new low-cost models, against Sol (round 7 and round 6 figures). Medium effort, one run each. Every finished part was a single watertight solid with no overlaps; pictures in `test-output/model-comparison/`.

| Prompt | Sol | Mistral 5 Flash | DeepSeek V4.1 Flash 1214 |
|---|---|---|---|
| Headphone hook | $0.126, 90 s, 11 steps | $0.145, 521 s, 89 steps | $0.015, 169 s, 14 steps |
| Broom holder | $0.151, 113 s | $0.049, 268 s | $0.089, 377 s |
| PCB enclosure | $0.167, 162 s | $0.021, 194 s | $0.026, 360 s |
| Bench vise | $0.433, 335 s | $0.149, 768 s, 82 steps | nothing built, twice |
| Lid lip 1 mm deeper | $0.036, 15 s | $0.001, 14 s | $0.005, 49 s |
| Bolt in the middle of each short flange side | $0.047, 35 s | $0.002, 11 s | $0.001, 19 s |
| Drain plug to the back wall | $0.028, 18 s | $0.002, 12 s | $0.002, 23 s |
| Tiny lid top fillet to 1 mm | $0.090, 61 s | $0.019, 105 s | $0.009, 51 s (right shape, part not split into features) |

Mistral passed everything and is now in the model picker as the low-cost choice. It matches Sol on small edits but can take many more steps on a new design. DeepSeek spent its whole 16,000-token reply on reasoning in the vise, which ended the turn with no message. Panda now retries such a step once with twice the room and a nudge to take a smaller step, then says plainly that the model ran out of room.

### Auto · December 18, 2026

Auto (now the default) sends each message to one model for the whole turn. A design that has not built yet goes to Sol. A built design's message is sorted by GPT-6 Luna, with reasoning off, in about 0.5 s: edits go to Mistral 5 Flash, and everything else or anything unclear goes to Sol. "Continue" keeps the last turn's model. An edit hands over to Sol if Mistral cannot get the model to build twice, leaves new checks failing after two builds, takes 16 steps, or runs out of room for its reply.

- **Sorting:** on 40 labelled messages Luna scored 40/40 and 39/40 over two runs, and 20/20 and 19/20 on 20 more it had not seen. Every miss sent an edit to Sol, never a larger change to Mistral. Mistral cannot sort messages: it will not run with reasoning off.
- **The 12 edit tests:** 11 went to Mistral and 1 ("increase the shaft centre distance") to Sol. All passed except the tiny-fillet edit ("lid.py was not split into features"; the shape was right). Total $0.05, against about $0.50 for the same tests on Sol.
- **New design:** the cable clip went to Sol ($0.259, 158 s, 12/12 checks).
- **One chat, three messages** (deeper lip, a question about the lid, a 10 mm wider box): the edits went to Mistral and the question to Sol. Each model read the other's history without errors. In the first run Mistral's box widening failed to build twice and Sol finished it ($0.19, 567 s). The rerun of the same chat finished on Mistral alone ($0.006, 30 s).

### Inkling 2 Small · December 18, 2026

The eight design prompts and twelve edits on `thinkingmachines/inkling-2-small` (about Mistral's price per token), against the Sol and Mistral runs above. One run each.

- **Designs:** all eight built with every check passing, and every part was one valid solid with no overlaps. But it took many small steps (90 on the vise, 101 on the gearbox), so all eight cost $2.17 and took 70 min, against $2.00 and 30 min for Sol and $0.73 and 67 min for Mistral. The vise ($0.795) and gearbox ($0.598) each cost more than Sol's, and the vise skipped its load test.
- **Edits:** 11 of 12 passed (the tiny-fillet edit got the right shape but no feature split), for $0.13, against $0.04 for Mistral and $0.45 for Sol.

Not added: it costs more than Mistral on edits and is slower than Sol on designs, at a similar total cost.

