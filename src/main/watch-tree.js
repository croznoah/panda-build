// Watch a folder tree for changes, one watcher per folder. Node's recursive fs.watch on
// Linux stops reporting a folder once it has been deleted and made again a few times, and
// every model run does that to out/. Here a folder that reappears gets a fresh watcher.
import fs from "node:fs";
import path from "node:path";

/**
 * onChange(rel) gets each changed path relative to root, with "/" separators.
 * skip(rel) leaves a folder (and everything in it) unwatched.
 */
export function watchTree(root, onChange, skip = () => false) {
    const watched = new Map(); // rel folder -> { watcher, ino }
    let closed = false;

    function drop(rel) {
        for (const [r, entry] of watched) {
            if (r === rel || r.startsWith(rel + "/")) {
                entry.watcher.close();
                watched.delete(r);
            }
        }
    }

    function add(rel) {
        if (closed || skip(rel)) return;
        const abs = path.join(root, rel);
        let st;
        try {
            st = fs.statSync(abs);
        } catch {
            return drop(rel);
        }
        if (!st.isDirectory()) return;
        const known = watched.get(rel);
        if (known?.ino === st.ino) return;
        if (known) drop(rel);
        let watcher;
        try {
            watcher = fs.watch(abs, (_event, name) => {
                const file = name ? (rel ? `${rel}/${name}` : String(name)) : rel;
                if (name && !skip(file)) add(file);
                onChange(file);
            });
        } catch {
            return;
        }
        watcher.on("error", () => drop(rel));
        watched.set(rel, { watcher, ino: st.ino });
        // Folders made before this watcher started would otherwise go unseen.
        let entries = [];
        try {
            entries = fs.readdirSync(abs, { withFileTypes: true });
        } catch {}
        for (const e of entries) if (e.isDirectory()) add(rel ? `${rel}/${e.name}` : e.name);
    }

    add("");
    return {
        close() {
            closed = true;
            for (const entry of watched.values()) entry.watcher.close();
            watched.clear();
        },
    };
}
