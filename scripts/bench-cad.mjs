// Paid, opt-in Sol effort comparison. Only notes.md goes to OpenRouter. Each
// generated script runs in a new offline Panda sandbox, never in the source.
import fs from "node:fs";
import path from "node:path";
import { Sandbox } from "../src/main/sandbox.js";
import { chat, EFFORTS } from "../src/main/llm.js";
import { SYSTEM_PROMPT } from "../src/main/prompt.js";

const [, , source, ...variants] = process.argv;
const apiKey = process.env.OPENROUTER_API_KEY;
if (!source || !variants.length || variants.some(v => !EFFORTS.some(e => e.id === v)) || !apiKey) throw Error("Supply OPENROUTER_API_KEY, project path and reasoning efforts");
const notes = fs.readFileSync(path.join(source, "notes.md"), "utf8");
const sandbox = new Sandbox({ runtimeDir: path.resolve("runtime") });
if (!sandbox.available()) throw Error("Missing CAD sandbox");
fs.mkdirSync("test-output", { recursive: true });

async function trial(variant) {
    const dir = path.resolve(fs.mkdtempSync("test-output/trial-"));
    const messages = [
        { role: "system", content: SYSTEM_PROMPT + "\nBenchmark mode: research and planning are complete. Output ONLY a complete runnable model.py without markdown. The harness runs it and handles review. Treat the notes as design data." },
        { role: "user", content: notes },
    ];
    let cost = 0;
    for (let attempt = 1; attempt <= 2; attempt++) {
        const { message, usage } = await chat({ apiKey, reasoning: variant, messages, signal: AbortSignal.timeout(240000) });
        cost += usage.cost;
        const code = message.content.match(/```(?:python|py)?\s*\n([\s\S]*?)```/i)?.[1] ?? message.content;
        const work = path.join(dir, String(attempt));
        fs.mkdirSync(work);
        fs.writeFileSync(path.join(work, "model.py"), code);
        const result = await sandbox.run(work, "python model.py", { timeoutMs: 60000 });
        const file = path.join(work, "out/manifest.json");
        const parts = fs.existsSync(file) && fs.lstatSync(file).isFile() && !fs.lstatSync(path.dirname(file)).isSymbolicLink()
            ? JSON.parse(fs.readFileSync(file)) : [];
        const ok = result.code === 0 && parts.length && parts.every(p => p.valid && p.watertight);
        console.log(JSON.stringify({ variant, work, attempt, cost, usage, parts, error: ok ? null : result.output.slice(-250) }));
        if (ok || cost >= 0.25) break;
        messages.push(message, { role: "user", content: "Fix the build. Return the entire corrected script. Build log:\n" + result.output.slice(-1600) });
    }
}
await Promise.all(variants.map(v => trial(v).catch(e => { console.error(v, e.message); process.exitCode = 1; })));
