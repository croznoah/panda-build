// Saving and reading the app's own state files. A save replaces the file in one
// step, so a crash or a full disk leaves the old contents instead of half a file.
// A file that is damaged anyway is renamed and kept, never read as empty and
// then overwritten.
import fs from "node:fs";
import path from "node:path";

// Windows refuses to replace a file that a virus scanner or sync client has open for a moment.
const BUSY = new Set(["EPERM", "EACCES", "EBUSY"]);
function replace(from, to) {
    for (let attempt = 1; ; attempt++) {
        try {
            return fs.renameSync(from, to);
        } catch (error) {
            if (process.platform !== "win32" || attempt > 6 || !BUSY.has(error.code)) throw error;
            Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, attempt * 15);
        }
    }
}

/** Write a file in one step: all of it, on disk, or the old contents stay. */
export function writeSafe(file, data, { mode = 0o666 } = {}) {
    const tmp = `${file}.${process.pid}.tmp`;
    try {
        const fd = fs.openSync(tmp, "w", mode);
        try {
            fs.writeFileSync(fd, data);
            fs.fsyncSync(fd);
        } finally {
            fs.closeSync(fd);
        }
        replace(tmp, file);
    } catch (error) {
        fs.rmSync(tmp, { force: true });
        throw error;
    }
}

export const writeJson = (file, value, options) => writeSafe(file, JSON.stringify(value, null, 1), options);

/** Rename a damaged file out of the way, keeping its contents. Returns its new path. */
export function setAside(file) {
    const { dir, name, ext } = path.parse(file);
    let kept;
    for (let n = 0; !kept || fs.existsSync(kept); n++) kept = path.join(dir, `${name}.damaged-${Date.now() + n}${ext}`);
    replace(file, kept);
    console.error(`Damaged: ${file} (kept as ${path.basename(kept)})`);
    return kept;
}

/**
 * Read a state file: its value, or undefined when there is none. A damaged file
 * (not JSON, or not what valid() expects) is set aside and replaced with what
 * recover() can rebuild. Other read errors are thrown: the file may be fine.
 */
export function readState(file, valid, recover = () => undefined) {
    let text;
    try {
        text = fs.readFileSync(file, "utf8");
    } catch (error) {
        if (error.code === "ENOENT" || error.code === "ENOTDIR") return undefined;
        throw error;
    }
    try {
        const value = JSON.parse(text);
        if (valid(value)) return value;
    } catch {}
    setAside(file);
    const value = recover();
    if (value !== undefined) writeJson(file, value);
    return value;
}

export const isObject = (value) => !!value && typeof value === "object" && !Array.isArray(value);
