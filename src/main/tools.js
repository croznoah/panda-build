// Tool definitions (OpenAI function format) and their implementations.
import fs from "node:fs";
import path from "node:path";
import sharp from "sharp";
import { fileURLToPath } from "node:url";
import { resolveIn } from "./store.js";
import { OMITTED } from "./history.js";

// Skills: focused how-to guides in runtime/skills/<name>.md, loaded on demand so
// the system prompt stays short. Front matter gives name and description.
const SKILLS_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../runtime/skills");
export const SKILLS = (() => {
    try {
        return fs
            .readdirSync(SKILLS_DIR)
            .filter((f) => f.endsWith(".md"))
            .sort()
            .map((f) => {
                const text = fs.readFileSync(path.join(SKILLS_DIR, f), "utf8");
                const front = text.match(/^---\n([\s\S]*?)\n---\n/);
                const field = (k) => front?.[1].match(new RegExp(`^${k}:\\s*(.+)$`, "m"))?.[1].trim();
                return { name: field("name") || f.slice(0, -3), description: field("description") || "", file: path.join(SKILLS_DIR, f) };
            });
    } catch {
        return [];
    }
})();

const fn = (name, description, properties = {}, required = []) => ({
    type: "function",
    function: { name, description, parameters: { type: "object", properties, required } },
});

// An edit, the build and a look at the result belong together, but some models send
// every change as its own request. One call can carry the whole chain (see chain()).
const EDITS = {
    type: "array",
    items: { type: "object", properties: { find: { type: "string" }, replace: { type: "string" } }, required: ["find", "replace"] },
};
const point = { type: "array", items: { type: "number" }, minItems: 3, maxItems: 3 };
const THEN_RENDER = {
    type: "object",
    description: "Render when everything before it succeeded, with the render tool's arguments ({} for its default views).",
    properties: {
        views: { type: "array", items: { type: "string" }, maxItems: 4 },
        layout: { type: "string" },
        parts: { type: "array", items: { type: "string" } },
        section: { type: "object", properties: { axis: { type: "string" }, at: { type: "number" } }, required: ["axis", "at"] },
        focus: { type: "object", properties: { at: point, size: { type: "number" } }, required: ["at"] },
        reference: { type: "string" },
    },
};
const THEN_RUN = { type: "string", description: "Command to run next if every edit in this response applied, normally: python model.py" };

/** The skills a call asks for (older chats name a single one). */
export const skillNames = (args) => [...new Set([args?.names ?? args?.name ?? []].flat().map(String))];

/** The single actions one tool call stands for, in order. */
export function chain(name, args) {
    const { also, run, render, notes, ...own } = args;
    const steps = [{ name, args: own }];
    if (name === "plan_parts" && notes) steps.unshift({ name: "write_file", args: { path: "notes.md", content: String(notes) } });
    if (["edit_file", "write_file"].includes(name)) for (const e of Array.isArray(also) ? also : []) steps.push({ name, args: { ...e } });
    if (["edit_file", "write_file"].includes(name) && run) steps.push({ name: "bash", args: { command: String(run) } });
    if (["edit_file", "write_file", "bash"].includes(name) && render && typeof render === "object") steps.push({ name: "render", args: render });
    return steps;
}

export const TOOLS = [
    fn("web_search", "Search the web in your browser. Returns titles, URLs and snippets.", { query: { type: "string" } }, ["query"]),
    fn(
        "browser_open",
        "Open a URL in your browser. Returns product data, specs, measurement lines, an indexed image list, PDF links, clickable elements, page text and a screenshot.",
        { url: { type: "string" } },
        ["url"],
    ),
    fn("browser_read", "Re-read the current page (after it changes, or to refresh element ids). Includes a screenshot.", {}),
    fn(
        "browser_action",
        "Interact with the current page with real input: click or type into an element by its CLICKABLE id, press enter, scroll down (amount in px, negative scrolls up), or go back/forward. Returns the updated page.",
        {
            action: { type: "string", enum: ["click", "type", "enter", "scroll", "back", "forward"] },
            id: { type: "integer", description: "Element id for click/type." },
            text: { type: "string", description: "Text to type." },
            submit: { type: "boolean", description: "Press Enter after typing." },
            amount: { type: "integer", description: "Scroll distance in px." },
        },
        ["action"],
    ),
    fn(
        "download",
        "Download images (index from the current page's IMAGES list, or a full URL) and PDFs into refs/ using your browser's session. Images are shown to you. Max 8 per call.",
        { items: { type: "array", items: { type: "string" }, maxItems: 8 } },
        ["items"],
    ),
    fn(
        "view_image",
        "Look at an image in the workspace. Optionally crop to a pixel region [x, y, width, height] of the original and overlay a labeled pixel grid for measuring.",
        {
            path: { type: "string" },
            crop: { type: "array", items: { type: "number" }, minItems: 4, maxItems: 4 },
            grid: { type: "boolean" },
        },
        ["path"],
    ),
    fn(
        "bash",
        "Run a bash command in the sandboxed project folder. No internet. Python 3.13 with build123d, numpy, scipy, cv2, pillow, trimesh, fitz, ezdxf and the panda, standards, calcs and drawing modules. Returns combined output.",
        { command: { type: "string" }, timeout: { type: "integer", description: "Seconds, default 120, max 600." }, render: THEN_RENDER },
        ["command"],
    ),
    fn("write_file", "Create a text file in the project, or replace one whose lines mostly change. For anything less use edit_file. Send all the files of a design in one call: the others in also, then run and render.", { path: { type: "string" }, content: { type: "string" }, also: { type: "array", description: "More files to write in the same step.", items: { type: "object", properties: { path: { type: "string" }, content: { type: "string" } }, required: ["path", "content"] } }, run: THEN_RUN, render: THEN_RENDER }, ["path", "content"]),
    fn(
        "edit_file",
        "Apply exact find/replace edits to a text file, in order. Each find must match exactly once: include enough surrounding text. If one does not match, none are applied to that file. Do a whole change in one call: the other files it touches in also, then run and render.",
        {
            path: { type: "string" },
            edits: EDITS,
            also: { type: "array", description: "Other files to edit in the same step.", items: { type: "object", properties: { path: { type: "string" }, edits: EDITS }, required: ["path", "edits"] } },
            run: THEN_RUN,
            render: THEN_RENDER,
        },
        ["path", "edits"],
    ),
    fn(
        "read_file",
        "Read a text file in the project, with line numbers.",
        { path: { type: "string" }, offset: { type: "integer" }, limit: { type: "integer" } },
        ["path"],
    ),
    fn(
        "plan_parts",
        "Show the user your plan on the model canvas before the geometry exists: each part as a labelled box at its planned size and place, and write notes.md with the notes it rests on. Call it once the plan is settled, before writing the parts, and again if parts are added, removed or resized a lot. Use the exact names you will pass to panda.export, so each box gives way to its part once it is built.",
        {
            notes: { type: "string", description: "The full text of notes.md (requirements, sources, plan), written first." },
            parts: {
                type: "array",
                maxItems: 24,
                items: {
                    type: "object",
                    properties: {
                        name: { type: "string", description: "The panda.export name, e.g. clamp_body." },
                        label: { type: "string", description: "Readable name, e.g. Clamp body." },
                        size: { type: "array", items: { type: "number" }, minItems: 3, maxItems: 3, description: "Rough bounding box [x, y, z] in mm." },
                        center: { type: "array", items: { type: "number" }, minItems: 3, maxItems: 3, description: "Box centre [x, y, z] in mm, in the assembled frame of model.py." },
                        reference: { type: "boolean", description: "True for context geometry that is not printed (a desk, a mating part)." },
                    },
                    required: ["name", "size", "center"],
                },
            },
        },
        ["parts"],
    ),
    fn(
        "render",
        "Render the exported parts in out/ (from the last model.py run). Default: iso, front, right and top views of the assembly. Optional: print layout, a section cut, specific parts, and a reference image shown beside it for comparison.",
        {
            views: {
                type: "array",
                items: { type: "string", enum: ["iso", "iso_back", "front", "back", "left", "right", "top", "bottom"] },
                maxItems: 4,
            },
            layout: { type: "string", enum: ["assembled", "print"] },
            parts: { type: "array", items: { type: "string" } },
            section: {
                type: "object",
                properties: { axis: { type: "string", enum: ["x", "y", "z"] }, at: { type: "number" } },
                required: ["axis", "at"],
            },
            reference: { type: "string", description: "Workspace image path to show beside the render." },
            reference_crop: {
                type: "array",
                items: { type: "number" },
                minItems: 4,
                maxItems: 4,
                description: "Show only this pixel region [x, y, width, height] of the reference, to compare one detail with a focused render.",
            },
            focus: {
                type: "object",
                description: "Zoom onto one region instead of the whole model, e.g. a joint between features: at = [x, y, z] in mm (assembled coordinates), size = width of the view in mm (default 20).",
                properties: { at: { type: "array", items: { type: "number" }, minItems: 3, maxItems: 3 }, size: { type: "number" } },
                required: ["at"],
            },
        },
    ),
    fn(
        "compare",
        "Overlay the model on a straight-on reference image (a dimensioned drawing, or a photo taken square to a face) at the image's own scale: red lines are the model's edges, so every difference in outline, hole position or proportion shows as an offset. Calibrate with two or more points you can locate exactly in both: px = pixel position in the original image (use view_image with grid to read it), at = the same feature's model coordinates in mm. Pick points far apart, ideally at opposite ends. Returns the overlay and the fitted scale and point residuals.",
        {
            image: { type: "string", description: "Workspace image path." },
            view: { type: "string", enum: ["front", "back", "left", "right", "top", "bottom"], description: "The model view the image shows. front looks along +Y (X right, Z up), right looks along -X (Y right, Z up), top looks down (X right, Y up)." },
            points: {
                type: "array",
                minItems: 2,
                maxItems: 8,
                items: {
                    type: "object",
                    properties: {
                        px: { type: "array", items: { type: "number" }, minItems: 2, maxItems: 2 },
                        at: { type: "array", items: { type: "number" }, minItems: 3, maxItems: 3 },
                    },
                    required: ["px", "at"],
                },
            },
            crop: { type: "array", items: { type: "number" }, minItems: 4, maxItems: 4, description: "Optional pixel region [x, y, width, height] of the original image to zoom into. Points stay in original-image pixels." },
            parts: { type: "array", items: { type: "string" }, description: "Exported part names to draw (default all)." },
        },
        ["image", "view", "points"],
    ),
    ...(SKILLS.length
        ? [
              fn(
                  "skill",
                  "Load skills: short guides with tested recipes for one kind of modeling. Load all the ones that fit in one call, before you write the parts. Available:\n" +
                      SKILLS.map((k) => `- ${k.name}: ${k.description}`).join("\n"),
                  { names: { type: "array", items: { type: "string", enum: SKILLS.map((k) => k.name) }, minItems: 1 } },
                  ["names"],
              ),
          ]
        : []),
    fn(
        "rectify",
        "Turn a photo into a true-scale, top-down image (default 10 px/mm) so you can measure it in mm and use it with compare. Give the four image-pixel corners (top-left, top-right, bottom-right, bottom-left) of a rectangle of known size lying in the plane you want to measure, such as a credit card (85.6 x 53.98 mm), a sheet of paper, or a ruler segment. Only things in that plane are true scale.",
        {
            image: { type: "string", description: "Workspace image path." },
            corners: {
                type: "array",
                minItems: 4,
                maxItems: 4,
                items: { type: "array", items: { type: "number" }, minItems: 2, maxItems: 2 },
                description: "Four [x, y] image pixels: top-left, top-right, bottom-right, bottom-left of the known rectangle.",
            },
            size_mm: { type: "array", items: { type: "number" }, minItems: 2, maxItems: 2, description: "Known rectangle [width, height] in mm (width = top edge)." },
            px_per_mm: { type: "number", description: "Output resolution, default 10." },
        },
        ["image", "corners", "size_mm"],
    ),
];

// Simulation runs write simulation/.progress.json (runtime/lib/sim_progress.py). Poll it while
// a command runs; a file instead of stdout so pipes such as `| tail` cannot hold it back.
function watchProgress(dir, onProgress) {
    const file = path.join(dir, "simulation", ".progress.json");
    const since = Date.now() - 1000;
    let seen = 0;
    const read = () => {
        try {
            const mtime = fs.statSync(file).mtimeMs;
            if (mtime < since || mtime === seen) return;
            seen = mtime;
            onProgress(JSON.parse(fs.readFileSync(file, "utf8")));
        } catch {}
    };
    const timer = setInterval(read, 400);
    return () => {
        clearInterval(timer);
        read();
    };
}

const clip = (text, head = 2500, tail = 9000) =>
    text.length > head + tail ? text.slice(0, head) + `\n... [${text.length - head - tail} chars omitted] ...\n` + text.slice(-tail) : text;

const shellQuote = (v) => "'" + String(v).replace(/'/g, "'\\''") + "'";

async function cropImage(buffer, [x, y, w, h]) {
    const img = sharp(buffer);
    const { width, height } = await img.metadata();
    const left = Math.max(0, Math.round(x)), top = Math.max(0, Math.round(y));
    const cw = Math.min(width - left, Math.round(w)), ch = Math.min(height - top, Math.round(h));
    if (cw < 4 || ch < 4) return buffer;
    return img.extract({ left, top, width: cw, height: ch }).toBuffer();
}

async function forModel(buffer, max = 1400) {
    return sharp(buffer).flatten({ background: "#ffffff" }).resize(max, max, { fit: "inside", withoutEnlargement: true }).jpeg({ quality: 85 }).toBuffer();
}

function gridSvg(width, height, crop, scale) {
    const [cx, cy, cw, ch] = crop;
    const target = Math.max(cw, ch) / 10;
    const steps = [1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000];
    const step = steps.find((s) => s >= target) || 1000;
    const lines = [];
    for (let x = Math.ceil(cx / step) * step; x <= cx + cw; x += step) {
        const px = (x - cx) * scale;
        lines.push(`<line x1="${px}" y1="0" x2="${px}" y2="${height}" stroke="#ff2d55" stroke-opacity="0.55" stroke-width="1"/>`);
        lines.push(`<text x="${px + 2}" y="12" font-size="11" fill="#ff2d55" font-family="sans-serif">${x}</text>`);
    }
    for (let y = Math.ceil(cy / step) * step; y <= cy + ch; y += step) {
        const py = (y - cy) * scale;
        lines.push(`<line x1="0" y1="${py}" x2="${width}" y2="${py}" stroke="#007aff" stroke-opacity="0.55" stroke-width="1"/>`);
        lines.push(`<text x="2" y="${py - 2}" font-size="11" fill="#007aff" font-family="sans-serif">${y}</text>`);
    }
    return Buffer.from(`<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">${lines.join("")}</svg>`);
}

export function describe(name, args) {
    const host = (u) => {
        try {
            const url = new URL(/^https?:/.test(u) ? u : "https://" + u);
            return url.hostname.replace(/^www\./, "") + (url.pathname.length > 1 ? url.pathname.slice(0, 40) : "");
        } catch {
            return String(u || "").slice(0, 60);
        }
    };
    switch (name) {
        case "web_search":
            return { label: "Searching", detail: args.query };
        case "browser_open":
            return { label: "Opening", detail: host(args.url) };
        case "browser_read":
            return { label: "Reading page", detail: "" };
        case "browser_action":
            return {
                label: { click: "Clicking", type: "Typing", enter: "Pressing Enter", scroll: "Scrolling", back: "Going back", forward: "Going forward" }[args.action] || "Browsing",
                detail: args.action === "type" ? args.text : args.id != null ? "#" + args.id : "",
            };
        case "download":
            return { label: "Downloading", detail: `${args.items?.length || 0} file${args.items?.length === 1 ? "" : "s"}` };
        case "view_image":
            return { label: "Looking at", detail: args.path + (args.crop ? " (zoomed)" : "") };
        case "bash":
            return {
                label: "Running",
                detail: String(args.command || "").replace(/^\s*cd\s+\/work\s*(?:;|&&)\s*/, "").split("\n")[0].slice(0, 90),
            };
        case "write_file":
            return { label: "Writing", detail: args.path };
        case "edit_file":
            return { label: "Editing", detail: args.path };
        case "read_file":
            return { label: "Reading", detail: args.path };
        case "plan_parts":
            return { label: "Planning", detail: `${args.parts?.length || 0} part${args.parts?.length === 1 ? "" : "s"}` };
        case "render":
            return { label: "Rendering", detail: [args.layout === "print" ? "print layout" : "", args.section ? `section ${args.section.axis}=${args.section.at}` : "", args.focus ? "zoomed" : "", args.reference ? "vs reference" : ""].filter(Boolean).join(", ") };
        case "skill":
            return { label: "Reading skill", detail: skillNames(args).join(", ") };
        case "compare":
            return { label: "Comparing", detail: `${args.view || ""} overlay on ${args.image || ""}${args.crop ? " (zoomed)" : ""}` };
        case "rectify":
            return { label: "Measuring", detail: `true-scale view of ${args.image || ""}` };
        default:
            return { label: name, detail: "" };
    }
}

// ---- File edits

/** Where an edit's text nearly is, so it can be corrected without reading the file again. */
function nearest(text, find) {
    const lines = text.split("\n");
    const wanted = find.split("\n").map((l) => l.trim());
    const words = (l) => new Set(l.match(/\w+/g) || []);
    const wantedWords = wanted.map(words);
    const likeness = (i, j) => {
        if (lines[i].trim() === wanted[j]) return 1;
        const a = words(lines[i]), b = wantedWords[j];
        const both = [...a].filter((w) => b.has(w)).length;
        return both / Math.max(1, a.size + b.size - both);
    };
    let best = { score: 0, at: 0 };
    for (let at = 0; at < lines.length; at++) {
        let score = 0;
        for (let j = 0; j < wanted.length && at + j < lines.length; j++) if (wanted[j]) score += likeness(at + j, j);
        if (score > best.score) best = { score, at };
    }
    const size = wanted.filter(Boolean).length || 1;
    if (best.score / size < 0.5) return "";
    const shown = lines.slice(best.at, best.at + Math.min(wanted.length, 40));
    return ` The closest text, from line ${best.at + 1}, is:\n${shown.join("\n")}`;
}

const linesOf = (text, find) => {
    const out = [];
    for (let i = text.indexOf(find); i >= 0 && out.length < 8; i = text.indexOf(find, i + 1)) out.push(text.slice(0, i).split("\n").length);
    return out;
};

/** The share of a file's new lines it already had. */
function keptLines(before, after) {
    const had = new Map();
    for (const l of before.split("\n")) had.set(l, (had.get(l) || 0) + 1);
    const lines = after.split("\n").filter((l) => l.trim());
    let kept = 0;
    for (const l of lines)
        if (had.get(l) > 0) {
            had.set(l, had.get(l) - 1);
            kept++;
        }
    return lines.length ? kept / lines.length : 0;
}

/** Execute one tool. Returns { text, images: [{buffer, caption}], ok }. */
export async function runTool(name, args, ctx) {
    const { dir, browser, sandbox, signal } = ctx;
    if (["write_file", "edit_file", "bash"].includes(name) && JSON.stringify(args).includes(OMITTED))
        return { text: `"${OMITTED}..." stands for text left out of this chat's history; it is not file content. Read the file, then send the real text.`, ok: false };
    switch (name) {
        case "web_search": {
            const r = await browser.search(String(args.query || ""));
            return { text: r.text, ok: true };
        }
        case "browser_open": {
            const r = await browser.open(String(args.url || ""));
            ctx.onPage?.(browser.lastDigest);
            return { text: r.text, images: r.image ? [{ buffer: r.image, caption: "Browser screenshot" }] : [], ok: !r.blocked };
        }
        case "browser_read": {
            const r = await browser.describe();
            return { text: r.text, images: r.image ? [{ buffer: r.image, caption: "Browser screenshot" }] : [], ok: true };
        }
        case "browser_action": {
            const r = await browser.action(args);
            return { text: r.text, images: r.image ? [{ buffer: r.image, caption: "Browser screenshot" }] : [], ok: true };
        }
        case "download": {
            const { saved, failures } = await browser.download(args.items || [], path.join(dir, "refs"));
            const images = [];
            const lines = [];
            for (const s of saved) {
                const rel = path.relative(dir, s.file);
                if (s.kind === "image") {
                    lines.push(`${rel} (${s.width}x${s.height}) from ${s.url}`);
                    if (images.length < 5) images.push({ buffer: await forModel(fs.readFileSync(s.file), 1100), caption: `${rel} (${s.width}x${s.height}px)` });
                } else {
                    lines.push(`${rel} (PDF) from ${s.url}. Render pages with: python -c "import fitz; d=fitz.open('${rel}'); [p.get_pixmap(dpi=150).save(f'refs/page{i+1}.png') for i,p in enumerate(d)]"`);
                }
            }
            if (failures.length) lines.push("Failed:\n" + failures.join("\n"));
            return { text: lines.join("\n") || "Nothing downloaded.", images, ok: saved.length > 0 };
        }
        case "view_image": {
            const file = resolveIn(dir, args.path);
            if (!fs.existsSync(file)) return { text: `No such file: ${args.path}`, ok: false };
            const meta = await sharp(file).metadata();
            let crop = args.crop?.length === 4 ? args.crop.map((v) => Math.round(Number(v))) : [0, 0, meta.width, meta.height];
            crop = [
                Math.max(0, Math.min(crop[0], meta.width - 1)),
                Math.max(0, Math.min(crop[1], meta.height - 1)),
            ].concat([Math.max(1, crop[2]), Math.max(1, crop[3])]);
            crop[2] = Math.min(crop[2], meta.width - crop[0]);
            crop[3] = Math.min(crop[3], meta.height - crop[1]);
            const scale = Math.min(1400 / crop[2], 1400 / crop[3], args.crop ? 6 : 1);
            const w = Math.max(1, Math.round(crop[2] * scale)),
                h = Math.max(1, Math.round(crop[3] * scale));
            let img = sharp(file)
                .flatten({ background: "#ffffff" })
                .extract({ left: crop[0], top: crop[1], width: crop[2], height: crop[3] })
                .resize(w, h, { kernel: scale > 1 ? "lanczos3" : "lanczos3" });
            if (args.grid) img = sharp(await img.png().toBuffer()).composite([{ input: gridSvg(w, h, crop, scale) }]);
            const buffer = await img.jpeg({ quality: 88 }).toBuffer();
            return {
                text: `${args.path}: ${meta.width}x${meta.height}px. Showing region x=${crop[0]} y=${crop[1]} w=${crop[2]} h=${crop[3]} at ${scale.toFixed(2)}x${args.grid ? ", grid labels are original pixel coordinates" : ""}.`,
                images: [{ buffer, caption: `${args.path} [${crop.join(",")}]` }],
                ok: true,
            };
        }
        case "bash": {
            const timeoutMs = Math.min(600, Math.max(5, Number(args.timeout) || 120)) * 1000;
            const stop = ctx.onProgress ? watchProgress(dir, ctx.onProgress) : null;
            let r;
            try {
                r = await sandbox.run(dir, String(args.command || ""), { timeoutMs, signal, env: { PANDA_AGENT: "1" } });
            } finally {
                stop?.();
            }
            const status = r.timedOut ? `[timed out after ${timeoutMs / 1000}s]` : `[exit ${r.code}]`;
            return { text: clip(r.output || "(no output)") + "\n" + status, ok: r.code === 0 && !r.timedOut };
        }
        case "write_file": {
            const file = resolveIn(dir, args.path);
            if (/(^|\/)\.panda(\/|$)/.test(path.relative(dir, file))) return { text: "That folder is reserved.", ok: false };
            const content = String(args.content ?? "");
            const size = content.split("\n").length;
            const kept = size > 40 && fs.existsSync(file) ? keptLines(fs.readFileSync(file, "utf8"), content) : 0;
            fs.mkdirSync(path.dirname(file), { recursive: true });
            fs.writeFileSync(file, content);
            return { text: `Wrote ${args.path} (${size} lines).` + (kept > 0.6 ? ` ${Math.round(kept * 100)}% of the lines were already there: change this file with edit_file from now on.` : ""), ok: true };
        }
        case "edit_file": {
            const file = resolveIn(dir, args.path);
            if (!fs.existsSync(file)) return { text: `No such file: ${args.path}`, ok: false };
            let text = fs.readFileSync(file, "utf8");
            for (const [i, e] of (args.edits || []).entries()) {
                const find = String(e.find ?? "");
                const count = find ? text.split(find).length - 1 : 0;
                if (count !== 1)
                    return {
                        text: `Edit ${i + 1}: find text matched ${count} times (must be exactly 1). No edits applied.` + (count ? ` It is at lines ${linesOf(text, find).join(", ")}: include more of the text around the one you mean.` : find ? nearest(text, find) : ""),
                        ok: false,
                    };
                text = text.replace(e.find, () => e.replace);
            }
            fs.writeFileSync(file, text);
            return { text: `Applied ${(args.edits || []).length} edit(s) to ${args.path}.`, ok: true };
        }
        case "read_file": {
            const file = resolveIn(dir, args.path);
            if (!fs.existsSync(file)) return { text: `No such file: ${args.path}`, ok: false };
            const lines = fs.readFileSync(file, "utf8").split("\n");
            const offset = Math.max(1, Number(args.offset) || 1);
            const limit = Math.min(2000, Number(args.limit) || 800);
            const slice = lines.slice(offset - 1, offset - 1 + limit).map((l, i) => `${String(offset + i).padStart(4)}  ${l}`);
            return { text: slice.join("\n") + (lines.length > offset - 1 + limit ? `\n... (${lines.length} lines total)` : ""), ok: true };
        }
        case "plan_parts": {
            if (!ctx.plan) return { text: "Planning is not available here.", ok: false };
            try {
                const planned = ctx.plan(args.parts);
                return { text: `Shown on the canvas: ${planned.map((p) => `${p.name} ${p.size.map((v) => +v.toFixed(1)).join(" x ")} mm`).join(", ")}.`, ok: true };
            } catch (error) {
                return { text: "Plan not shown: " + error.message, ok: false };
            }
        }
        case "render": {
            let reference = null;
            if (args.reference) {
                const file = resolveIn(dir, args.reference);
                if (fs.existsSync(file)) {
                    let source = fs.readFileSync(file);
                    if (args.reference_crop?.length === 4) source = await cropImage(source, args.reference_crop);
                    reference = "data:image/jpeg;base64," + (await forModel(source, 900)).toString("base64");
                }
            }
            const r = await ctx.render({
                views: args.views?.length ? args.views : ["iso", "front", "right", "top"],
                layout: args.layout || "assembled",
                parts: args.parts,
                section: args.section,
                focus: args.focus?.at?.length === 3 ? { at: args.focus.at.map(Number), size: Number(args.focus.size) || 20 } : undefined,
                reference,
            });
            if (r.error) return { text: "Render failed: " + r.error, ok: false };
            return { text: r.text, images: [{ buffer: r.buffer, caption: "Render: " + r.caption }], ok: true };
        }
        case "compare": {
            const file = resolveIn(dir, String(args.image || ""));
            if (!fs.existsSync(file)) return { text: `No such image: ${args.image}`, ok: false };
            let source = sharp(fs.readFileSync(file));
            const meta = await source.metadata();
            let [x0, y0, w, h] = [0, 0, meta.width, meta.height];
            if (args.crop?.length === 4) {
                const c = args.crop.map((v) => Math.round(Number(v)));
                x0 = Math.max(0, c[0]); y0 = Math.max(0, c[1]);
                w = Math.min(meta.width - x0, c[2]); h = Math.min(meta.height - y0, c[3]);
                if (w < 8 || h < 8) return { text: "Crop is outside the image or too small.", ok: false };
                source = source.extract({ left: x0, top: y0, width: w, height: h });
            }
            const k = Math.min(1400 / w, 1400 / h, w < 700 && h < 700 ? 1400 / Math.max(w, h) : 1); // enlarge small crops
            const out = await source.flatten({ background: "#ffffff" }).resize(Math.round(w * k), Math.round(h * k)).jpeg({ quality: 88 }).toBuffer();
            const points = (args.points || []).map((p) => ({ px: [(Number(p.px?.[0]) - x0) * k, (Number(p.px?.[1]) - y0) * k], at: (p.at || []).map(Number) }));
            const r = await ctx.render({
                views: [args.view || "front"],
                layout: "assembled",
                parts: args.parts,
                overlay: { name: args.image, view: args.view || "front", image: "data:image/jpeg;base64," + out.toString("base64"), points },
            });
            if (r.error) return { text: "Compare failed: " + r.error, ok: false };
            const note = k !== 1 ? ` The image is shown at ${k.toFixed(2)}x, so the px/mm figures are for the displayed image; points you give stay in original pixels.` : "";
            return { text: r.text + note, images: [{ buffer: r.buffer, caption: "Overlay: " + r.caption }], ok: true };
        }
        case "skill": {
            const asked = skillNames(args);
            const found = SKILLS.filter((k) => asked.includes(k.name));
            const unknown = asked.filter((n) => !found.some((k) => k.name === n));
            const missing = unknown.length || !asked.length ? `No skill named ${unknown.join(", ") || "that"}. Available: ${SKILLS.map((x) => x.name).join(", ")}` : "";
            const guides = found.map((k) => (asked.length > 1 ? `===== Skill: ${k.name} =====\n` : "") + fs.readFileSync(k.file, "utf8").replace(/^---\n[\s\S]*?\n---\n/, ""));
            return { text: [...guides, missing].filter(Boolean).join("\n\n"), ok: found.length > 0 };
        }
        case "rectify": {
            const rel = String(args.image || "");
            const file = resolveIn(dir, rel);
            if (!fs.existsSync(file)) return { text: `No such image: ${rel}`, ok: false };
            const parts = ["python -W ignore -m rectify", "--image", shellQuote(path.relative(dir, file))];
            if (args.corners?.length !== 4 || args.size_mm?.length !== 2) return { text: "rectify needs corners (four [x, y] pixels) and size_mm [width, height].", ok: false };
            parts.push("--corners", ...args.corners.map((c) => `${Number(c[0])},${Number(c[1])}`), "--size", Number(args.size_mm[0]), Number(args.size_mm[1]));
            if (args.px_per_mm) parts.push("--ppm", Math.min(40, Math.max(1, Number(args.px_per_mm))));
            const r = await sandbox.run(dir, parts.join(" "), { timeoutMs: 120000, signal });
            const line = r.output.trim().split("\n").reverse().find((l) => l.startsWith("{"));
            let info = null;
            try {
                info = JSON.parse(line);
            } catch {}
            if (!info?.ok) return { text: "Rectify failed: " + (info?.error || r.output.slice(-600)), ok: false };
            const out = resolveIn(dir, info.out);
            const meta = await sharp(out).metadata();
            return {
                text:
                    `True-scale top view saved as ${info.out} (${meta.width} x ${meta.height} px, ${info.px_per_mm} px/mm, ${info.method}). ` +
                    (info.origin_px?.some((v) => v)
                        ? `Pixel (u, v) = ((u - ${info.origin_px[0]}) / ${info.px_per_mm}, (v - ${info.origin_px[1]}) / ${info.px_per_mm}) mm from ${info.origin}; x right, y down. `
                        : `Pixel (u, v) = (u / ${info.px_per_mm}, v / ${info.px_per_mm}) mm from ${info.origin}; x right, y down. `) +
                    `Measure it with view_image (grid) or opencv, and overlay the model on it with compare (points: px from this image, at: model mm).` +
                    (info.warnings?.length ? "\nNotes: " + info.warnings.join(" ") : ""),
                images: [{ buffer: await forModel(fs.readFileSync(out), 1200), caption: `${info.out} (true scale, ${info.px_per_mm} px/mm)` }],
                ok: true,
            };
        }
        default:
            return { text: `Unknown tool ${name}`, ok: false };
    }
}
