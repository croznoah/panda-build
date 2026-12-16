<script>
    import { Folder, FileText, FileImage, FileCode, FileBraces, FileSpreadsheet, FileBox, FileArchive, File, FolderOpen } from "@lucide/svelte";
    import Segmented from "./Segmented.svelte";
    import PdfIcon from "./PdfIcon.svelte";
    import Loading from "./Loading.svelte";
    // pdf.js is large; load it the first time a PDF is opened.
    const pdfView = () => import("./PdfView.svelte");
    import { md } from "./markdown.js";
    import { prepare } from "./source.js";
    import { loadImage } from "./ProjectImage.svelte";
    import { ui } from "./ui.svelte.js";

    let { projectId, version, active } = $props();
    let files = $state([]);
    let selected = $state(null);
    let preview = $state(null);
    let mode = $state("rendered");
    let imageReady = $state(false);
    let request = 0;

    const extOf = (path) => String(path || "").split("/").pop().split(".").pop().toLowerCase();
    const name = $derived(selected ? selected.split("/").pop() : "");
    // Text files that also have a rendered view, and what their two views are called.
    const VIEWS = {
        markdown: [{ id: "rendered", label: "Rendered" }, { id: "raw", label: "Raw" }],
        json: [{ id: "rendered", label: "Formatted" }, { id: "raw", label: "Raw" }],
        csv: [{ id: "rendered", label: "Table" }, { id: "raw", label: "Raw" }],
        svg: [{ id: "rendered", label: "Image" }, { id: "raw", label: "Code" }],
    };
    const special = $derived.by(() => {
        if (preview?.kind !== "text") return null;
        const ext = extOf(selected);
        if (["md", "markdown", "mdown"].includes(ext)) return "markdown";
        if (["json", "geojson", "ipynb"].includes(ext)) return "json";
        if (["csv", "tsv"].includes(ext)) return "csv";
        if (ext === "svg") return "svg";
        return null;
    });
    const rendered = $derived(special && special !== "json" && mode === "rendered");

    // The text as shown (JSON formatted, colours added), prepared in a worker so big files
    // don't freeze the window. `source` belongs to the file and view it was made for.
    // Blocks are added a few per frame, and the browser skips laying out the ones off screen,
    // so a file of 100,000 lines opens as fast as a short one.
    let source = $state.raw(null);
    let shownBlocks = $state(0);
    let growing = 0;
    const LINE = 19.2; // px: 12 px text at line-height 1.6
    $effect(() => {
        const text = preview?.kind === "text" && !rendered ? preview.text : null;
        if (text === null) return;
        const path = selected;
        const raw = mode === "raw";
        return prepare(text, path, {
            raw,
            onDone: (r) => {
                for (const b of r.blocks) b.numbers = Array.from({ length: b.count }, (_, i) => b.start + i + 1).join("\n");
                source = { path, raw, blocks: r.blocks, widest: r.widest };
                shownBlocks = Math.min(2, r.blocks.length);
                const run = ++growing;
                const grow = () => {
                    if (run !== growing || shownBlocks >= r.blocks.length) return;
                    shownBlocks = Math.min(r.blocks.length, shownBlocks + 4);
                    requestAnimationFrame(grow);
                };
                requestAnimationFrame(grow);
            },
        });
    });
    const ready = $derived(source && source.path === selected && source.raw === (mode === "raw"));
    const pendingLines = $derived(ready ? source.blocks.slice(shownBlocks).reduce((n, b) => n + b.count, 0) : 0);

    const html = $derived.by(() => {
        if (special !== "markdown" || mode !== "rendered") return "";
        const images = new Map();
        const text = preview.text;
        const initial = md(text, href => { images.set(href, null); });
        if (!images.size) return initial;
        const paths = new Set(files.filter(f => !f.dir).map(f => f.path));
        const id = projectId;
        const base = new URL(selected, "https://project.local/");
        return Promise.all([...images.keys()].map(async href => {
            try {
                const url = new URL(href, base);
                const rel = decodeURIComponent(url.pathname.slice(1));
                if (url.origin === base.origin && paths.has(rel) && /\.(png|jpe?g|gif|webp)$/i.test(rel))
                    images.set(href, await loadImage(id, rel));
            } catch { /* Keep the alt text for unreadable images. */ }
        })).then(() => md(text, href => images.get(href)));
    });

    // CSV and TSV as a table. Very long files show their first rows; Raw has the rest.
    const ROW_LIMIT = 2000;
    const table = $derived.by(() => {
        if (special !== "csv" || mode !== "rendered") return null;
        const sep = extOf(selected) === "tsv" ? "\t" : preview.text.split("\n", 1)[0].split(";").length > preview.text.split("\n", 1)[0].split(",").length ? ";" : ",";
        const rows = [];
        let row = [], cell = "", quoted = false;
        const text = preview.text;
        for (let i = 0; i < text.length && rows.length <= ROW_LIMIT; i++) {
            const ch = text[i];
            if (quoted) {
                if (ch === '"' && text[i + 1] === '"') (cell += '"'), i++;
                else if (ch === '"') quoted = false;
                else cell += ch;
            } else if (ch === '"' && !cell) quoted = true;
            else if (ch === sep) row.push(cell), (cell = "");
            else if (ch === "\n" || ch === "\r") {
                if (ch === "\r" && text[i + 1] === "\n") i++;
                row.push(cell), rows.push(row), (row = []), (cell = "");
            } else cell += ch;
        }
        if (cell || row.length) row.push(cell), rows.push(row);
        const more = rows.length > ROW_LIMIT;
        return { head: rows[0] || [], body: rows.slice(1, ROW_LIMIT), more };
    });

    const svgSrc = $derived(special === "svg" ? "data:image/svg+xml;charset=utf-8," + encodeURIComponent(preview.text) : "");

    async function refresh() {
        files = await window.panda.files.list(projectId);
        if (selected && files.some((f) => f.path === selected)) show(selected, true);
        else if (!selected) {
            const first = files.find((f) => f.path === "model.py") || files.find((f) => f.path === "notes.md");
            if (first) show(first.path);
        }
    }

    async function show(path, quiet = false) {
        const mine = ++request;
        if (path !== selected) (mode = "rendered"), (imageReady = false);
        selected = path;
        if (!quiet) preview = null;
        const result = await window.panda.files.read(projectId, path);
        if (mine === request && selected === path) preview = result;
    }

    $effect(() => {
        version;
        projectId;
        if (active) refresh();
    });
    $effect(() => {
        projectId;
        selected = null;
        preview = null;
    });

    const loading = $derived(
        !!selected &&
            (!preview ||
                (preview.kind === "text" && !rendered && !ready) ||
                (preview.kind === "image" && !imageReady)),
    );

    const ICONS = [
        [/^(png|jpe?g|webp|gif|bmp|avif|ico|svg)$/, FileImage],
        [/^(json|geojson|ipynb|jsonl)$/, FileBraces],
        [/^(csv|tsv|xlsx?|ods)$/, FileSpreadsheet],
        [/^(py|pyi|js|mjs|cjs|ts|tsx|jsx|sh|bash|c|h|cpp|cc|hpp|ino|rs|scad|gcode|gco|nc|html?|css|xml|ya?ml|toml|ini|cfg|sql)$/, FileCode],
        [/^(stl|step|stp|3mf|obj|ply|glb|gltf|iges|igs|brep|brp|fcstd|off|dxf)$/, FileBox],
        [/^(zip|gz|7z|tar)$/, FileArchive],
        [/^(md|markdown|txt|log|rst)$/, FileText],
    ];
    const icon = (f) => (f.dir ? Folder : extOf(f.path) === "pdf" ? PdfIcon : (ICONS.find(([re]) => re.test(extOf(f.path)))?.[1] ?? File));
    const size = (n) => (n > 1e6 ? (n / 1e6).toFixed(1) + " MB" : n > 1e3 ? Math.round(n / 1e3) + " KB" : n + " B");
    const DESCRIBE = { stl: "an STL mesh", step: "a STEP model", stp: "a STEP model", "3mf": "a 3MF print file", glb: "a glTF model", fcstd: "a FreeCAD file", zip: "a zip archive" };
    const binaryNote = (p) =>
        p.reason === "large"
            ? `At ${size(p.size)}, this file is too large to preview here.`
            : `This is ${DESCRIBE[extOf(selected)] || "a binary file"}, which can't be previewed here.`;
</script>

<div class="files">
    <div class="tree">
        <div class="head">
            <span>Project files</span>
            <button class="icon-btn" title="Open folder" onclick={() => window.panda.projects.reveal(projectId)}><FolderOpen size={14} /></button>
        </div>
        {#each files as f (f.path)}
            {@const Icon = icon(f)}
            <button
                class="entry"
                class:dir={f.dir}
                class:sel={selected === f.path}
                style="padding-left:{10 + (f.path.split('/').length - 1) * 14}px"
                onclick={() => !f.dir && show(f.path)}
                ondblclick={() => !f.dir && window.panda.projects.reveal(projectId, f.path)}
                title={f.path}
            >
                <Icon size={13} />
                <span>{f.path.split("/").pop()}</span>
                {#if !f.dir}<small>{size(f.size)}</small>{/if}
            </button>
        {:else}
            <p class="none">No files yet.</p>
        {/each}
    </div>
    <div class="preview">
        {#if special}
            <div class="format"><Segmented size="sm" options={VIEWS[special]} bind:value={mode} /></div>
        {/if}
        {#key selected}
            <div class="document" class:full={preview?.kind === "pdf"} data-file={selected}>
                {#if special === "markdown" && mode === "rendered"}
                    {#await html}
                        <Loading label="Loading {name}…" />
                    {:then content}
                        <article class="md">{@html content}</article>
                    {/await}
                {:else if special === "csv" && mode === "rendered"}
                    <div class="sheet selectable">
                        <table>
                            <thead><tr><th class="n"></th>{#each table.head as cell}<th>{cell}</th>{/each}</tr></thead>
                            <tbody>
                                {#each table.body as row, i}
                                    <tr><td class="n">{i + 1}</td>{#each row as cell}<td>{cell}</td>{/each}</tr>
                                {/each}
                            </tbody>
                        </table>
                        {#if table.more}<p class="more">Showing the first {ROW_LIMIT.toLocaleString()} rows. Switch to Raw to see the whole file.</p>{/if}
                    </div>
                {:else if special === "svg" && mode === "rendered"}
                    <button class="img vector" onclick={() => (ui.lightbox = svgSrc)}><img src={svgSrc} alt={name} /></button>
                {:else if preview?.kind === "text" && ready}
                    <div class="source" style:--cols={source.widest} style:--digits={Math.max(3, String(source.blocks.at(-1).start + source.blocks.at(-1).count).length)}>
                        {#each source.blocks.slice(0, shownBlocks) as b (b.start)}
                            <div class="block" style:contain-intrinsic-block-size="auto {b.count * LINE}px">
                                <pre class="gutter" aria-hidden="true">{b.numbers}</pre>
                                {#if b.html !== null}
                                    <pre class="selectable code">{@html b.html}</pre>
                                {:else}
                                    <pre class="selectable">{b.text}</pre>
                                {/if}
                            </div>
                        {/each}
                        {#if pendingLines}<div style:height="{pendingLines * LINE}px"></div>{/if}
                    </div>
                {:else if preview?.kind === "pdf"}
                    {#await pdfView()}
                        <Loading label="Opening {name}…" />
                    {:then { default: PdfView }}
                        <PdfView {projectId} path={selected} {version} />
                    {/await}
                {:else if preview?.kind === "image"}
                    <button class="img" class:ready={imageReady} onclick={() => (ui.lightbox = preview.data)}>
                        <img src={preview.data} alt={name} decoding="async" onload={() => (imageReady = true)} onerror={() => (imageReady = true)} />
                    </button>
                {:else if !selected}
                    <div class="bin pick">Select a file to preview it.</div>
                {:else if preview?.kind === "binary"}
                    {@const Icon = icon({ path: selected })}
                    <div class="bin">
                        <Icon size={30} strokeWidth={1.4} />
                        <b>{name}</b>
                        <p>{binaryNote(preview)}</p>
                        <button class="btn" onclick={() => window.panda.projects.reveal(projectId, selected)}>Show in folder</button>
                    </div>
                {:else if preview?.kind === "missing"}
                    <div class="bin pick">This file no longer exists.</div>
                {/if}
                {#if loading}<Loading label="Loading {name}…" />{/if}
            </div>
        {/key}
    </div>
</div>

<style>
    .files {
        flex: 1;
        display: flex;
        min-height: 0;
    }
    .tree {
        width: 230px;
        flex: none;
        overflow-y: auto;
        border-right: 1px solid var(--line);
        padding: 8px;
        background: var(--bg-1);
    }
    .head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        font-size: 11.5px;
        font-weight: 600;
        color: var(--muted);
        text-transform: uppercase;
        letter-spacing: 0.4px;
        padding: 2px 4px 6px 8px;
    }
    .entry {
        display: flex;
        align-items: center;
        gap: 7px;
        width: 100%;
        height: 30px;
        padding: 0 10px;
        border-radius: 999px;
        font-size: 12.8px;
        transition: background 0.15s;
        color: var(--text-2);
        text-align: left;
    }
    .entry span {
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        flex: 1;
    }
    .entry small {
        color: var(--muted);
        font-size: 11px;
    }
    .entry:hover {
        background: var(--bg-2);
    }
    .entry.sel {
        background: var(--bg-3);
        color: var(--text);
    }
    .entry.dir {
        color: var(--muted);
        cursor: default;
    }
    .none {
        color: var(--muted);
        font-size: 13px;
        padding: 6px 8px;
    }
    .preview {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
        background: var(--bg);
    }
    .format {
        display: flex;
        justify-content: flex-end;
        padding: 10px 16px 8px;
    }
    .document {
        flex: 1;
        position: relative;
        overflow: auto;
    }
    .document.full {
        display: flex;
        flex-direction: column;
        overflow: hidden;
    }
    article {
        max-width: 820px;
        margin: 0 auto;
        padding: 8px clamp(18px, 4%, 36px) 40px;
        font-size: 15px;
    }
    article :global(h1) { font-size: 24px; line-height: 1.25; }
    article :global(h2) { font-size: 19px; }
    article :global(h3) { font-size: 16px; }
    article :global(img) { max-width: 100%; border-radius: 10px; }
    article :global(blockquote) {
        margin: 12px 0;
        padding-left: 16px;
        border-left: 3px solid var(--line-2);
        color: var(--text-2);
    }
    /* Line numbers sit in their own column, so even a file of 100,000 lines is two text blocks. */
    .source {
        padding: 12px 0;
        font: 12px/1.6 var(--mono);
        /* As wide as the longest line, so every block scrolls sideways together. */
        min-width: calc(var(--cols) * 1ch + 80px);
    }
    .block {
        display: flex;
        align-items: flex-start;
        content-visibility: auto;
    }
    pre {
        margin: 0;
        padding: 0 14px 0 0;
        font: 12px/1.6 var(--mono);
        color: var(--text-2);
        white-space: pre;
        tab-size: 4;
    }
    .gutter {
        position: sticky;
        left: 0;
        z-index: 1;
        flex: none;
        align-self: stretch;
        /* Same width in every block, sized for the last line number, so the code lines up. */
        width: calc(var(--digits) * 1ch + 24px);
        box-sizing: border-box;
        padding: 0 12px 0 10px;
        text-align: right;
        color: var(--muted);
        background: var(--bg);
        /* Covers the sub-pixel seam at the panel edge when scrolled sideways. */
        box-shadow: -2px 0 0 var(--bg);
        user-select: none;
    }
    .block:first-child .gutter + pre {
        animation: fade 0.15s var(--ease);
    }
    /* Syntax colours (highlight.js classes), tuned for both themes. */
    .code {
        --kw: #a626a4;
        --str: #3d8a2a;
        --num: #b35c00;
        --fn: #2f63c9;
        --type: #b0761a;
        --com: #8a8f98;
        --attr: #c0392b;
        --meta: #6b5fc7;
        color: var(--text);
    }
    :global([data-theme="dark"]) .code {
        --kw: #d08bf0;
        --str: #9ccc65;
        --num: #f0a35e;
        --fn: #7cb0ff;
        --type: #e8c070;
        --com: #7d838c;
        --attr: #ff8f80;
        --meta: #a99cff;
    }
    .code :global(.hljs-keyword),
    .code :global(.hljs-selector-tag),
    .code :global(.hljs-built_in),
    .code :global(.hljs-literal) { color: var(--kw); }
    .code :global(.hljs-string),
    .code :global(.hljs-regexp),
    .code :global(.hljs-addition),
    .code :global(.hljs-code) { color: var(--str); }
    .code :global(.hljs-number),
    .code :global(.hljs-symbol),
    .code :global(.hljs-bullet) { color: var(--num); }
    .code :global(.hljs-title),
    .code :global(.hljs-section),
    .code :global(.hljs-selector-id),
    .code :global(.hljs-selector-class) { color: var(--fn); }
    .code :global(.hljs-title.class_),
    .code :global(.hljs-type),
    .code :global(.hljs-params) { color: var(--type); }
    .code :global(.hljs-comment),
    .code :global(.hljs-quote),
    .code :global(.hljs-deletion) { color: var(--com); font-style: italic; }
    .code :global(.hljs-attr),
    .code :global(.hljs-attribute),
    .code :global(.hljs-property),
    .code :global(.hljs-variable),
    .code :global(.hljs-template-variable),
    .code :global(.hljs-name) { color: var(--attr); }
    .code :global(.hljs-meta),
    .code :global(.hljs-subst),
    .code :global(.hljs-link) { color: var(--meta); }
    .code :global(.hljs-emphasis) { font-style: italic; }
    .code :global(.hljs-strong) { font-weight: 700; }
    .img {
        display: block;
        padding: 14px;
        cursor: zoom-in;
    }
    /* Vector images may have no size of their own: draw them at a comfortable width. */
    .img.vector img {
        width: min(100%, 640px);
        padding: 16px;
    }
    .img:not(.ready):not(.vector) img {
        opacity: 0;
    }
    .img img {
        transition: opacity 0.2s var(--ease);
        max-width: 100%;
        border-radius: 14px;
        background: #fff;
        box-shadow: var(--shadow);
    }
    .bin {
        min-height: 100%;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: 8px;
        padding: 24px;
        color: var(--muted);
        text-align: center;
    }
    .bin b {
        margin-top: 4px;
        color: var(--text-2);
        font-size: 14px;
        font-weight: 600;
    }
    .bin p {
        max-width: 340px;
        margin: 0 0 8px;
        font-size: 12.5px;
        line-height: 1.45;
    }
    .sheet {
        padding: 0 0 20px;
    }
    table {
        border-collapse: separate;
        border-spacing: 0;
        font: 12px/1.5 var(--mono);
        color: var(--text-2);
    }
    th,
    td {
        padding: 4px 12px;
        border-bottom: 1px solid var(--line);
        border-right: 1px solid var(--line);
        text-align: left;
        white-space: nowrap;
        max-width: 360px;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    th {
        position: sticky;
        top: 0;
        z-index: 1;
        background: var(--bg-1);
        color: var(--text);
        font-weight: 600;
    }
    td.n,
    th.n {
        position: sticky;
        left: 0;
        background: var(--bg-1);
        color: var(--muted);
        text-align: right;
        user-select: none;
    }
    th.n {
        z-index: 2;
    }
    tbody tr:hover td {
        background: var(--bg-2);
    }
    .more {
        padding: 12px 14px;
        color: var(--muted);
        font-size: 12.5px;
    }
    .pick {
        height: 100%;
        display: grid;
        place-items: center;
        font-size: 13px;
    }
</style>
