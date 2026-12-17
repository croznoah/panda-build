// A design's chats, in a SQLite database at .panda/chats.db inside its folder, so a
// design copied or moved by hand keeps them. Each chat (thread) has two lists:
// history (what the model is sent) and timeline (what the UI shows), one row an entry.
//
// The database is opened for each operation and closed again. That keeps the design's
// folder free to be moved, copied or put in the Trash (Windows refuses while a file in
// it is open), and the rollback journal leaves a single file between operations.
import fs from "node:fs";
import path from "node:path";
import { randomUUID } from "node:crypto";
import { DatabaseSync } from "node:sqlite";
import { setAside } from "./files.js";

const SCHEMA = 1;
const LISTS = ["history", "timeline"];
const FIELDS = ["id", "title", "created", "updated", "messages", "ratio", "files"];

export const newThreadId = () => "t" + Date.now().toString(36) + randomUUID().slice(0, 4);

/** Chat names start with a capital letter, also ones saved before this rule. */
export const capitalize = (text) => String(text || "").replace(/^\p{Ll}/u, (c) => c.toUpperCase());

/** A chat's name from its first message: the first line, with links shortened. The UI handles clipping. */
export function threadTitle(text) {
    const line = String(text || "")
        .split("\n")
        .map((l) => l.trim())
        .find(Boolean);
    if (!line) return "";
    const clean = line.replace(/https?:\/\/(?:www\.)?([^/\s]+)\S*/g, "$1").replace(/\s+/g, " ").trim();
    return capitalize(clean);
}

export const countMessages = (timeline) => timeline.filter((i) => i.kind === "user").length;

const databaseFile = (dir) => path.join(dir, ".panda", "chats.db");
// SQLITE_CORRUPT and SQLITE_NOTADB, also in their extended forms.
const isDamage = (error) => error?.code === "ERR_SQLITE_ERROR" && [11, 26].includes(error.errcode & 0xff);

function transaction(db, work) {
    db.exec("BEGIN IMMEDIATE");
    try {
        const result = work();
        db.exec("COMMIT");
        return result;
    } catch (error) {
        // SQLite has already rolled back after some errors (a full disk).
        if (db.isTransaction) db.exec("ROLLBACK");
        throw error;
    }
}

function open(dir) {
    const db = new DatabaseSync(databaseFile(dir), { timeout: 5000 });
    try {
        // Deleted messages are overwritten, not just unlinked: the app says they are gone for good.
        db.exec("PRAGMA journal_mode = DELETE; PRAGMA synchronous = FULL; PRAGMA secure_delete = ON; PRAGMA foreign_keys = ON;");
        const version = () => db.prepare("PRAGMA user_version").get().user_version;
        if (version() > SCHEMA) throw Error("This design's chats were saved by a newer version of Panda Build. Update the app to open them.");
        if (version() < SCHEMA)
            transaction(db, () => {
                if (version() === SCHEMA) return; // another process made it first
                db.exec(`
                    CREATE TABLE threads (
                        seq INTEGER PRIMARY KEY AUTOINCREMENT,
                        id TEXT NOT NULL UNIQUE,
                        title TEXT NOT NULL,
                        created INTEGER NOT NULL,
                        updated INTEGER NOT NULL,
                        messages INTEGER NOT NULL DEFAULT 0,
                        ratio REAL,
                        files TEXT
                    );
                    ${LISTS.map((list) => `CREATE TABLE ${list} (
                        thread INTEGER NOT NULL REFERENCES threads(seq) ON DELETE CASCADE,
                        n INTEGER NOT NULL,
                        data TEXT NOT NULL,
                        PRIMARY KEY (thread, n)
                    );`).join("\n")}
                    PRAGMA user_version = ${SCHEMA};
                `);
            });
        return db;
    } catch (error) {
        db.close();
        throw error;
    }
}

/** Run work(db) on the design's chats. A damaged database is set aside, and the design starts a new one. */
function withChats(dir, work) {
    const run = () => {
        const db = open(dir);
        try {
            return work(db);
        } finally {
            db.close();
        }
    };
    try {
        return run();
    } catch (error) {
        if (!isDamage(error)) throw error;
        setAside(databaseFile(dir));
        // The journal belongs to the damaged file and must not be applied to the new one.
        const journal = databaseFile(dir) + "-journal";
        if (fs.existsSync(journal)) setAside(journal);
        return run();
    }
}

// ---- Rows

const toThread = (row) => Object.fromEntries(FIELDS.filter((f) => row[f] !== null).map((f) => [f, f === "title" ? capitalize(row[f]) : row[f]]));
const allThreads = (db) => db.prepare("SELECT * FROM threads ORDER BY seq").all().map(toThread);
const seqOf = (db, tid) => db.prepare("SELECT seq FROM threads WHERE id = ?").get(tid)?.seq;

function insertThread(db, thread) {
    db.prepare(`INSERT INTO threads (${FIELDS.join(", ")}) VALUES (${FIELDS.map(() => "?").join(", ")})`).run(...FIELDS.map((f) => thread[f] ?? null));
}

const readList = (db, list, seq) => db.prepare(`SELECT data FROM ${list} WHERE thread = ? ORDER BY n`).all(seq).map((row) => JSON.parse(row.data));

/** Store a list, writing only the entries that changed since it was last saved. */
function writeList(db, list, seq, items) {
    const saved = db.prepare(`SELECT data FROM ${list} WHERE thread = ? ORDER BY n`).all(seq);
    const put = db.prepare(`INSERT INTO ${list} (thread, n, data) VALUES (?, ?, ?) ON CONFLICT (thread, n) DO UPDATE SET data = excluded.data`);
    items.forEach((item, n) => {
        const data = JSON.stringify(item);
        if (saved[n]?.data !== data) put.run(seq, n, data);
    });
    if (saved.length > items.length) db.prepare(`DELETE FROM ${list} WHERE thread = ? AND n >= ?`).run(seq, items.length);
}

// ---- What the store uses

/** Every chat of a design, oldest first. */
export const listThreads = (dir) => withChats(dir, allThreads);

export const addThread = (dir, thread) => withChats(dir, (db) => insertThread(db, thread));

/** Change a chat's title, counts or context usage. Returns the chat, or undefined if there is none. */
export function patchThread(dir, tid, patch) {
    const fields = FIELDS.filter((f) => f !== "id" && patch[f] !== undefined);
    return withChats(dir, (db) => {
        if (fields.length) db.prepare(`UPDATE threads SET ${fields.map((f) => `${f} = ?`).join(", ")} WHERE id = ?`).run(...fields.map((f) => patch[f]), tid);
        const row = db.prepare("SELECT * FROM threads WHERE id = ?").get(tid);
        return row && toThread(row);
    });
}

/** Remove a chat and its messages, leaving nothing of them in the file. */
export const removeThread = (dir, tid) =>
    withChats(dir, (db) => {
        db.prepare("DELETE FROM threads WHERE id = ?").run(tid);
        db.exec("VACUUM");
    });

/** A chat's { history, timeline }, empty if there is no such chat. */
export const readChat = (dir, tid) =>
    withChats(dir, (db) => {
        const seq = seqOf(db, tid);
        return Object.fromEntries(LISTS.map((list) => [list, seq === undefined ? [] : readList(db, list, seq)]));
    });

/** Save a chat's history, timeline or both, together. A chat deleted meanwhile is not brought back. */
export const saveChat = (dir, tid, lists) =>
    withChats(dir, (db) =>
        transaction(db, () => {
            const seq = seqOf(db, tid);
            if (seq === undefined) return;
            for (const list of LISTS) if (lists[list]) writeList(db, list, seq, lists[list]);
            if (!lists.timeline) return;
            const messages = countMessages(lists.timeline);
            db.prepare("UPDATE threads SET messages = ?, updated = ? WHERE seq = ? AND messages <> ?").run(messages, Date.now(), seq, messages);
        }),
    );
