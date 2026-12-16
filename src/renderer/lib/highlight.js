// Syntax highlighting and JSON formatting for the Files tab. Runs in source.worker.js, so
// large files never block the window. Only the languages a design folder is likely to hold.
import hljs from "highlight.js/lib/core";
import python from "highlight.js/lib/languages/python";
import javascript from "highlight.js/lib/languages/javascript";
import typescript from "highlight.js/lib/languages/typescript";
import json from "highlight.js/lib/languages/json";
import markdown from "highlight.js/lib/languages/markdown";
import bash from "highlight.js/lib/languages/bash";
import css from "highlight.js/lib/languages/css";
import xml from "highlight.js/lib/languages/xml";
import yaml from "highlight.js/lib/languages/yaml";
import ini from "highlight.js/lib/languages/ini";
import gcode from "highlight.js/lib/languages/gcode";
import cpp from "highlight.js/lib/languages/cpp";
import c from "highlight.js/lib/languages/c";
import rust from "highlight.js/lib/languages/rust";
import sql from "highlight.js/lib/languages/sql";
import diff from "highlight.js/lib/languages/diff";

for (const [name, lang] of Object.entries({ python, javascript, typescript, json, markdown, bash, css, xml, yaml, ini, gcode, cpp, c, rust, sql, diff }))
    hljs.registerLanguage(name, lang);

const BY_EXT = {
    py: "python", pyw: "python", pyi: "python",
    js: "javascript", mjs: "javascript", cjs: "javascript", jsx: "javascript",
    ts: "typescript", tsx: "typescript", mts: "typescript",
    json: "json", geojson: "json", jsonl: "json", ipynb: "json",
    md: "markdown", markdown: "markdown", mdown: "markdown",
    sh: "bash", bash: "bash", zsh: "bash",
    css: "css",
    html: "xml", htm: "xml", xml: "xml", svg: "xml", svelte: "xml", urdf: "xml", sdf: "xml",
    yml: "yaml", yaml: "yaml",
    toml: "ini", ini: "ini", cfg: "ini", conf: "ini",
    gcode: "gcode", gco: "gcode", nc: "gcode", ngc: "gcode",
    c: "c", h: "c", cpp: "cpp", cc: "cpp", hpp: "cpp", ino: "cpp", scad: "cpp",
    rs: "rust",
    sql: "sql",
    diff: "diff", patch: "diff",
};
const HIGHLIGHT_LIMIT = 1_500_000; // characters: past this, plain text keeps the tab responsive

const extOf = (path) => String(path).split("/").pop().split(".").pop().toLowerCase();

/** The highlight.js language for a file path, or null for plain text. */
export function languageOf(path) {
    return BY_EXT[extOf(path)] || null;
}

/** True for files that are JSON and can be reformatted for reading. */
export const isJson = (path) => ["json", "geojson", "ipynb"].includes(extOf(path));

/** Highlighted HTML for the whole text, or null when it is plain text or too large to colour. */
export function highlight(text, path) {
    const language = languageOf(path);
    if (!language || text.length > HIGHLIGHT_LIMIT) return null;
    try {
        return hljs.highlight(text, { language, ignoreIllegals: true }).value;
    } catch {
        return null;
    }
}

/**
 * Pretty-print JSON for reading. Objects open one key per line, but short objects and lists of
 * plain values stay on one line, and long lists of numbers wrap like a paragraph, so a minified
 * file of mesh data turns into a readable page rather than one number per line.
 * Returns null when the text isn't valid JSON.
 */
export function formatJson(text) {
    let value;
    try {
        value = JSON.parse(text);
    } catch {
        return null;
    }
    const WIDTH = 100;
    const plain = (v) => v === null || typeof v !== "object";
    const out = (v, pad) => {
        if (plain(v)) return JSON.stringify(v);
        const inner = pad + "  ";
        if (Array.isArray(v)) {
            if (!v.length) return "[]";
            if (v.every(plain)) {
                const items = v.map((x) => JSON.stringify(x));
                const one = "[" + items.join(", ") + "]";
                if (one.length + pad.length <= WIDTH) return one;
                const lines = [];
                let line = "";
                for (const item of items) {
                    if (line && inner.length + line.length + item.length + 2 > WIDTH) {
                        lines.push(inner + line + ",");
                        line = "";
                    }
                    line += (line ? ", " : "") + item;
                }
                lines.push(inner + line);
                return "[\n" + lines.join("\n") + "\n" + pad + "]";
            }
            return "[\n" + v.map((x) => inner + out(x, inner)).join(",\n") + "\n" + pad + "]";
        }
        const keys = Object.keys(v);
        if (!keys.length) return "{}";
        if (keys.every((k) => plain(v[k]))) {
            const one = "{" + keys.map((k) => JSON.stringify(k) + ": " + JSON.stringify(v[k])).join(", ") + "}";
            if (one.length + pad.length <= 80) return one;
        }
        return "{\n" + keys.map((k) => inner + JSON.stringify(k) + ": " + out(v[k], inner)).join(",\n") + "\n" + pad + "}";
    };
    return out(value, "");
}

/**
 * Split highlighted HTML into lines. Tokens that span lines (docstrings, block comments) are
 * closed at each line end and reopened on the next, so any run of lines is valid HTML on its own.
 */
export function splitHtmlLines(html) {
    const lines = [];
    let open = [];
    for (const raw of html.split("\n")) {
        let line = open.join("") + raw;
        for (const tag of raw.match(/<span[^>]*>|<\/span>/g) || []) {
            if (tag === "</span>") open.pop();
            else open.push(tag);
        }
        lines.push(line + "</span>".repeat(open.length));
    }
    return lines;
}
