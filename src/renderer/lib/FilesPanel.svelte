<script>
    import { Folder, FileText, FileImage, FileCode, File, FolderOpen } from "@lucide/svelte";
    import Segmented from "./Segmented.svelte";
    import PdfIcon from "./PdfIcon.svelte";
    // pdf.js is large; load it the first time a PDF is opened.
    const pdfView = () => import("./PdfView.svelte");
    import { md } from "./markdown.js";
    import { highlightLines } from "./highlight.js";
    import { loadImage } from "./ProjectImage.svelte";
    import { ui } from "./ui.svelte.js";

    let { projectId, version, active } = $props();
    let files = $state([]);
    let selected = $state(null);
    let preview = $state(null);
    let mode = $state("rendered");
    let request = 0;
    const markdown = $derived(preview?.kind === "text" && /\.(md|markdown|mdown)$/i.test(selected));
    // Code files get syntax colours; other text stays plain.
    const code = $derived(preview?.kind === "text" ? highlightLines(preview.text, selected) : null);
    const modes = [{ id: "rendered", label: "Rendered" }, { id: "raw", label: "Raw" }];

    const html = $derived.by(() => {
        if (!markdown || mode !== "rendered") return "";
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
        if (path !== selected) mode = "rendered";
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

    const icon = (f) => (f.dir ? Folder : /\.pdf$/i.test(f.path) ? PdfIcon : /\.(png|jpe?g|webp)$/i.test(f.path) ? FileImage : /\.(py|js|json|md|txt)$/i.test(f.path) ? FileCode : /\.(stl|step)$/i.test(f.path) ? File : FileText);
    const size = (n) => (n > 1e6 ? (n / 1e6).toFixed(1) + " MB" : n > 1e3 ? Math.round(n / 1e3) + " KB" : n + " B");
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
        {#if markdown}
            <div class="format"><Segmented size="sm" options={modes} bind:value={mode} /></div>
        {/if}
        {#key selected}
            <div class="document" class:full={preview?.kind === "pdf"}>
                {#if markdown && mode === "rendered"}
                    {#await html then content}
                        <article class="md">{@html content}</article>
                    {/await}
                {:else if code}
                    <pre class="selectable code">{#each code as line, i}<span class="ln">{i + 1}</span>{@html line}{"\n"}{/each}</pre>
                {:else if preview?.kind === "text"}
                    <pre class="selectable">{#each preview.text.split("\n") as line, i}<span class="ln">{i + 1}</span>{line}{"\n"}{/each}</pre>
                {:else if preview?.kind === "pdf"}
                    {#await pdfView() then { default: PdfView }}
                        <PdfView {projectId} path={selected} {version} />
                    {/await}
                {:else if preview?.kind === "image"}
                    <button class="img" onclick={() => (ui.lightbox = preview.data)}><img src={preview.data} alt={selected} /></button>
                {:else if !selected}
                    <div class="bin pick">Select a file to preview it.</div>
                {:else if preview?.kind === "binary"}
                    <div class="bin">
                        <p>{selected}</p>
                        <button class="btn" onclick={() => window.panda.projects.reveal(projectId, selected)}>Show in folder</button>
                    </div>
                {/if}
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
    pre {
        margin: 0;
        padding: 12px 14px;
        font: 12px/1.6 var(--mono);
        color: var(--text-2);
        white-space: pre;
        counter-reset: ln;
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
    .ln {
        display: inline-block;
        width: 34px;
        margin-right: 12px;
        text-align: right;
        color: var(--muted);
        opacity: 0.6;
        user-select: none;
    }
    .img {
        display: block;
        padding: 14px;
        cursor: zoom-in;
    }
    .img img {
        max-width: 100%;
        border-radius: 14px;
        background: #fff;
        box-shadow: var(--shadow);
    }
    .bin {
        padding: 20px;
        color: var(--muted);
    }
    .pick {
        height: 100%;
        display: grid;
        place-items: center;
        font-size: 13px;
    }
</style>
