import { marked } from "marked";

// Project files and model output can include untrusted HTML. Display it
// literally, and never load external images as a side effect of previewing.
const escape = (text) => text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;");

export function md(text, imageSource) {
    const renderer = new marked.Renderer();
    // Scroll wide tables independently while retaining native table layout and alignment.
    const table = renderer.table;
    renderer.table = function (token) {
        return `<div class="md-table">${table.call(this, token)}</div>\n`;
    };
    renderer.html = ({ text }) => escape(text);
    renderer.link = function ({ href, tokens }) {
        const label = this.parser.parseInline(tokens);
        return /^https?:\/\//i.test(href)
            ? `<a href="${escape(href)}" target="_blank" rel="noreferrer">${label}</a>`
            : label;
    };
    renderer.image = ({ href, text }) => {
        const src = imageSource?.(href);
        return src ? `<img src="${escape(src)}" alt="${escape(text)}">` : escape(text);
    };
    return marked.parse(text || "", { renderer, gfm: true });
}
