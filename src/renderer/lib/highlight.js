// Syntax highlighting for the Files tab. Only the languages a design folder is likely to hold.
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

for (const [name, lang] of Object.entries({ python, javascript, typescript, json, markdown, bash, css, xml, yaml, ini })) hljs.registerLanguage(name, lang);

const BY_EXT = {
    py: "python", pyw: "python",
    js: "javascript", mjs: "javascript", cjs: "javascript", jsx: "javascript",
    ts: "typescript", tsx: "typescript",
    json: "json", geojson: "json",
    md: "markdown", markdown: "markdown", mdown: "markdown",
    sh: "bash", bash: "bash", zsh: "bash",
    css: "css",
    html: "xml", htm: "xml", xml: "xml", svg: "xml", svelte: "xml",
    yml: "yaml", yaml: "yaml",
    toml: "ini", ini: "ini", cfg: "ini", conf: "ini",
};
const LIMIT = 400_000; // characters: past this, plain text keeps the tab fast

/** The highlight.js language for a file path, or null for plain text. */
export function languageOf(path) {
    return BY_EXT[String(path).split(".").pop().toLowerCase()] || null;
}

/**
 * Highlight text and return one HTML string per line (for the line-numbered view), or null when
 * the file is plain text. Tokens that span lines (docstrings, block comments) are closed at
 * each line end and reopened on the next, so every line is valid HTML on its own.
 */
export function highlightLines(text, path) {
    const language = languageOf(path);
    if (!language || text.length > LIMIT) return null;
    let html;
    try {
        html = hljs.highlight(text, { language, ignoreIllegals: true }).value;
    } catch {
        return null;
    }
    const lines = [];
    let open = [];
    for (const raw of html.split("\n")) {
        let line = open.join("") + raw;
        for (const tag of raw.match(/<span[^>]*>|<\/span>/g) || []) {
            if (tag === "</span>") open.pop();
            else open.push(tag);
        }
        line += "</span>".repeat(open.length);
        lines.push(line);
    }
    return lines;
}
