# Panda Build

A desktop CAD agent. Paste a product link, drop in photos, or describe a part. Panda researches it in its own browser, downloads the photos and dimensioned drawings, measures them, and writes a parametric CAD model you can print. Follow the design in Model, Simulation, Browser and Files.

## Using it

- **Drive.** The home screen lists every design as a card with a rendered thumbnail. Search, star, rename, copy, show in folder or move to Trash from a card's menu or by right-clicking. Start a new design from the box at the top.
- **Editor.** The model panel takes most of the window. The chat sits on the left; hide it with the sidebar button or Ctrl+B, and resize it by dragging its edge.
- **Progress on the model.** While Panda works the Model tab stays in front; other tabs show a dot when Panda uses them. A bar above the canvas shows the stage (Research, Measure, Plan, Model, Verify) and how many requirement checks pass. Planned parts stand on the canvas as labelled boxes until they are built. Each rebuild during a turn is a numbered step at the bottom right with what Panda set out to do and what changed; click one to look at it while Panda keeps working. The latest image Panda checked the model with sits beside the view cube.
- **Chats.** A design can have any number of chats. Use **New chat** above the conversation to start one, and the chat switcher to go back to an earlier one, rename it or delete it. All chats share the design's files, so the agent works in one chat at a time; a chat whose files changed elsewhere is told to read them again. While the agent works, the reasoning trace streams in a clipped window and folds into "Thought for Ns".
- **Steering.** While Panda is working, the send button becomes **Steer**: your message appears in the chat right away and the agent reads it at its next step (or keeps going if it was about to finish). Stop is beside it.
- **Context.** The small pie in the composer shows how much of the model's context window the chat uses. Click it for a colour-coded breakdown: system prompt, tool definitions, your messages, images, replies and tool results.
- **Version history.** Each finished agent turn saves a snapshot of the design's files (references are kept separately). Open the history button to preview any version in the viewer, then restore it or save it as a copy. Restoring first saves the current state, so nothing is lost.
- **Simulation.** Describe loads, fixtures, materials and desired studies in chat. Panda loads the simulation skill, writes a project Python script and runs it in the sandbox. Inspect setup overlays, mesh, stress, displacement and other fields in Simulation. Click a point to draft a follow-up question. Compare recent runs or export the selected PDF report. Changes and reruns go through chat.
- **Requirements.** Give the agent numbers (load, envelope, mating parts, printer size). It records each one as a pass/fail check (`panda.requirement`) shown on drawings.
- **Parameters.** Press **P** (or the sliders button on the model) for the design's dimensions from `params.py`, in folding sections with units and ranges. Search, narrow to one part, hover a value to see which parts it shapes, drag a name to scrub or type a number or sum (`56+4`). Each change is written back into the source and rebuilds only the parts it affects; Ctrl+Z undoes, and Panda is told what you changed at its next turn. After agent builds and panel edits the app checks every range by building the design at its ends (`python -m sweep`): ranges that break a check or fail to build are marked on their rows, with **Narrow** to rewrite them to what works or **Fix with Panda**.
- **Measure, section, push/pull.** Press **M** and click a start point. Hover to preview the distance in millimetres, then click to lock it in. A larger ring marks a snapped corner. Use the unit menu beside the length to switch between mm, cm, m, in and ft. The scissors cut a section along X, Y or Z. Press **D** for Push/Pull. Hover to highlight linked faces, then drag to preview the face position and dimension. Shift gives finer steps, Tab cycles available dimensions and Escape cancels a drag. Releasing a changed value rebuilds once. Reopen Parameters to recheck ranges. For an unlinked face, click it and choose **Find dimension** to try a cancellable search (`python -m probe`, one trial build at a time, up to 20 seconds). A search never changes the dimension. Drag again to apply the result.
- **Motion, explode and BOM.** Designs that declare joints (`panda.joint`, with `follows=`/`ratio=` for gears and linkages) get sliders on the model with collisions from `panda.motion_check` (mesh-exact, refined where gaps close) marked in red, and every multi-part design has an exploded view. Parts can be grouped (`export(..., group=)`), and copies of a solid are counted together. Properties lists the bill of materials with part numbers and revisions (printed parts plus `panda.hardware`); Export → Bill of materials writes it as CSV.
- **Hardware.** Only designs with required hardware show this tab. It lists quantities, dimensions, specifications and installation notes. Drag a preview to rotate it, or press **Show on model** to highlight its mounting locations. Older designs without mounting data still show their parts list.
- **On-demand catalog.** For required hardware Panda loads the hardware skill. In its sandbox, `python -m catalog` lists 80 size templates, `python -m catalog screw` filters them, and `python -m catalog screw.socket_head.M3x12` shows one record. `catalog.get(id)` returns dimensions in mm and `catalog.cutter(id, depth, allowance=0.2)` makes the mating cut. Only `panda.hardware(id, qty, parts=["lid"], points=seats)` adds an item to the hardware list. Examples describe requested dimensions. Check supplier-specific sizes against drawings, especially insert pilot holes and mounting patterns. See [the hardware guide](runtime/skills/hardware.md).
- **Hardware fit.** Catalog declarations check mounting counts and recognizable circular screw entrances. With `fit=dict(depth=4, head=True)` a socket screw checks the actual 4 mm passage and head envelope on the first linked part. Optional checks cover radial gaps, grip and blind depth, matching threads, shaft clearance and belt pitch. They appear with the existing requirement checks and run during parameter sweeps. They check nominal geometry, leaving strength, manufacturing variation and installation conditions to the designer.
- **Engineering output.** `panda.fit`, `tolerance`, `datum`, `gdt` and `general_tolerance` go into a tolerance table on each part's drawing; `panda.stackup` checks a gap worst case (and RSS) as a requirement; `panda.dfm(part, "cnc" | "sheet" | "molding")` checks a part can be made that way.
- **Checks under every reply.** A turn that rebuilt the model ends with the measured requirement checks. If Panda's summary quotes a value the checks contradict, it is sent back once to correct it, and builds that drift far from the planned sizes are flagged to it.
- **Standards and hand calculations.** `runtime/lib/standards.py` has ISO metric and unified threads, clearance and tap drills, socket head, nut and washer sizes, bearings, ISO 286 fits and materials. `runtime/lib/calcs.py` sizes beams and reports mass and safety factors, stating its assumptions.
- **Attach CAD files.** Drop a STEP file (a motor, extrusion or board from a vendor) into the composer and the agent designs around its real geometry. PDFs, DXF and STL files are accepted too.
- **Drawings.** Export → Drawings makes A3 sheets in third-angle projection (front, top, right and isometric views, overall dimensions, hole callouts and a hole table, requirements, title block with material and mass) as PDF, plus 1:1 DXF views for laser cutters and CAD.
- **Light and dark themes**, or follow the system setting (in Drive's sidebar and in Settings).
- **Keyboard:** Ctrl+N new design, Ctrl+B toggle chat, Ctrl+, settings, Esc leaves a version preview.

### Simulation scope

Try “Fix the back face of this aluminium bracket and distribute 100 N downward over the top face. Compare deflection on two mesh sizes.” Panda can also prepare a setup for review before solving. It uses Gmsh and scikit-fem for a solid or a group of face-bonded STEP solids. The project retains the latest run and up to five preceding runs in `simulation/`. Results carry the STEP revision, and earlier geometry is flagged when viewed.

Static studies can compare three quadratic meshes, refine individual faces or the stress peak, plot element quality and report reaction balance. Bonded bodies support separate materials. Other options include directional elasticity, axial connectors, springs, one-sided stops, finite-strain neo-Hookean elasticity, small-strain plasticity, modes, harmonic response, ideal buckling, fatigue blocks, transient heat and thermal expansion. The simulation skill documents inputs and assumptions.

Treat results as estimates. Plane impact, hinge motion and topology optimization use simplified models. General sliding contact, fracture, shell and beam elements and laminate failure are unsupported. Verify material data, fixtures, mesh and time-step sensitivity. The thermal cards use typical [6061-T6](https://asia.matweb.com/search/SpecificMaterialPrint.asp?bassnum=ma6061t6) and [304 stainless](https://www.azom.com/article.aspx?articleid=965) data. Run `runtime/py/bin/python scripts/test_simulation.py` to check the numerical benchmarks.

## Install

Download the installer for your system from the [latest release](https://github.com/croznoah/panda-build/releases/latest):

| System | File | Notes |
| --- | --- | --- |
| Windows | `Panda-Build-…-win-x64.exe` | Also install [Git for Windows](https://git-scm.com/download/win), which gives the agent its Bash shell. The installer isn't code-signed yet, so SmartScreen warns: choose **More info → Run anyway**. |
| macOS (Apple silicon or Intel) | `Panda-Build-…-mac-arm64.dmg` / `…-mac-x64.dmg` | Not notarized yet. After dragging it to Applications, open it once, then go to **System Settings → Privacy & Security → Open Anyway**. |
| Debian, Ubuntu | `Panda-Build-…-linux-amd64.deb` | `sudo apt install ./Panda-Build-…-linux-amd64.deb` pulls in bubblewrap. |
| Fedora, RHEL | `Panda-Build-…-linux-x86_64.rpm` | `sudo dnf install ./Panda-Build-…-linux-x86_64.rpm` |
| Other Linux | `Panda-Build-…-linux-x86_64.AppImage` | Needs `bwrap` (bubblewrap) and the GLU library from your package manager. `chmod +x` it, then run it. |

On first launch, the tour lets you explore a roller arm, pull apart its mounting hardware and turn a pair of linked gears. Compare the arm’s 8 mm and 12 mm revisions under the same 100 N load. The examples run offline with precomputed simulation data, so you can try them without spending credits.

If you haven’t set `OPENROUTER_API_KEY`, `PANDA_API_KEY` or a key in Settings, the last step asks for an [OpenRouter API key](https://openrouter.ai/keys) or your configured gateway’s token. You can save it in the app’s local settings file or choose **Set up later**. Replay the tour with the question mark beside Settings on the home screen.

Before your first build, select **Install** under **Set up the CAD engine** on the home screen. This downloads Python and the CAD libraries once (about 1 GB, a few minutes).

## Release it

Installers have to be built on each operating system (native modules, macOS disk images), so GitHub Actions builds them. From a clean `master`:

```bash
npm run release            # 0.1.0 -> 0.1.1; or: npm run release -- minor, npm run release -- 1.0.0
```

This bumps the version, tags it and pushes. [`.github/workflows/release.yml`](.github/workflows/release.yml) then builds Windows, macOS (arm64 and x64) and Linux installers and attaches them to a draft release. Check the draft on GitHub's Releases page and press **Publish**.

To try an installer for your own system locally, `npm run dist` writes it to `release/`. Nothing from `.env` is packaged: `build.files` in `package.json` lists exactly what goes in, and installed builds never read `.env`.

## Run it from source

```bash
npm install
npm run setup:runtime   # Python 3.13 CAD runtime (build123d, numpy, opencv, trimesh, pymupdf, ezdxf)
npm run dev             # Vite + Electron with hot reload for the UI
```

`npm start` builds the UI and runs the app without the dev server. Add an OpenRouter API key in Settings, or set `OPENROUTER_API_KEY` in a local `.env` file.

**Model access for a group.** Settings → Gateway URL accepts any OpenAI-compatible endpoint, so a class, club or lab can run one gateway that holds the provider key and hand members a token instead. `PANDA_API_BASE` and `PANDA_API_KEY` set the same thing from the environment (for a build you hand out).

**Platforms.** The agent runs commands next to the design folder, isolated as far as each system allows:
- Linux: bubblewrap (`bwrap`). The project is the only writable path, no network.
- macOS: the built-in `sandbox-exec`. Writes only to the project and a temp folder, no network, the rest of your home folder unreadable.
- Windows: needs [Git for Windows](https://git-scm.com/download/win) for Git Bash. There is no OS sandbox, so commands run in the project folder with Python networking disabled. Settings shows which mode is active.

macOS and Windows support is new and has not yet been tested on those systems.

Requirements: `uv` for the Python runtime and Node 22. Linux also needs `bwrap` (bubblewrap) and the GLU runtime for Gmsh. Windows needs Git for Windows.

## How it works

- **Its own browser.** A Chromium view inside the window, on a separate persistent profile. The agent drives it with real input events: no remote-debugging protocol, no webdriver flag, and Chrome's normal user agent. You can take over at any time, for example to sign in or pass a bot check. Panda never does those itself.
- **Downloads through the same browser session**, so image servers that refuse other clients still serve the product gallery and drawings.
- **A sandboxed terminal.** Commands run in bubblewrap: the project folder is the only writable path, the system is read-only, and there is no network. The agent uses it to run its CAD script, render PDF pages, and measure drawings with OpenCV. On Linux the next command's sandbox waits with the CAD libraries already loaded, so a command starts in about 0.1 s instead of 1 s.
- **B-rep CAD instead of OpenSCAD.** Models are build123d (OpenCascade) Python scripts. That gives real fillets, chamfers, sweeps along bent paths and countersinks, plus exact STEP output. `runtime/lib/panda.py` exports each part (assembled STL, print-oriented STL, STEP) and checks it: size, volume, solid count, B-rep validity and a watertight mesh. It also offers `interference` and `clearance` checks for assemblies. For parts that should look like one piece, `sweep_morph` makes a single seamless solid whose cross-section changes along a path (a rod flattening into a tab), and `blend` unions features and rounds only the joint.
- **Parts as files, rebuilt from cache.** A design is `params.py`, `parts/<name>.py` (one `build()` each) and a short `model.py`. `panda.parts` hashes each part's source, imported helpers, data files and the parameter values it reads, keeps built B-reps in the design's `.cache/`, and builds misses in parallel; exports and checks are cached by geometry. `runtime/lib/features.py` holds tested threads, screw holes, nut traps, insert bosses, snap hooks, knurls, gears and text; `panda.fillet`/`chamfer` fall back to smaller sizes instead of failing, and `panda.new_edges`/`edges_near` select edges by what made them.
- **Skills.** Focused modeling guides in `runtime/skills/*.md` (front matter: `name`, `description`). The agent sees the list in its `skill` tool and loads one when the design needs it, so the system prompt stays short. Add a file to add a skill.
- **Visual self-checks.** The `render` tool draws labeled orthographic views (with a 10 mm grid, scale bar, optional section cut, optional zoom onto one region and the reference photo alongside), so the agent compares its model to the source and fixes mismatches.

Designs are saved in `~/Documents/Panda Build/<date-id>/`: `model.py`, `notes.md` (research and plan), `refs/` (downloads) and `out/` (build outputs). The Export menu saves into top-level folders of the design (`stl/`, `step/`, `drawings/`, `bom/`, `reports/`…) and the toast links to the file; version snapshots leave those folders alone. Chats (a SQLite database, `.panda/chats.db`), version snapshots and the Drive thumbnail live in each folder's `.panda/` subfolder, so copying a design's folder takes its chats along. If one of the app's own files is ever damaged, it is kept as `<name>.damaged-<time>` and the app rebuilds what it can.

## Layout

```
src/main/        Electron main process
  main.js          window, browser view, IPC, file watching
  agent.js         agent loop (steps, tools, cost limit)
  history.js       what older messages become when a chat is resent, and when that pays
  llm.js           OpenRouter streaming client with prompt caching
  prompt.js        system prompt: research → measure → plan → model → verify
  tools.js         tool definitions and implementations
  agent-browser.js the agent's browser (digest, real input, search, downloads)
  sandbox.js       command runner: bubblewrap (Linux), Seatbelt (macOS), Git Bash (Windows)
  runtime-setup.js installs Python and the CAD packages with uv (dev setup and first launch)
  store.js         projects on disk, version snapshots, copies, thumbnails
  chats.js         each design's chats in SQLite
  files.js         crash-safe saves of the app's state files, and setting damaged ones aside
src/renderer/    Svelte 5 UI: Drive (home), Editor (chat, panels, history), theme tokens in app.css
runtime/lib/     panda.py (export, checks, requirements, tolerances, STEP import), standards.py,
                 calcs.py, drawing.py, dfm.py, sweep.py (range checks), probe.py (face
                 drag), warm.py (the waiting Python); mounted read-only in the sandbox
runtime/skills/  skill guides the agent loads on demand
scripts/e2e.mjs  drives the built app with Playwright for end-to-end tests
scripts/dist.mjs builds installers for this OS (bundles a pinned uv); release.sh tags a release
```

## Tests

```bash
npm test                                      # unit tests (params, sandbox, editor, agent, storage)
npm run build
node scripts/e2e.mjs smoke                    # builds a model in the design folder, screenshots every view
node scripts/e2e.mjs run "<prompt or link>" 25  # a full agent run, screenshots in test-output/
```
