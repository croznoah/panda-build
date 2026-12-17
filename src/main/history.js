// What a chat's history becomes when it is sent to the model.
//
// Providers charge about a twentieth of the price for the part of a request that
// repeats the previous one exactly, so a message must be sent the same way every
// time. Older messages are therefore shortened all at once, up to a boundary that
// moves only when resending the rest pays for itself (see trimPoint), and never
// as a side effect of the history growing.
import fs from "node:fs";
import path from "node:path";
import { contextParts, totalOf } from "./context.js";

// Stands in for text taken out of an older tool call. The file tools refuse it, in
// case a model copies what it sees here into a new call.
export const OMITTED = "[omitted from older history";
const omitted = (text, note) => `${OMITTED}: ${String(text).split("\n").length} lines. ${note}]`;

const KEEP_RECENT = 10; // messages of the last turn that are always sent whole
const KEEP_IMAGES = 6; // older renders and screenshots that are kept; the user's own images always are
const SMALL = 24000; // tokens; a chat this short is not worth shortening
const LIKELY_STEPS = 10; // requests a follow-up message usually takes
const CACHED_PRICE = 0.05; // of the normal input price, for both default models

// Renders and screenshots are part of their tool result. Chats saved before that have them in a user message after it.
const isToolImages = (m) => m.role === "tool" ? Array.isArray(m.content) : m.role === "user" && Array.isArray(m.content) && /^Images from the tool results/.test(m.content[0]?.text || "");

const parse = (text) => {
    try {
        return JSON.parse(text);
    } catch {
        return null;
    }
};

const listOf = (v) => (Array.isArray(v) ? v : []);

/** Tool calls by id, and for each file the index of the message that last wrote it whole. */
function survey(history) {
    const calls = new Map();
    const written = new Map();
    history.forEach((m, i) => {
        for (const c of m.tool_calls || []) {
            const args = parse(c.function.arguments);
            calls.set(c.id, { name: c.function.name, args });
            if (c.function.name === "write_file" && args) for (const f of [args, ...listOf(args.also)]) if (f?.path) written.set(path.normalize(String(f.path)), i);
        }
    });
    return { calls, written };
}

function shortCall(call, index, written) {
    const args = parse(call.function.arguments);
    if (!args) return call;
    const { name } = call.function;
    // File text that a later write_file replaced is out of date; the rest still describes the file.
    const stale = (f, size) => size > 400 && f?.path && written.get(path.normalize(String(f.path))) > index;
    const all = (shorten) => ({ ...shorten(args), ...(Array.isArray(args.also) ? { also: args.also.map(shorten) } : {}) });
    let next = null;
    if (name === "write_file") next = all((f) => (stale(f, String(f?.content).length) ? { ...f, content: omitted(f.content, "The file was rewritten later.") } : f));
    if (name === "edit_file")
        next = all((f) => (stale(f, JSON.stringify(f?.edits || []).length) ? { ...f, edits: [{ find: omitted(JSON.stringify(f.edits, null, 1), "The file was rewritten later."), replace: "" }] } : f));
    if (name === "bash" && String(args.command).length > 1800) next = { ...args, command: String(args.command).slice(0, 900) + "\n" + omitted(args.command.slice(900), "The rest of the command.") };
    return next ? { ...call, function: { ...call.function, arguments: JSON.stringify(next) } } : call;
}

function shortResult(text, call) {
    if (call?.name === "skill" && text.length > 400) return `[The ${[call.args?.names ?? call.args?.name].flat().join(", ")} skill was shown here and is trimmed now. Load it again before work it covers.]`;
    if (text.length <= 1800) return text;
    // A command's last lines hold its results; a page or a file starts with what matters.
    if (["bash", "edit_file", "write_file"].includes(call?.name)) return text.slice(0, 500) + "\n... [older output trimmed] ...\n" + text.slice(-900);
    return text.slice(0, 1200) + "\n... [older output trimmed]";
}

/**
 * The messages to send: those before `boundary` shortened, the rest whole.
 * inline: false keeps stored images as references (for estimating size).
 */
export function materialize(dir, history, boundary = 0, inline = true) {
    const { calls, written } = boundary ? survey(history.slice(0, boundary)) : {};
    const slots = [];
    history.slice(0, boundary).forEach((m, i) => {
        if (isToolImages(m)) m.content.forEach((p, j) => p.type === "image_url" && slots.push(i + ":" + j));
    });
    const dropped = new Set(slots.slice(0, Math.max(0, slots.length - KEEP_IMAGES)));
    return history.map((m, i) => {
        if (i < boundary) {
            if (m.role === "tool") {
                const shorten = (text) => shortResult(text, calls.get(m.tool_call_id));
                m = { ...m, content: Array.isArray(m.content) ? m.content.map((p) => (p.type === "text" ? { ...p, text: shorten(p.text) } : p)) : shorten(m.content) };
            }
            if (m.role === "assistant") {
                const { thought, ...rest } = m;
                return rest.tool_calls ? { ...rest, tool_calls: rest.tool_calls.map((c) => shortCall(c, i, written)) } : rest;
            }
        }
        if (!Array.isArray(m.content)) return m;
        return {
            ...m,
            content: m.content.map((p, j) => {
                if (p.type !== "image_url") return p;
                if (dropped.has(i + ":" + j)) return { type: "text", text: "[older image omitted]" };
                const url = p.image_url.url;
                if (!url.startsWith("panda:") || !inline) return p;
                try {
                    const data = fs.readFileSync(path.join(dir, url.slice(6)));
                    return { type: "image_url", image_url: { url: "data:image/jpeg;base64," + data.toString("base64") } };
                } catch {
                    return { type: "text", text: "[image missing]" };
                }
            }),
        };
    });
}

const sizeOf = (history, boundary) => totalOf(contextParts(materialize("", history, boundary, false)));

/**
 * Where to shorten up to when a new message arrives. `boundary` is the point in
 * use, `warm` whether the provider still holds the last request. Once it does
 * not, everything is paid for in full again and shortening costs nothing. While
 * it does, shortening has to save more on the coming requests than it costs to
 * send the shorter history afresh.
 */
export function trimPoint(history, { boundary = 0, warm = false, ratio = 1 } = {}) {
    boundary = Math.min(boundary, history.length);
    const next = history.length - KEEP_RECENT;
    if (next <= boundary) return boundary;
    const before = sizeOf(history, boundary) * ratio;
    if (before < SMALL) return boundary;
    const after = sizeOf(history, next) * ratio;
    const reads = CACHED_PRICE * LIKELY_STEPS;
    const pays = warm ? after * (1 + reads) < before * (CACHED_PRICE + reads) : after < before;
    return pays ? next : boundary;
}
