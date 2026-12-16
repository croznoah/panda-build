<script module>
    import * as pdfjs from "pdfjs-dist";
    import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
    pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;
</script>

<script>
    // A PDF from the project, drawn page by page with pdf.js. Pages render
    // when they scroll into view, at the screen's pixel density.
    import { onDestroy } from "svelte";
    import { Minus, Plus, FolderOpen } from "@lucide/svelte";
    import Loading from "./Loading.svelte";

    let { projectId, path, version } = $props();
    let doc = $state(null);
    let pages = $state([]); // [{ n, w, h }] page sizes in PDF points at scale 1
    let error = $state("");
    let zoom = $state(1); // 1 = fit width
    let width = $state(0);
    let scroller = $state(null);
    let current = $state(1);
    let loadSeq = 0;
    let loading = null; // pdf.js loading task of the shown document; destroying it frees the document

    $effect(() => {
        path;
        version;
        load();
    });

    async function load() {
        const mine = ++loadSeq;
        error = "";
        try {
            const data = await window.panda.files.binary(projectId, path);
            const task = pdfjs.getDocument({ data: new Uint8Array(data), isEvalSupported: false, useSystemFonts: true });
            const next = await task.promise;
            if (mine !== loadSeq) return task.destroy();
            const sizes = [];
            for (let n = 1; n <= next.numPages; n++) {
                const v = (await next.getPage(n)).getViewport({ scale: 1 });
                sizes.push({ n, w: v.width, h: v.height });
            }
            if (mine !== loadSeq) return task.destroy();
            loading?.destroy();
            loading = task;
            doc = next;
            pages = sizes;
        } catch (e) {
            if (mine === loadSeq) error = e?.message || String(e);
        }
    }
    onDestroy(() => (loadSeq++, loading?.destroy()));

    // Page width on screen: the panel width at zoom 1, scaled by zoom.
    const pageWidth = $derived(Math.max(120, (width - 48) * zoom));

    function page(canvas, { info }) {
        let drawn = 0, task = null;
        const draw = async () => {
            if (!doc || drawn === pageWidth) return;
            drawn = pageWidth;
            task?.cancel();
            const p = await doc.getPage(info.n);
            const scale = pageWidth / info.w;
            const dpr = window.devicePixelRatio || 1;
            const vp = p.getViewport({ scale: scale * dpr });
            const off = document.createElement("canvas");
            off.width = Math.floor(vp.width);
            off.height = Math.floor(vp.height);
            task = p.render({ canvas: off, viewport: vp });
            try {
                await task.promise;
                canvas.width = off.width;
                canvas.height = off.height;
                canvas.getContext("2d").drawImage(off, 0, 0);
            } catch {
                drawn = 0;
            }
        };
        let visible = false;
        const io = new IntersectionObserver(([e]) => {
            visible = e.isIntersecting;
            if (visible) draw();
            if (e.intersectionRatio > 0.4) current = info.n;
        }, { root: scroller, rootMargin: "600px 0px", threshold: [0, 0.4] });
        io.observe(canvas);
        return {
            update() {
                if (visible) draw();
                else drawn = 0;
            },
            destroy() {
                io.disconnect();
                task?.cancel();
            },
        };
    }

    const setZoom = (z) => (zoom = Math.min(3, Math.max(0.4, Math.round(z * 10) / 10)));
</script>

<div class="pdf">
    <div class="bar">
        <span class="count">{pages.length ? `Page ${current} of ${pages.length}` : ""}</span>
        <div class="zoom">
            <button class="icon-btn" title="Zoom out" aria-label="Zoom out" disabled={zoom <= 0.4} onclick={() => setZoom(zoom - 0.2)}><Minus size={14} /></button>
            <button class="pct" title="Fit width" onclick={() => (zoom = 1)}>{zoom === 1 ? "Fit" : Math.round(zoom * 100) + "%"}</button>
            <button class="icon-btn" title="Zoom in" aria-label="Zoom in" disabled={zoom >= 3} onclick={() => setZoom(zoom + 0.2)}><Plus size={14} /></button>
        </div>
        <button class="icon-btn" title="Show in folder" aria-label="Show in folder" onclick={() => window.panda.projects.reveal(projectId, path)}><FolderOpen size={14} /></button>
    </div>
    <div class="pages" bind:this={scroller} bind:clientWidth={width}>
        {#if error}
            <p class="note">Couldn't open this PDF: {error}</p>
        {:else if !pages.length}
            <Loading label="Opening {path.split('/').pop()}…" />
        {:else}
            {#each pages as info (info.n)}
                <canvas
                    class="page"
                    style:width="{pageWidth}px"
                    style:height="{(pageWidth * info.h) / info.w}px"
                    aria-label="Page {info.n}"
                    use:page={{ info, w: pageWidth }}
                ></canvas>
            {/each}
        {/if}
    </div>
</div>

<style>
    .pdf {
        flex: 1;
        min-height: 0;
        display: flex;
        flex-direction: column;
    }
    .bar {
        flex: none;
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 6px 10px;
        border-bottom: 1px solid var(--line);
        font-size: 12px;
        color: var(--muted);
    }
    .count {
        flex: 1;
        font-variant-numeric: tabular-nums;
    }
    .zoom {
        display: flex;
        align-items: center;
        gap: 2px;
    }
    .pct {
        min-width: 46px;
        padding: 3px 6px;
        border-radius: 8px;
        font-size: 12px;
        font-variant-numeric: tabular-nums;
        color: var(--text);
    }
    .pct:hover {
        background: var(--bg-3);
    }
    .pages {
        position: relative;
        flex: 1;
        min-height: 0;
        overflow: auto;
        padding: 20px 24px 28px;
        background: var(--bg-2);
        display: flex;
        flex-direction: column;
        align-items: safe center;
        gap: 16px;
    }
    .page {
        flex: none;
        display: block;
        background: #fff;
        border-radius: 4px;
        box-shadow: 0 1px 3px rgb(0 0 0 / 0.12), 0 6px 20px rgb(0 0 0 / 0.06);
    }
    .note {
        margin: auto;
        display: flex;
        align-items: center;
        gap: 8px;
        color: var(--muted);
        font-size: 13px;
    }
</style>
