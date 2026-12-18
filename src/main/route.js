// Auto mode: which model handles a message. Edits of a design that already builds go
// to the low-cost model, which matched the strong one on edits at a small fraction of
// the price in Dec 2026 tests. New designs, new parts and mechanisms, redesigns,
// questions and anything unclear go to the strong model. The choice holds for the
// whole turn, so the prompt cache stays warm; agent.js hands a troubled edit over.
import fs from "node:fs";
import path from "node:path";
import { AUTO_MODEL, AUTO_EDIT, AUTO_OTHER, quickCompletion } from "./llm.js";

// The small model that sorts messages, with reasoning off: fast and a tiny cost per message.
export const ROUTER_MODEL = "openai/gpt-6-luna";

const ROUTER_PROMPT =
    "You sort messages sent to Panda Build, a CAD app, about a 3D design that already exists. " +
    "Reply EDIT when the message only changes what the existing parts already have: a size, thickness, scale, position, angle, count or spacing; " +
    "moving a feature to another place on its part; a hole, slot, fillet, chamfer, rib, boss or bolt added to, moved on or removed from an existing part; a material or tolerance. " +
    "Examples of EDIT: \"make the clip 2 mm thicker\", \"move the drain plug to the back wall\", \"make it 20% bigger\", \"add two more mounting holes\". " +
    "Reply OTHER for everything else: a new part, a new mechanism or moving joint, a redesign or a change of how parts fit or work together, " +
    "a question, an explanation, a strength, load or simulation check, a request to find or fix a problem, a new design, or when unsure. " +
    "Examples of OTHER: \"add a hinged lid\", \"will this hold 10 kg?\", \"why doesn't the cover fit?\", \"split it into two halves\". " +
    "Reply with the one word only.";

// Short messages that resume the last turn keep its model.
const RESUME = /^\s*(continue|go on|keep going|carry on|resume|proceed|try again|retry|go ahead)\b[\s.!]*$/i;

/** Whether the design has built at least one part that is not a reference. */
export function hasBuiltModel(dir) {
    try {
        return JSON.parse(fs.readFileSync(path.join(dir, "out", "manifest.json"), "utf8")).some((p) => !p.reference);
    } catch {
        return false;
    }
}

function partNames(dir) {
    try {
        return JSON.parse(fs.readFileSync(path.join(dir, "out", "manifest.json"), "utf8"))
            .filter((p) => !p.reference)
            .map((p) => p.label || p.name)
            .slice(0, 30);
    } catch {
        return [];
    }
}

/** "edit", "other", or null when the router could not answer. */
export async function classifyMessage({ apiKey, text, parts = [], picks = [], images = 0, signal, model = ROUTER_MODEL }) {
    const lines = [
        parts.length ? `Parts in the design: ${parts.join(", ")}.` : "",
        picks.length ? `The user selected on the model: ${picks.map((p) => (typeof p === "string" ? p : p.label)).join("; ")}.` : "",
        images ? `The message has ${images} attached image${images > 1 ? "s" : ""}.` : "",
        `Message: ${String(text || "").slice(0, 2000)}`,
    ];
    const timeout = AbortSignal.timeout(6000);
    const reply = await quickCompletion({
        apiKey, model, maxTokens: 4, system: ROUTER_PROMPT,
        text: lines.filter(Boolean).join("\n"),
        signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    });
    const word = String(reply || "").trim().toUpperCase();
    return word.startsWith("EDIT") ? "edit" : word.startsWith("OTHER") ? "other" : null;
}

/**
 * The model for this message and, under Auto, why it was picked.
 * lastTurn is the chat's previous closing "turn" entry.
 */
export async function chooseModel({ requested, dir, text, picks = [], images = 0, files = 0, lastTurn, apiKey, signal, classify = classifyMessage }) {
    if (requested !== AUTO_MODEL) return { model: requested, reason: null };
    if (!hasBuiltModel(dir)) return { model: AUTO_OTHER, reason: "new design" };
    if (RESUME.test(text || "") && [AUTO_EDIT, AUTO_OTHER].includes(lastTurn?.model)) return { model: lastTurn.model, reason: "continuing" };
    if (files) return { model: AUTO_OTHER, reason: "attached file" };
    const kind = await classify({ apiKey, text, parts: partNames(dir), picks, images, signal }).catch(() => null);
    if (signal?.aborted) signal.throwIfAborted();
    if (kind === "edit") return { model: AUTO_EDIT, reason: "edit" };
    if (kind === "other") return { model: AUTO_OTHER, reason: "more than an edit" };
    // The router did not answer: a selection on the model still says "change this".
    return picks.length ? { model: AUTO_EDIT, reason: "edit" } : { model: AUTO_OTHER, reason: "unsure" };
}

// When an edit on the low-cost model goes wrong, the strong model takes over the rest of the turn.
export const HANDOFF_STEPS = 16;
export const handoffNote = (reason) =>
    `[Panda handed this request to you because the previous model ${reason}. The conversation above is its work so far. ` +
    `Check the current files and the last build before going on, then finish the user's request.]`;
