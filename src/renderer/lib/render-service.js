// Loads a project's exported parts and answers the agent's render requests.
import { parsePartsAsync, layoutPrint, renderSheet, renderThumb, renderOverlay } from "./viewer.js";
import * as THREE from "three";
import { applyTheme, themeOf } from "./theme-color.js";

// root: "" for the working files, or a version's folder such as
// ".panda/versions/<id>/files/" to preview a saved version.
// theme: the project's colour; parts are drawn in shades of it.
export async function loadParts(projectId, layout = "assembled", only = null, root = "", canvas, theme) {
    let manifest = [];
    try {
        const file = await window.panda.files.read(projectId, root + "out/manifest.json");
        if (file.kind !== "text") return [];
        manifest = JSON.parse(file.text || "[]");
    } catch {
        return [];
    }
    const chosen = manifest.filter((p) => (!only?.length || only.includes(p.name)) && !(layout === "print" && p.reference));
    // Read the files in parallel; parsing happens off the main thread.
    const loaded = (await Promise.all(chosen.map(async (p) => {
        try {
            const rel = root + (layout === "print" ? `out/print/${p.name}.stl` : `out/${p.name}.stl`);
            return { name: p.name, buffer: await window.panda.files.binary(projectId, rel), info: p };
        } catch {
            return null;
        }
    }))).filter(Boolean);
    const parsed = await parsePartsAsync(loaded);
    parsed.forEach((p, i) => {
        p.info = loaded[i].info;
        p.reference = !!p.info.reference;
    });
    applyTheme(parsed, themeOf({ id: projectId, theme }));
    return layout === "print" ? layoutPrint(parsed, canvas) : parsed;
}

export function startRenderService() {
    return window.panda.on.render(async (req) => {
        try {
            const parts = await loadParts(req.projectId, req.layout, req.parts, "", req.canvas, req.theme);
            if (!parts.length) {
                window.panda.renderResult({ id: req.id, error: "No exported parts in out/. Run model.py with panda.export first." });
                return;
            }
            if (req.overlay) {
                const o = await renderOverlay(parts, { view: req.overlay.view, image: req.overlay.image, points: req.overlay.points });
                const worst = Math.max(...o.residuals);
                window.panda.renderResult({
                    id: req.id,
                    data: o.data,
                    caption: `overlay on ${req.overlay.name} (${req.overlay.view})`,
                    text:
                        `Overlay of ${parts.map((p) => p.name).join(", ")} on ${req.overlay.name}, ${req.overlay.view} view. Red lines are the model's edges, the tint its body, blue crosses your points, red rings where the model puts them.\n` +
                        `Fitted scale ${o.scale.toFixed(3)} px/mm (${(1 / o.scale).toFixed(4)} mm/px). Point residuals: ${o.residuals.map((v) => v.toFixed(1)).join(", ")} px` +
                        (worst > 4 ? ` — over 4 px: a point is misplaced or the model's spacing differs from the image there` : "") +
                        (Math.abs(o.rotation) > 2 ? `. The image is rotated about ${o.rotation.toFixed(1)}° relative to the model view: straighten or crop it, or check the view` : "") +
                        `. Each 1 mm off shows as ${o.scale.toFixed(1)} px.`,
                });
                return;
            }
            const title = `${req.layout === "print" ? "Print layout" : "Assembly"}${req.section ? ` · section ${req.section.axis} = ${req.section.at} mm (gray = cut interior)` : ""} · grid 10 mm`;
            const sheet = await renderSheet(parts, { views: req.views, section: req.section, reference: req.reference, focus: req.focus, title });
            const lines = parts.map(
                (p) => `${p.name}${p.reference ? " (reference, drawn translucent gray)" : ""}: ${p.info.size.map((v) => v.toFixed(1)).join(" x ")} mm${p.info.watertight === false ? " (mesh not watertight)" : ""}`,
            );
            window.panda.renderResult({
                id: req.id,
                data: sheet.data,
                caption: `${req.views.join(", ")} (${req.layout})`,
                text: `Rendered ${req.views.join(", ")} views (${req.layout}${req.section ? `, section ${req.section.axis}=${req.section.at}` : ""}${req.focus ? `, zoomed on ${req.focus.at.join(", ")} (${req.focus.size || 20} mm)` : ""}${req.reference ? ", reference on the left" : ""}). ${parts.some((p) => p.overflow) ? "Layout exceeds the build volume. " : ""}Overall ${sheet.size.map((v) => v.toFixed(1)).join(" x ")} mm.\n${lines.join("\n")}`,
            });
        } catch (error) {
            window.panda.renderResult({ id: req.id, error: error.message });
        }
    });
}

/** Draw and save a Drive thumbnail for a design. Returns the data URL or null. */
export async function makeThumb(projectId, theme) {
    const all = await loadParts(projectId, "assembled", null, "", undefined, theme);
    // Reference geometry (a wall, a mating part) is context, not the design: leave it out.
    const parts = all.filter((p) => !p.reference);
    for (const p of all) if (p.reference) p.geometry.dispose();
    if (!parts.length) return null;
    const data = renderThumb(parts);
    await window.panda.projects.thumb(projectId, data);
    for (const p of parts) p.geometry.dispose();
    return data;
}

// One offscreen renderer draws every version thumbnail, one at a time.
let versionRenderer = null;
let versionQueue = Promise.resolve();

/** Draw and save the thumbnail of a saved version. Returns the data URL or null. */
export function makeVersionThumb(projectId, versionId, theme) {
    const job = versionQueue.then(async () => {
        const all = await loadParts(projectId, "assembled", null, `.panda/versions/${versionId}/files/`, undefined, theme);
        const parts = all.filter((p) => !p.reference);
        try {
            if (!parts.length) return null;
            versionRenderer ??= new THREE.WebGLRenderer({ antialias: true, alpha: true });
            const data = renderThumb(parts, { size: 192, margin: 0.06, renderer: versionRenderer, edges: false });
            await window.panda.versions.thumb(projectId, versionId, data);
            return data;
        } finally {
            for (const p of all) p.geometry.dispose();
        }
    });
    versionQueue = job.catch(() => null);
    return job;
}
