import test from "node:test";
import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { simulationSuggestions } from "../src/main/simulation-suggestions.js";
import { TITLE_MODEL, designName, loadContextWindows, setApiBase } from "../src/main/llm.js";

const items = [
    { type: "Static", label: "How much will the mounting plate bend when pulled?", prompt: "Measure bending around the mounting holes." },
    { type: "Fatigue", label: "Could repeated closing cause the bar to crack?", prompt: "Estimate fatigue from repeated closing." },
    { type: "Impact", label: "What happens when the bar hits the housing?", prompt: "Simulate impact against the housing." },
];
const request = { part: "bar", revision: "v1", preview: "data:image/png;base64,YQ==", previousRuns: [{ type: "Static" }] };
const answer = content => Response.json({ choices: [{ message: { content } }] });

async function project(t) {
    const dir = await mkdtemp(path.join(tmpdir(), "panda-suggestions-"));
    t.after(() => rm(dir, { recursive: true, force: true }));
    await mkdir(path.join(dir, "out"));
    await writeFile(path.join(dir, "out/manifest.json"), JSON.stringify([
        { name: "bar", material: "PETG", size: [44, 18, 17], print_matrix: [1, 2] },
        { name: "housing" }, { name: "desk", reference: true },
    ]));
    await writeFile(path.join(dir, "notes.md"), "Latch for a drawer");
    return { dir, id: dir, title: "Drawer latch" };
}

test("Luna gets compact part context and shares requests until the design changes", async t => {
    const meta = await project(t);
    const calls = [];
    t.mock.method(globalThis, "fetch", async (url, options) => {
        if (url.endsWith("/models")) return Response.json({ data: [
            { id: TITLE_MODEL, architecture: { input_modalities: ["text", "image"] } },
        ] });
        calls.push(JSON.parse(options.body));
        return answer(JSON.stringify(items));
    });
    await loadContextWindows();
    const suggest = changes => simulationSuggestions(meta, { ...request, ...changes }, "key");
    assert.deepEqual(await Promise.all([suggest(), suggest()]), [items, items]);
    assert.deepEqual(await suggest(), items);
    assert.equal(calls.length, 1);
    assert.equal(calls[0].model, TITLE_MODEL);
    const [text, image] = calls[0].messages[1].content;
    assert.equal(image.image_url.url, request.preview);
    const summary = JSON.parse(text.text);
    assert.deepEqual(summary.selected, { name: "bar", material: "PETG", dimensions_mm: [44, 18, 17] });
    assert.equal(summary.assembly[0].name, "housing");
    assert.equal(summary.notes, "Latch for a drawer");
    assert.deepEqual(summary.previousRuns, request.previousRuns);
    await suggest({ revision: "v2" });
    await suggest({ part: "housing" });
    await writeFile(path.join(meta.dir, "notes.md"), "Latch for a door");
    await suggest();
    assert.equal(calls.length, 4);
});

test("unavailable or invalid advice falls back and can be retried on a text-only gateway", async t => {
    const meta = await project(t);
    setApiBase("https://gateway.example");
    t.after(() => setApiBase(""));
    const replies = [null, "invalid", JSON.stringify([items[0], items[0], items[2]]),
        JSON.stringify([{ ...items[0], type: "Unknown" }, ...items.slice(1)]), JSON.stringify(items), "Drawer Latch"];
    const calls = [];
    t.mock.method(globalThis, "fetch", async (_, options) => {
        calls.push(JSON.parse(options.body).messages[1].content);
        const reply = replies.shift();
        if (!reply) throw new Error("offline");
        return answer(reply);
    });
    assert.equal(await simulationSuggestions(meta, request, ""), null);
    assert.equal(await simulationSuggestions(meta, { ...request, part: "desk" }, "key"), null);
    assert.equal(calls.length, 0);
    for (let i = 0; i < 4; i++) assert.equal(await simulationSuggestions(meta, request, "key"), null);
    assert.deepEqual(await simulationSuggestions(meta, request, "key"), items);
    assert.equal(await designName({ apiKey: "key", text: "Make a drawer latch" }), "Drawer Latch");
    assert.ok(calls.every(value => typeof value === "string"));
});
