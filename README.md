# Panda Build

A desktop CAD agent. Paste a product link, drop in photos, or describe a part. Panda researches it in its own browser, downloads the photos and dimensioned drawings, measures them, and writes a parametric CAD model you can print. You watch it work in four live panels: Model, Browser, Terminal and Files.

## Using it

- **Drive.** The home screen lists every design as a card with a rendered thumbnail. Search, star, rename, copy, show in folder or move to Trash from a card's menu or by right-clicking. Start a new design from the box at the top.
- **Editor.** The model panel takes most of the window. The chat sits on the left; hide it with the sidebar button or Ctrl+B, and resize it by dragging its edge.
- **Terminal.** Type directly into the Bash prompt. Tab completes paths, Up and Down recall commands, and Ctrl+C interrupts a program. Use Ctrl+Shift+C and Ctrl+Shift+V to copy and paste. Shell state lasts while the design is open. The agent has a separate output tab. Both use the same project folder at `/work` without network access.
- **Version history.** Each finished agent turn saves a snapshot of the design's files (references are kept separately). Open the history button to preview any version in the viewer, then restore it or save it as a copy. Restoring first saves the current state, so nothing is lost.
- **Light and dark themes**, or follow the system setting (in Drive's sidebar and in Settings).
- **Keyboard:** Ctrl+N new design, Ctrl+B toggle chat, Ctrl+, settings, Esc leaves a version preview.

## Run it

```bash
npm install
npm run setup:runtime   # Python 3.13 CAD runtime (build123d, numpy, opencv, trimesh, pymupdf)
npm run dev             # Vite + Electron with hot reload for the UI
```

`npm start` builds the UI and runs the app without the dev server. Add an OpenRouter API key in Settings, or set `OPENROUTER_API_KEY` in a local `.env` file.

The runtime setup installs [Bash Line Editor](https://github.com/akinomyoga/ble.sh) for live shell syntax highlighting. On an existing installation, run `npm run setup:shell` once. Without it the terminal uses standard interactive Bash.

Requirements: Linux with `bwrap` (bubblewrap) for the sandbox, `uv` for the Python runtime, and Node 22.

## How it works

- **Its own browser.** A Chromium view inside the window, on a separate persistent profile. The agent drives it with real input events: no remote-debugging protocol, no webdriver flag, and Chrome's normal user agent. You can take over at any time, for example to sign in or pass a bot check. Panda never does those itself.
- **Send to Panda (Chrome extension).** Some retailers (Home Depot, eBay) refuse any automated browser. Open the page in your own Chrome, click Send to Panda, pick "Panda Build (desktop app)", and the page details plus its gallery images land in the composer as a draft. Load it from `chrome://extensions` → Developer mode → Load unpacked → `chrome-extension/`. The app accepts captures only from extension origins on `127.0.0.1:7101`.
- **Downloads through the same browser session**, so image servers that refuse other clients still serve the product gallery and drawings.
- **A sandboxed terminal.** Commands run in bubblewrap: the project folder is the only writable path, the system is read-only, and there is no network. The agent uses it to run its CAD script, render PDF pages, and measure drawings with OpenCV.
- **B-rep CAD instead of OpenSCAD.** Models are build123d (OpenCascade) Python scripts. That gives real fillets, chamfers, sweeps along bent paths and countersinks, plus exact STEP output. `runtime/lib/panda.py` exports each part (assembled STL, print-oriented STL, STEP) and checks it: size, volume, solid count, B-rep validity and a watertight mesh. It also offers `interference` and `clearance` checks for assemblies. For parts that should look like one piece, `sweep_morph` makes a single seamless solid whose cross-section changes along a path (a rod flattening into a tab), and `blend` unions features and rounds only the joint.
- **Skills.** Focused modeling guides in `runtime/skills/*.md` (front matter: `name`, `description`). The agent sees the list in its `skill` tool and loads one when the design needs it, so the system prompt stays short. Add a file to add a skill.
- **Visual self-checks.** The `render` tool draws labeled orthographic views (with a 10 mm grid, scale bar, optional section cut, optional zoom onto one region and the reference photo alongside), so the agent compares its model to the source and fixes mismatches.

Designs are saved in `~/Documents/Panda Build/<date-id>/`: `model.py`, `notes.md` (research and plan), `refs/` (downloads) and `out/` (exports). Chat history, version snapshots and the Drive thumbnail live in each folder's `.panda/` subfolder.

## Layout

```
src/main/        Electron main process
  main.js          window, browser view, IPC, file watching
  agent.js         agent loop (steps, tools, context trimming, cost limit)
  llm.js           OpenRouter streaming client with prompt caching
  prompt.js        system prompt: research → measure → plan → model → verify
  tools.js         tool definitions and implementations
  agent-browser.js the agent's browser (digest, real input, search, downloads)
  sandbox.js       bubblewrap runner
  store.js         projects on disk, version snapshots, copies, thumbnails
src/renderer/    Svelte 5 UI: Drive (home), Editor (chat, panels, history), theme tokens in app.css
runtime/lib/     panda.py helper, mounted read-only in the sandbox
runtime/skills/  skill guides the agent loads on demand
scripts/e2e.mjs  drives the built app with Playwright for end-to-end tests
```

## Tests

```bash
npm run build
node scripts/e2e.mjs smoke                    # builds a model via the terminal, screenshots every view
node scripts/test-capture.mjs                 # Chrome extension handoff endpoint
node scripts/e2e.mjs run "<prompt or link>" 25  # a full agent run, screenshots in test-output/
```
