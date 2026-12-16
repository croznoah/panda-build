// Formats and highlights files for the Files tab off the main thread, and cuts them into
// blocks of lines so the panel can show the top at once and add the rest as it goes.
import { highlight, formatJson, isJson, splitHtmlLines } from "./highlight.js";

const BLOCK = 500; // lines per block

self.onmessage = ({ data: { id, text, path, raw } }) => {
    const formatted = !raw && isJson(path) ? formatJson(text) : null;
    const shown = formatted ?? text;
    const lines = shown.split("\n");
    let widest = 0;
    for (const line of lines) if (line.length > widest) widest = line.length;
    const html = highlight(shown, path);
    const coloured = html === null ? null : splitHtmlLines(html);
    const blocks = [];
    for (let start = 0; start < lines.length; start += BLOCK) {
        const end = Math.min(lines.length, start + BLOCK);
        blocks.push({
            start,
            count: end - start,
            text: coloured ? null : lines.slice(start, end).join("\n"),
            html: coloured ? coloured.slice(start, end).join("\n") : null,
        });
    }
    self.postMessage({ id, blocks, lines: lines.length, widest, formatted: formatted !== null });
};
