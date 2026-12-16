// Copy benchmark designs into the app's projects folder so they open like any
// other design: files, built model, a History version and the conversation
// (Panda keeps its context, so a follow-up message continues the chat).
//   node scripts/import-bench.mjs "<title>" <bench case folder> [more "<title>" <folder> pairs]
// Projects go to $PANDA_PROJECTS, else ~/Documents/Panda Build (as the app).
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { randomUUID } from "node:crypto";
import { Store } from "../src/main/store.js";
import { describe } from "../src/main/tools.js";

const args = process.argv.slice(2);
if (!args.length || args.length % 2) throw Error('Usage: node scripts/import-bench.mjs "<title>" <case folder> ...');
const store = new Store(process.env.PANDA_PROJECTS || path.join(os.homedir(), "Documents", "Panda Build"));
const settings = (() => {
    try {
        return JSON.parse(fs.readFileSync(path.join(os.homedir(), ".config", "Panda Build", "settings.json"), "utf8"));
    } catch {
        return {};
    }
})();
const id8 = () => randomUUID().slice(0, 8);
const text = (content) => (typeof content === "string" ? content : (content || []).filter((c) => c.type === "text").map((c) => c.text).join("\n"));

// The visible chat, rebuilt from the model conversation.
function timelineOf(history, result, started) {
    const outputs = new Map(history.filter((m) => m.role === "tool").map((m) => [m.tool_call_id, text(m.content)]));
    const items = [];
    let first = true;
    for (const m of history) {
        if (m.role === "user") {
            if (!first) continue; // later user turns here are renders the harness attached
            first = false;
            items.push({ id: id8(), kind: "user", text: text(m.content), images: [], time: started });
        } else if (m.role === "assistant") {
            if (text(m.content).trim()) items.push({ id: id8(), kind: "assistant", text: text(m.content), streaming: false, progress: !!m.tool_calls?.length });
            for (const call of m.tool_calls || []) {
                let a = {};
                try {
                    a = JSON.parse(call.function.arguments || "{}");
                } catch {}
                const { label, detail } = describe(call.function.name, a) || {};
                items.push({ id: id8(), kind: "tool", name: call.function.name, label: label || call.function.name, detail: detail || "", status: "done", args: a, output: (outputs.get(call.id) || "").slice(0, 6000) });
            }
        }
    }
    items.push({ id: id8(), kind: "turn", time: started + result.seconds * 1000, effort: settings.effort || "medium", model: settings.model, builder: settings.model, cost: result.cost, steps: result.steps, seconds: result.seconds });
    return items;
}

for (let i = 0; i < args.length; i += 2) {
    const [title, src] = [args[i], path.resolve(args[i + 1])];
    const result = JSON.parse(fs.readFileSync(path.join(src, "bench-result.json"), "utf8"));
    const meta = store.create(title);
    for (const name of fs.readdirSync(src)) {
        if ([".panda", ".cache", "bench-result.json", "__pycache__"].includes(name)) continue;
        fs.cpSync(path.join(src, name), path.join(meta.dir, name), { recursive: true });
    }
    if (fs.existsSync(path.join(src, ".panda", "images"))) fs.cpSync(path.join(src, ".panda", "images"), path.join(meta.dir, ".panda", "images"), { recursive: true });
    const started = Date.now() - result.seconds * 1000;
    const tid = store.activeThread(meta.id).id;
    store.save(meta.id, { history: result.history, timeline: timelineOf(result.history, result, started) }, tid);
    store.updateThread(meta.id, tid, { title: text(result.history[0]?.content), files: store.hashFiles(meta.dir) });
    store.update(meta.id, { cost: result.cost || 0 });
    store.snapshot(meta.id, "Built", { kind: "turn", prompt: text(result.history[0]?.content), threadId: tid });
    console.log(`${title}: ${meta.dir}`);
}
