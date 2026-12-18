// The agent loop: one user turn runs model steps and tools until the model
// replies without a tool call, is stopped, or hits a limit.
import fs from "node:fs";
import path from "node:path";
import { randomUUID } from "node:crypto";
import sharp from "sharp";
import { chat, DEFAULT_MODEL, designName, cacheMinutes, AUTO_MODEL, AUTO_EDIT, AUTO_OTHER } from "./llm.js";
import { chooseModel, HANDOFF_STEPS, handoffNote } from "./route.js";
import { SYSTEM_PROMPT } from "./prompt.js";
import { TOOLS, chain, runTool, describe } from "./tools.js";
import { materialize, trimPoint } from "./history.js";
import { contextParts, addParts, scaleParts, totalOf, calibrate } from "./context.js";
import { readRequirements, readWarnings, readManifest, replyMismatches, correction, planDeviation } from "./checks.js";

const MAX_STEPS = 150;
// Tokens a model may spend on one reply, reasoning included; doubled for a retry after a cut-off.
const MAX_REPLY = 16000;
// A turn past this many tokens has its older messages shortened, all but the latest ones.
// Cached tokens are so cheap that this takes some twenty requests to pay for itself.
const LONG_TURN = 160000;
const KEEP_IN_TURN = 24;

// The design's canvas is the user's build volume.
function canvasNote(meta) {
    const c = meta?.canvas || { w: 220, d: 220, h: 250 };
    return `\n\n# Canvas\nThe user's printer build volume (the canvas in the viewer) is ${c.w} x ${c.d} x ${c.h} mm (X x Y x Z). Every printed part must fit inside it in its print pose. If a part cannot, split it into pieces that join (pins, dovetails or screws) and say so.`;
}

const uid = () => randomUUID().slice(0, 8);

const systemPrompt = (meta) => SYSTEM_PROMPT + canvasNote(meta);

// Each turn's closing entry records how far the history was shortened and when the
// model was last asked, so the next message can repeat that request exactly.
function trimFor(history, timeline, { model, ratio }) {
    const last = timeline.findLast((i) => i.kind === "turn");
    // Under Auto the next model is not known yet; the last one is the likely one.
    if (model === AUTO_MODEL) model = last?.model;
    const warm = !!last && last.model === model && Date.now() - last.time < cacheMinutes(model) * 60000;
    return trimPoint(history, { boundary: last?.trimmed || 0, warm, ratio });
}

/** Estimated context use of a thread's next request, by part. */
export function estimateContext(store, projectId, threadId, model = DEFAULT_MODEL) {
    const { meta, thread, history, timeline } = store.load(projectId, threadId);
    const boundary = trimFor(history, timeline, { model, ratio: thread?.ratio || 1 });
    const sent = [{ role: "system", content: systemPrompt(meta) }, ...materialize(meta.dir, history, boundary, false)];
    return { parts: scaleParts(contextParts(sent, TOOLS), thread?.ratio || 1), exact: !!thread?.ratio };
}

// What a new chat on an existing design is told. The files it needs first come along, unless they are long.
function newChatPreface(dir) {
    const read = (name) => {
        try {
            return fs.readFileSync(path.join(dir, name), "utf8").trim();
        } catch {
            return "";
        }
    };
    const files = ["notes.md", "out/design_map.md", "params.py"].map((name) => ({ name, text: read(name) })).filter((f) => f.text);
    const shown = files.filter((f) => f.text.length <= 9000);
    const rest = files.filter((f) => f.text.length > 9000).map((f) => f.name);
    if (!files.some((f) => f.name === "out/design_map.md")) rest.push("model.py");
    return (
        `[This is a new chat on an existing design. Earlier chats are not visible to you. ` +
        (shown.length ? `The design's ${shown.map((f) => f.name).join(", ")} ${shown.length > 1 ? "are" : "is"} below as of now. ` : "") +
        (rest.length ? `Read ${rest.join(" and ")} before changing anything. ` : "") +
        `Then open only the parts you need.]` +
        shown.map((f) => `\n\n--- ${f.name} ---\n${f.text}`).join("") +
        (shown.length ? "\n\n--- The user's message ---" : "")
    );
}

/** Text the agent reads with a steering message (sent while it was working). */
export const steerText = (text, context = "") =>
    `[Sent by the user while you were working. It takes priority over your current plan: adjust what you are doing to it, then continue.]\n\n${text}` + (context ? "\n\n" + context : "");

// inbox: { queue: [], deliver, closed } shared with the caller, which drops
// steering messages into it while the turn runs. They reach the model at the
// next step, or keep the turn going if the model was about to finish.
/** Save a user's file into refs/ under its own (cleaned, unique) name; returns that path. */
export function saveRef(dir, name, buffer) {
    const ext = path.extname(name).toLowerCase();
    const stem = path.basename(name, path.extname(name)).replace(/[^\w.-]+/g, "_").replace(/^[._]+/, "").slice(0, 60) || "file";
    fs.mkdirSync(path.join(dir, "refs"), { recursive: true });
    let refName = `refs/${stem}${ext}`;
    for (let n = 2; fs.existsSync(path.join(dir, refName)); n++) refName = `refs/${stem}-${n}${ext}`;
    fs.writeFileSync(path.join(dir, refName), buffer);
    return refName;
}

export async function runTurn({ store, projectId, threadId, text, images = [], files = [], context = "", picks = [], effort = "medium", model: requested = DEFAULT_MODEL, apiKey, ctx, emit, signal, budget = 8, inbox = null }) {
    const { meta, thread, history, timeline } = store.load(projectId, threadId);
    const tid = thread?.id;
    const dir = meta.dir;
    const started = Date.now();
    ctx.sandbox?.prepare?.(dir); // the libraries load while the model writes its first command
    // Each user message gets a fresh simulation solving budget (runtime/lib/simulation.py reads it).
    try {
        fs.mkdirSync(path.join(dir, ".panda"), { recursive: true });
        fs.writeFileSync(path.join(dir, ".panda", "solve-budget.json"), JSON.stringify({ turn: randomUUID(), seconds: 0, limit: 360 }));
    } catch {}
    // The design as the user left it: each model.py run this turn reports what
    // changed since then as well as since its own last run (runtime/lib/panda.py).
    try {
        const last = path.join(dir, ".cache", "last_run.json");
        const base = path.join(dir, ".panda", "turn_base.json");
        if (fs.existsSync(last)) fs.copyFileSync(last, base);
        else fs.rmSync(base, { force: true });
    } catch {}
    // model_ms: waiting on the model; tool_ms: running its tools. Together they say where a turn's time went.
    const totals = { cost: 0, prompt: 0, completion: 0, cached: 0, steps: 0, model_ms: 0, tool_ms: 0 };
    // Spend is added to the project as it happens, including final replies.
    let savedCost = 0;
    const persistCost = () => {
        const delta = totals.cost - savedCost;
        if (delta <= 0) return;
        savedCost = totals.cost;
        store.update(projectId, { cost: (store.meta(projectId).cost || 0) + delta });
    };
    const push = (item) => {
        timeline.push(item);
        emit({ kind: "item", item });
        return item;
    };
    const patch = (item, change) => {
        Object.assign(item, change);
        emit({ kind: "update", id: item.id, patch: change });
    };
    const save = () => store.save(projectId, { history, timeline }, tid);
    let ratio = thread?.ratio || 1;
    // How much history to resend is settled once the model is known (below), as of before this message.
    const historyBefore = history.length;
    const lastTurn = timeline.findLast((i) => i.kind === "turn");

    // User message: text plus any attached images (stored in the project).
    const stored = [];
    for (const url of images.slice(0, 6)) {
        const buffer = await sharp(Buffer.from(url.split(",")[1], "base64"))
            .flatten({ background: "#ffffff" })
            .resize(1600, 1600, { fit: "inside", withoutEnlargement: true })
            .jpeg({ quality: 88 })
            .toBuffer();
        const rel = store.saveImage(projectId, buffer);
        // Also place a copy in refs/ so the agent can measure it with its tools.
        const refName = `refs/user-${String(stored.length + 1).padStart(2, "0")}-${Date.now() % 100000}.jpg`;
        fs.mkdirSync(path.join(dir, "refs"), { recursive: true });
        fs.writeFileSync(path.join(dir, refName), buffer);
        stored.push({ rel, refName });
    }
    // Attached CAD files and documents go to refs/ under their own (cleaned) names.
    const attached = [];
    for (const f of files.slice(0, 6)) attached.push({ refName: saveRef(dir, f.name, f.buffer), ext: path.extname(f.name).toLowerCase() });
    // Threads share the design's files. A new chat on an existing design, or one
    // whose files changed since its last turn, is told to read them again.
    let preface = "";
    let filesHash = null;
    try {
        filesHash = store.hashFiles?.(dir) ?? null;
    } catch {}
    if (!history.length && fs.existsSync(path.join(dir, "model.py")))
        preface = newChatPreface(dir);
    else if (history.length && thread?.files && filesHash && thread.files !== filesHash)
        preface = "[The design files changed since your last turn in this chat (in another chat, by restoring a version, or by hand). Run model.py and read out/design_map.md and notes.md again, then reread the parts you will edit before editing them.]";
    // What the user selected on the model, shown on their message as tiles.
    const shownPicks = picks.map((p) => {
        if (typeof p === "string") return { label: p };
        let image = null;
        if (p.thumb) {
            try {
                image = store.saveImage(projectId, Buffer.from(p.thumb.split(",")[1], "base64"), "png");
            } catch {}
        }
        return { label: p.label, part: p.part, image, ...(p.color ? { color: p.color } : {}) };
    });
    push({ id: uid(), kind: "user", text, images: stored.map((s) => s.rel), ...(attached.length ? { files: attached.map((a) => a.refName) } : {}), ...(shownPicks.length ? { picks: shownPicks } : {}), time: Date.now() });
    const userContent = [{ type: "text", text: (preface ? preface + "\n\n" : "") + (text || "(see attached images)") + (context ? "\n\n" + context : "") }];
    for (const s of stored)
        userContent.push(
            { type: "text", text: `Attached image saved as ${s.refName}` },
            { type: "image_url", image_url: { url: "panda:" + s.rel } },
        );
    for (const a of attached) userContent[0].text += "\n\n" + (await attachmentNote(dir, a, ctx, signal, push));
    history.push({ role: "user", content: stored.length ? userContent : userContent[0].text });
    if (thread?.title === "New chat" && text.trim()) {
        try {
            emit({ kind: "thread", thread: store.updateThread(projectId, tid, { title: text }) });
        } catch {}
    }
    if (meta.title === "New design") {
        const url = text.match(/https?:\/\/\S+/)?.[0];
        const words = text.replace(/https?:\/\/\S+/g, "").trim();
        const title = words ? words.slice(0, 60) : url ? new URL(url).hostname.replace(/^www\./, "") : "New design";
        store.update(projectId, { title });
        emit({ kind: "meta", meta: store.meta(projectId) });
        // A proper name follows from a small model; the placeholder stays
        // if it fails or the design was renamed meanwhile.
        const placeholder = store.meta(projectId).title;
        if (text.trim())
            designName({ apiKey, text })
                .then((name) => {
                    if (!name || store.meta(projectId).title !== placeholder) return;
                    store.update(projectId, { title: name });
                    emit({ kind: "meta", meta: store.meta(projectId) });
                })
                .catch(() => {});
    }
    save();

    // Under Auto a small model sorts the message first; the pick holds for the whole turn.
    const route = await chooseModel({ requested, dir, text, picks, images: stored.length, files: attached.length, lastTurn, apiKey, signal });
    let model = route.model;
    let handedOver = null;
    let boundary = trimFor(history.slice(0, historyBefore), timeline, { model, ratio });

    // Steering: shown in the chat at once, read by the model at the next step.
    const steering = [];
    const deliver = (msg) => {
        const item = push({ id: uid(), kind: "user", text: msg.text, steer: "pending", ...(msg.picks?.length ? { picks: msg.picks } : {}), time: Date.now() });
        steering.push({ item, msg });
        save();
    };
    function drainSteering(status = "delivered") {
        if (!steering.length) return false;
        for (const { item, msg } of steering.splice(0)) {
            history.push({ role: "user", content: steerText(msg.text, msg.context) });
            patch(item, { steer: status });
        }
        return true;
    }
    if (inbox) {
        inbox.deliver = deliver;
        for (const msg of inbox.queue.splice(0)) deliver(msg);
    }

    const announced = new Set();
    // What Panda last said it was about to do: the caption of the next model it builds.
    let intent = "";
    function announce(phase) {
        if (!phase || announced.has(phase)) return;
        announced.add(phase);
        intent = phase;
        push({ id: uid(), kind: "assistant", progress: true, text: phase });
    }
    let pendingCalls = null;
    // Whether the model was rebuilt this turn, and whether the reply was already sent back once for quoting numbers the checks contradict.
    let builtThisTurn = false;
    let corrected = false;
    let cutOffs = 0;
    // An Auto edit on the low-cost model that runs into trouble goes to the strong model.
    let failedBuilds = 0, failingChecks = 0, editSteps = 0;
    // Checks that already failed before this message do not count against the edit.
    const failingBefore = new Set(readRequirements(dir).filter((r) => r.passed === false).map((r) => r.name));
    const canHandOver = () => route.reason && model === AUTO_EDIT && !handedOver;
    function handOver(reason) {
        handedOver = reason;
        model = AUTO_OTHER;
        push({ id: uid(), kind: "note", text: `Handed over to GPT-6.2 Sol: the edit model ${reason}.` });
        history.push({ role: "user", content: handoffNote(reason) });
        save();
    }
    try {
        for (let step = 0; step < MAX_STEPS; step++) {
            signal.throwIfAborted();
            if (totals.cost > budget) {
                push({ id: uid(), kind: "error", text: 'Stopped at the per-message spending limit. Send "continue" to keep going.' });
                break;
            }
            drainSteering();
            if (canHandOver()) {
                if (failedBuilds >= 2) handOver("could not get the model to build");
                else if (failingChecks >= 2) handOver("left checks failing after two builds");
                else if (editSteps >= HANDOFF_STEPS) handOver(`took over ${HANDOFF_STEPS} steps`);
            }
            // The reasoning trace and the reply appear as their first tokens arrive.
            let thinking = null,
                reply = null;
            const endThinking = () => {
                if (thinking?.streaming) patch(thinking, { streaming: false, seconds: Math.max(1, Math.round((Date.now() - thinking.started) / 1000)) });
            };
            const think = (delta) => {
                if (!delta) return;
                if (!thinking) thinking = push({ id: uid(), kind: "thinking", text: "", streaming: true, started: Date.now() });
                if (thinking.text.length > 60000) return;
                thinking.text += delta;
                emit({ kind: "delta", id: thinking.id, delta });
            };
            const stream = (delta) => {
                if (!delta) return;
                endThinking();
                if (!reply) reply = push({ id: uid(), kind: "assistant", text: "", streaming: true });
                reply.text += delta;
                emit({ kind: "delta", id: reply.id, delta });
            };
            const drop = (item) => {
                if (!item || !timeline.includes(item)) return;
                timeline.splice(timeline.indexOf(item), 1);
                emit({ kind: "remove", id: item.id });
            };
            const sent = [{ role: "system", content: systemPrompt(store.meta(projectId)) }, ...materialize(dir, history, boundary)];
            const asked = Date.now();
            const { message, usage, reasoningRefused, cutOff } = await chat({
                apiKey,
                messages: sent,
                tools: TOOLS,
                reasoning: effort,
                model,
                signal,
                maxTokens: cutOffs ? MAX_REPLY * 2 : MAX_REPLY,
                onText: stream,
                onReasoning: think,
                // Keep the visible summary from the interrupted attempt in the timeline.
                onRetry: () => {
                    endThinking();
                    if (thinking) patch(thinking, { interrupted: true });
                    drop(reply);
                    thinking = reply = null;
                },
            });
            totals.model_ms += Date.now() - asked;
            endThinking();
            if (reasoningRefused) for (const m of history) delete m.thought;
            // Context use: this request, calibrated to the provider's count, plus the reply.
            const parts = contextParts(sent, TOOLS);
            ratio = calibrate(usage.prompt, totalOf(parts), ratio);
            emit({ kind: "context", context: { parts: scaleParts(addParts(parts, contextParts([message])), ratio), exact: usage.prompt > 0 } });
            // Bound very long turns while keeping ordinary builds append-only.
            if (usage.prompt > LONG_TURN && history.length - KEEP_IN_TURN - boundary >= KEEP_IN_TURN) boundary = history.length - KEEP_IN_TURN;
            totals.steps++;
            for (const k of ["cost", "prompt", "completion", "cached"]) totals[k] += usage[k];
            emit({ kind: "usage", totals: { ...totals }, seconds: (Date.now() - started) / 1000 });
            // A reply cut off at the length limit with nothing usable in it (all reasoning, or a
            // final answer stopped mid-sentence) gets one more try with room to spare and a nudge
            // to take a smaller step. Unanswered, it used to end the turn with no word at all.
            if (model === AUTO_EDIT) editSteps++;
            if (cutOff && !message.tool_calls?.length) {
                drop(reply);
                reply = null;
                if (canHandOver()) {
                    handOver("ran out of room for its reply");
                    continue;
                }
                if (cutOffs++) {
                    push({ id: uid(), kind: "error", text: "The model ran out of room for its reply twice in a row while still thinking, so Panda stopped. Send \"continue\" to try again, or pick another model or a lower effort." });
                    break;
                }
                history.push({ role: "user", content: `[Your last reply reached the ${MAX_REPLY}-token limit, mostly on reasoning, and was discarded. Take a smaller step now: decide less at once, and send a tool call (one file, one check) or your answer as soon as you can.]` });
                save();
                continue;
            }
            cutOffs = 0;
            if (!message.content?.trim()) drop(reply);
            else if (reply) patch(reply, { text: message.content, streaming: false, progress: !!message.tool_calls?.length });
            else reply = push({ id: uid(), kind: "assistant", text: message.content, progress: !!message.tool_calls?.length });
            history.push(message);
            // A steering message that arrived during the final reply keeps the turn going.
            if (!message.tool_calls?.length) {
                if (steering.length) {
                    save();
                    continue;
                }
                // A reply that quotes numbers the model's own checks contradict goes back once to be corrected.
                if (builtThisTurn && !corrected && message.content?.trim()) {
                    const wrong = replyMismatches(message.content, readRequirements(dir));
                    if (wrong.length) {
                        corrected = true;
                        if (reply && timeline.includes(reply)) patch(reply, { superseded: true });
                        history.push({ role: "user", content: correction(wrong) });
                        save();
                        continue;
                    }
                }
                break;
            }

            pendingCalls = message.tool_calls.map((c) => c.id);
            if (message.content?.trim()) intent = message.content;
            let failedEdit = false;
            let failedBuild = false;
            for (const call of message.tool_calls) {
                let args = {};
                try {
                    args = JSON.parse(call.function.arguments || "{}") || {};
                } catch {
                    if (["write_file", "edit_file"].includes(call.function.name)) failedEdit = true;
                    if (call.function.name === "bash") failedBuild = true;
                    history.push({ role: "tool", tool_call_id: call.id, content: "Invalid JSON arguments. Retry with valid JSON." });
                    pendingCalls = pendingCalls.filter((id) => id !== call.id);
                    continue;
                }
                // One call can carry several actions; each runs and shows as its own.
                const steps = chain(call.function.name, args);
                const texts = [];
                const pictures = [];
                for (const [n, { name, args }] of steps.entries()) {
                    const say = (text) => texts.push(steps.length > 1 ? `[${describe(name, args).label} ${name === "render" ? "" : describe(name, args).detail}]\n`.replace(" ]", "]") + text : text);
                    // A batched render must never present stale exports as the new build.
                    const building = name === "bash" && /\bmodel\.py\b/.test(args.command);
                    if ((failedEdit && (building || (n && name === "bash"))) || ((failedEdit || failedBuild) && name === "render")) {
                        say("Skipped because the preceding edit or build failed. Fix it and retry.");
                        continue;
                    }
                    const phase = phaseFor(name, args);
                    if (message.content?.trim()) announced.add(phase);
                    else announce(phase);
                    const info = describe(name, args);
                    const item = push({ id: uid(), kind: "tool", name, label: info.label, detail: info.detail, status: "running", args: summarizeArgs(name, args) });
                    ctx.onTool?.(name, args);
                    let result;
                    const ran = Date.now();
                    try {
                        // Live simulation progress (polled about twice a second by the bash tool).
                        const onProgress = (progress) => patch(item, { progress });
                        result = await runTool(name, args, name === "bash" ? { ...ctx, onProgress } : ctx);
                    } catch (error) {
                        if (signal.aborted) throw error;
                        result = { text: `Tool error: ${error.message}`, ok: false };
                    }
                    const ms = Date.now() - ran;
                    totals.tool_ms += ms;
                    if (["write_file", "edit_file"].includes(name) && !result.ok) failedEdit = true;
                    if (building || (name === "bash" && steps.length > 1)) failedBuild = !result.ok;
                    const shown = [];
                    for (const im of result.images || []) {
                        const rel = store.saveImage(projectId, im.buffer);
                        shown.push(rel);
                        pictures.push({ type: "text", text: im.caption }, { type: "image_url", image_url: { url: "panda:" + rel } });
                    }
                    // A build whose parts came out far from the plan says so, so the drift is a decision, not an accident.
                    if (building) failedBuilds = result.ok ? 0 : failedBuilds + 1;
                    if (building && result.ok) {
                        builtThisTurn = true;
                        failingChecks = readRequirements(dir).some((r) => r.passed === false && !failingBefore.has(r.name)) ? failingChecks + 1 : 0;
                        const drift = planDeviation(ctx.currentPlan?.(), readManifest(dir));
                        if (drift.length) result = { ...result, text: result.text + `\n\nPlan check: ${drift.join("; ")}. If that is intended, call plan_parts again with the new sizes; otherwise fix the model.` };
                    }
                    patch(item, { status: result.ok ? "done" : "failed", output: result.text.slice(0, 6000), images: shown, ms });
                    if (shown.length) ctx.onImage?.(name, shown.at(-1), [info.label, info.detail].filter(Boolean).join(" "));
                    if (building && result.ok) {
                        ctx.onBuild?.(intent);
                        // Each caption belongs to one build; a later rebuild without new words shows only what changed.
                        intent = "";
                    }
                    say(result.text);
                    if (name === "browser_open" && store.meta(projectId).title.match(/^[\w.-]+\.\w+$/) && ctx.browser.lastDigest?.title) {
                        store.update(projectId, { title: ctx.browser.lastDigest.title.replace(/\s*[-|–].*$/, "").slice(0, 60) || ctx.browser.lastDigest.title.slice(0, 60) });
                        emit({ kind: "meta", meta: store.meta(projectId) });
                    }
                }
                // Images stay inside the result: a user message in the middle of a turn can cost
                // Gemini's cache (see withReasoning in llm.js).
                const text = texts.join("\n\n");
                history.push({ role: "tool", tool_call_id: call.id, content: pictures.length ? [{ type: "text", text }, ...pictures] : text });
                pendingCalls = pendingCalls.filter((id) => id !== call.id);
            }
            pendingCalls = null;
            persistCost();
            save();
        }
    } catch (error) {
        if (pendingCalls?.length)
            for (const id of pendingCalls) history.push({ role: "tool", tool_call_id: id, content: "Cancelled by the user." });
        for (const item of timeline) if (item.kind === "tool" && item.status === "running") patch(item, { status: "cancelled" });
        for (const item of timeline) if ((item.kind === "assistant" || item.kind === "thinking") && item.streaming) patch(item, { streaming: false, ...(item.kind === "thinking" ? { seconds: Math.max(1, Math.round((Date.now() - item.started) / 1000)) } : {}) });
        for (const item of timeline.filter((i) => i.kind === "assistant" && !i.text?.trim())) {
            timeline.splice(timeline.indexOf(item), 1);
            emit({ kind: "remove", id: item.id });
        }
        if (signal.aborted) push({ id: uid(), kind: "note", text: "Stopped." });
        else push({ id: uid(), kind: "error", text: error.message });
    }
    const last = history.at(-1);
    if (last?.role === "assistant" && last.tool_calls?.length) {
        // A stop between the reply and its tools: close the calls so the next turn is valid.
        for (const c of last.tool_calls) history.push({ role: "tool", tool_call_id: c.id, content: "Cancelled by the user." });
    }
    // Steering the model never read (a stop, an error or the budget) stays in
    // the history, so the next message in this chat carries it.
    drainSteering("held");
    if (inbox) {
        inbox.deliver = null;
        inbox.closed = true;
    }
    persistCost();
    // The measured checks close every turn that rebuilt the model, whatever the reply says.
    if (builtThisTurn && !signal.aborted) {
        const checks = readRequirements(dir);
        const warnings = readWarnings(dir);
        if (checks.length || warnings.length) push({ id: uid(), kind: "checks", items: checks, warnings });
    }
    push({
        id: uid(), kind: "turn", time: Date.now(), effort,
        model, builder: model,
        ...(route.reason ? { auto: { reason: route.reason, first: route.model, ...(handedOver ? { handedOver } : {}) } } : {}),
        ...totals, seconds: Math.round((Date.now() - started) / 1000),
        trimmed: boundary,
    });
    store.update(projectId, {});
    save();
    try {
        store.updateThread?.(projectId, tid, { ratio, files: store.hashFiles(dir) });
    } catch {}
    return totals;
}

// A short description of an attached file for the model. STEP files are opened
// in the sandbox right away so the agent starts with their size and holes.
const SOLID_EXT = new Set([".iges", ".igs", ".brep", ".brp", ".fcstd"]);
const MESH_EXT = new Set([".3mf", ".obj", ".ply", ".glb", ".gltf", ".off"]);

// Other tools' files are converted in the sandbox: solids to STEP, meshes to STL.
async function convertAttachment(dir, refName, ctx, signal, push) {
    if (!ctx.sandbox?.run) return null;
    const q = refName.replace(/'/g, "");
    const r = await ctx.sandbox.run(dir, `python -W ignore -m convert import '${q}' 2>&1 | tail -20`, { timeoutMs: 120000, signal, onOutput: null });
    let info = null;
    try {
        info = JSON.parse(r.output.trim().split("\n").reverse().find((l) => l.startsWith("{")) || "null");
    } catch {}
    if (!info) return { ok: false, error: r.output.trim().slice(-200) || "conversion failed" };
    if (info.ok) {
        info.file = path.relative(dir, path.resolve(dir, info.file)).replace(/\\/g, "/");
        push({ id: uid(), kind: "tool", name: "bash", label: "Opening", detail: `converted ${refName}`, status: "done", output: `${info.file}: ${info.summary}` });
    }
    return info;
}

async function attachmentNote(dir, { refName, ext }, ctx, signal, push) {
    if (ext === ".pdf") return `Attached PDF saved as ${refName}. Render its pages with fitz and read them with view_image (datasheet, drawing or spec).`;
    if (ext === ".dxf") return `Attached DXF saved as ${refName}. Read it with ezdxf (units are usually mm) to get exact outlines and hole positions.`;
    if (ext === ".svg") return `Attached SVG saved as ${refName}. Read outlines with build123d import_svg (check its scale: SVG units are often px at 96 per inch, so 1 px = 0.2646 mm) to sketch, extrude or engrave them.`;
    const meshUse = (file) => `Inspect it with trimesh (bounds, sections). To show it in the design: from panda import load_mesh; ref = load_mesh("${file}") gives a solid (one flat face per triangle) to move into place and export(ref, "<name>", reference=True). Do not reshape the mesh itself; model new parts around it.`;
    if (ext === ".stl") return `Attached STL mesh saved as ${refName}. ${meshUse(refName)}`;
    if (MESH_EXT.has(ext)) {
        const info = await convertAttachment(dir, refName, ctx, signal, push);
        if (!info?.ok) return `Attached mesh saved as ${refName}, but it could not be converted (${info?.error || "no sandbox"}). Try loading it with trimesh.`;
        return `Attached ${ext.slice(1).toUpperCase()} mesh saved as ${refName} and converted to ${info.file} (${info.summary}). ${meshUse(info.file)}`;
    }
    if (SOLID_EXT.has(ext)) {
        const info = await convertAttachment(dir, refName, ctx, signal, push);
        if (!info?.ok) return `Attached ${ext.slice(1).toUpperCase()} file saved as ${refName}, but it could not be opened (${info?.error || "no sandbox"}). Ask the user for a STEP export instead.`;
        refName = info.file;
    }
    let summary = "";
    if (ctx.sandbox?.run) {
        const q = refName.replace(/'/g, "");
        const r = await ctx.sandbox.run(dir, `python -W ignore -c "from panda import load_step, holes; s = load_step('${q}'); holes(s)" 2>&1 | head -40`, { timeoutMs: 90000, signal, onOutput: null });
        summary = r.output.trim().split("\n").filter((l) => l.startsWith("[")).join("\n");
        if (summary) push({ id: uid(), kind: "tool", name: "bash", label: "Reading", detail: `opened ${refName}`, status: "done", output: summary });
    }
    return (
        `Attached ${SOLID_EXT.has(ext) ? ext.slice(1).toUpperCase() + " model, converted to STEP," : "STEP model"} saved as ${refName}. It is existing geometry to design around (a motor, extrusion, board, enclosure or mating part). ` +
        `In model.py: from panda import load_step, holes; ref = load_step("${refName}"), move it into the design's frame if needed, and export(ref, "<name>", reference=True). ` +
        `Take mating dimensions (hole positions, bores, faces) from it with holes(ref) and bounding boxes, not from photos.` +
        (summary ? `\nWhat it contains:\n${summary}` : "")
    );
}

function summarizeArgs(name, args) {
    if (name === "write_file") return { path: args.path, content: String(args.content || "").slice(0, 20000) };
    if (name === "edit_file") return { path: args.path, edits: (args.edits || []).slice(0, 10) };
    if (name === "bash") return { command: args.command };
    return args;
}

// Fallback for models that return bare tool calls. These lines stay out
// of the model context and cost no extra round trips.
function phaseFor(name, args) {
    if (name === "web_search" || name.startsWith("browser_") || name === "download")
        return "I’ll look for reference images and dimensions to guide the design.";
    if (name === "skill") return "I’ll read the modeling guide for this kind of shape before building it.";
    if (name === "rectify" || name === "compare") return "I’ll measure the photos at true scale and check the model against them.";
    if (name === "view_image") return "I’ll inspect the image for details that affect the shape and fit.";
    if (name === "write_file" || name === "edit_file") {
        if (String(args.path).endsWith("notes.md")) return "I’ll record the dimensions and plan how the parts fit together.";
        if (/(^|\/)(model|params)\.py$|(^|\/)parts\/[^/]+\.py$/.test(String(args.path))) return name === "edit_file"
            ? "I’ll adjust the model and check the result."
            : "I’ll build the geometry from the design dimensions.";
    }
    if (name === "render") return "I’ll inspect the rendered views for shape and fit issues.";
}
