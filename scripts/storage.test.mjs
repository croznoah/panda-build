import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { DatabaseSync } from "node:sqlite";
import { writeSafe, readState, isObject } from "../src/main/files.js";
import { Store } from "../src/main/store.js";
import { readRevisions } from "../src/main/revisions.js";

const tempDir = (t) => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-storage-"));
    t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
    t.mock.method(console, "error", () => {});
    return dir;
};
const cutInHalf = (file) => fs.truncateSync(file, Math.floor(fs.statSync(file).size / 2));
const keptOf = (dir, name) => fs.readdirSync(dir).filter((f) => f.startsWith(name + ".damaged-"));
const pause = () => new Promise((r) => setTimeout(r, 3)); // versions are named by the millisecond
const user = (text, time = 1) => ({ id: "u" + time, kind: "user", text, time });

test("a save that fails leaves the old contents and no temporary file", (t) => {
    const dir = tempDir(t);
    const file = path.join(dir, "a.json");
    writeSafe(file, "one");
    const fail = t.mock.method(fs, "fsyncSync", () => { throw Object.assign(Error("disk full"), { code: "ENOSPC" }); });
    assert.throws(() => writeSafe(file, "two"), /disk full/);
    fail.mock.restore();
    assert.equal(fs.readFileSync(file, "utf8"), "one");
    assert.deepEqual(fs.readdirSync(dir), ["a.json"]);
});

test("damaged state files are kept; missing and unreadable ones are not treated as damaged", (t) => {
    const dir = tempDir(t);
    const file = path.join(dir, "settings.json");
    assert.equal(readState(file, isObject), undefined);
    fs.writeFileSync(file, '{"apiKey": "k');
    assert.equal(readState(file, isObject), undefined);
    const [kept] = keptOf(dir, "settings");
    assert.equal(fs.readFileSync(path.join(dir, kept), "utf8"), '{"apiKey": "k');
    fs.writeFileSync(file, "{}");
    const read = t.mock.method(fs, "readFileSync", () => { throw Object.assign(Error("io"), { code: "EIO" }); });
    assert.throws(() => readState(file, isObject), /io/);
    read.mock.restore();
    assert.equal(fs.readFileSync(file, "utf8"), "{}");
});

test("a design with a damaged project.json stays in Drive with its chats", (t) => {
    const store = new Store(tempDir(t));
    const { id, dir } = store.create("Bracket");
    const [thread] = store.threads(id);
    store.save(id, { history: [], timeline: [user("make a hook")] }, thread.id);
    store.updateThread(id, thread.id, { title: "make a hook" });
    cutInHalf(path.join(dir, ".panda", "project.json"));
    const [found, ...rest] = store.list();
    assert.equal(rest.length, 0);
    assert.equal(found.title, "Make a hook");
    assert.equal(store.list()[0].id, found.id, "the new id is saved");
    assert.equal(store.load(found.id).timeline[0].text, "make a hook");
    assert.equal(keptOf(path.join(dir, ".panda"), "project").length, 1);
});

test("damaged version and revision lists are rebuilt from the saved versions", async (t) => {
    const store = new Store(tempDir(t));
    const { id, dir } = store.create("Bracket");
    fs.mkdirSync(path.join(dir, "out"));
    for (const size of [10, 20]) {
        fs.writeFileSync(path.join(dir, "out", "manifest.json"), JSON.stringify([{ name: "arm", size: [size, 1, 1], volume_cm3: size }]));
        store.snapshot(id, "Size " + size);
        await pause();
    }
    const before = store.versions(id);
    const revisions = readRevisions(dir);
    assert.equal(revisions.parts.arm.rev, "B");
    cutInHalf(path.join(dir, ".panda", "versions", "index.json"));
    cutInHalf(path.join(dir, ".panda", "revisions.json"));
    assert.deepEqual(store.versions(id).map((v) => [v.id, v.hash, v.parts]), before.map((v) => [v.id, v.hash, v.parts]));
    assert.equal(store.snapshot(id, "Nothing changed"), null);
    const rebuilt = readRevisions(dir).parts.arm;
    assert.deepEqual([rebuilt.number, rebuilt.rev, rebuilt.history.map((h) => h.version)], [revisions.parts.arm.number, "B", before.map((v) => v.id)]);
});

test("saving a chat writes only what changed, and shortens it when entries go", (t) => {
    const store = new Store(tempDir(t));
    const { id, dir } = store.create("Bracket");
    const [{ id: tid }] = store.threads(id);
    const timeline = [user("hi"), { id: "a", kind: "assistant", text: "one" }, { id: "b", kind: "tool" }];
    store.save(id, { timeline }, tid);
    const db = new DatabaseSync(path.join(dir, ".panda", "chats.db"));
    db.exec("CREATE TABLE log (n INTEGER); CREATE TRIGGER seen AFTER UPDATE ON timeline BEGIN INSERT INTO log VALUES (new.n); END;");
    timeline[1].text = "two";
    store.save(id, { timeline }, tid);
    assert.deepEqual(db.prepare("SELECT n FROM log").all().map((r) => r.n), [1]);
    db.close();
    timeline.pop();
    store.save(id, { timeline }, tid);
    assert.deepEqual(store.load(id, tid).timeline, timeline);
});

test("a deleted chat leaves nothing in the file and a late save does not bring it back", (t) => {
    const store = new Store(tempDir(t));
    const { id, dir } = store.create("Bracket");
    const [{ id: tid }] = store.threads(id);
    const lists = { history: [{ role: "user", content: "secret-words " + "x".repeat(9000) }], timeline: [user("secret-words")] };
    store.save(id, lists, tid);
    const file = path.join(dir, ".panda", "chats.db");
    assert.ok(fs.readFileSync(file).includes("secret-words"));
    store.deleteThread(id, tid);
    store.save(id, lists, tid);
    assert.ok(!fs.readFileSync(file).includes("secret-words"));
    assert.ok(!store.threads(id).some((x) => x.id === tid));
});

test("a damaged chat database is kept and the design still opens", (t) => {
    const store = new Store(tempDir(t));
    const { id, dir } = store.create("Bracket");
    const file = path.join(dir, ".panda", "chats.db");
    fs.writeFileSync(file, "not a database, but long enough to look at".repeat(200));
    assert.deepEqual(store.load(id).timeline, []);
    assert.equal(keptOf(path.join(dir, ".panda"), "chats").length, 1);
});

test("chats from a newer version of the app are refused, not touched", (t) => {
    const store = new Store(tempDir(t));
    const { id, dir } = store.create("Bracket");
    const db = new DatabaseSync(path.join(dir, ".panda", "chats.db"));
    db.exec("PRAGMA user_version = 99");
    db.close();
    assert.throws(() => store.load(id), /newer version/);
    assert.deepEqual(keptOf(path.join(dir, ".panda"), "chats"), []);
});

test("a copied design has its own copy of the chats", (t) => {
    const store = new Store(tempDir(t));
    const { id } = store.create("Bracket");
    const [{ id: tid }] = store.threads(id);
    store.save(id, { history: [{ role: "user", content: "hi" }], timeline: [user("hi")] }, tid);
    const copy = store.copy(id);
    store.save(copy.id, { timeline: [user("hi"), user("only here", 2)] }, tid);
    assert.equal(store.load(copy.id, tid).history[0].content, "hi");
    assert.equal(store.load(id, tid).timeline.length, 1);
});
