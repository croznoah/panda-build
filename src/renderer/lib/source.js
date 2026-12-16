// Client for source.worker.js. One worker is shared; a newer request supersedes older ones.
let worker = null;
let seq = 0;
const pending = new Map();

/**
 * Format, highlight and cut a file into blocks of lines in the background. onDone receives
 * { blocks: [{ start, count, text, html }], lines, widest, formatted }; each block has html
 * when the file was coloured, text otherwise. Returns a function that cancels the callback.
 */
export function prepare(text, path, { raw = false, onDone }) {
    // Still busy with a file nobody is looking at any more: drop it rather than wait.
    if (worker && pending.size) {
        worker.terminate();
        worker = null;
        pending.clear();
    }
    if (!worker) {
        worker = new Worker(new URL("./source.worker.js", import.meta.url), { type: "module" });
        worker.onmessage = ({ data }) => {
            const job = pending.get(data.id);
            pending.delete(data.id);
            if (job && !job.cancelled) job.onDone(data);
        };
    }
    const id = ++seq;
    const job = { onDone, cancelled: false };
    pending.set(id, job);
    worker.postMessage({ id, text, path, raw });
    return () => (job.cancelled = true);
}
