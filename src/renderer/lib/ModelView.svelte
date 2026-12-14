<script>
    import { onMount, untrack } from "svelte";
    import { Eye, EyeOff, Layers, LoaderCircle, X } from "@lucide/svelte";
    import { Viewer, printMove, placement } from "./viewer.js";
    import { loadParts } from "./render-service.js";
    import { applyTheme } from "./theme-color.js";
    import { partLabel } from "./part-label.js";
    import ViewCube from "./ViewCube.svelte";
    import Segmented from "./Segmented.svelte";
    import { ui, addPick, clearPicks } from "./ui.svelte.js";

    let { projectId, version, active, root = "", canvas = { w: 220, d: 220, h: 250 }, theme } = $props();
    let host;
    let viewer = $state.raw(null);
    let parts = $state([]);
    let layout = $state("assembled");
    let hidden = $state(new Set());
    let edges = $state(true);
    let loading = $state(false);
    let loaded = $state(false);
    let loadedFor = "";
    let seq = 0;
    let pickBusy = $state(false);
    let pickNote = $state("");

    // Picking: click a face or edge to point the agent at it.
    const canPick = $derived(!root);
    const myPicks = $derived(ui.picks.projectId === projectId ? ui.picks.items : []);
    $effect(() => {
        const show = layout === "assembled" && !root ? myPicks : [];
        viewer?.setHighlights(show);
    });
    $effect(() => {
        const on = ui.picking && active && canPick && layout === "assembled";
        viewer?.setPicking(on, onPick);
    });
    // A rebuilt model makes old picks point at geometry that may be gone.
    let pickedVersion = untrack(() => version);
    $effect(() => {
        if (version === pickedVersion) return;
        pickedVersion = version;
        if (untrack(() => myPicks.length)) clearPicks();
    });
    $effect(() => {
        if (!ui.picking) return;
        const key = (e) => e.key === "Escape" && !ui.menu && !ui.lightbox && (ui.picking = false);
        addEventListener("keydown", key);
        return () => removeEventListener("keydown", key);
    });

    // Selecting starts from the composer; switch to the assembled view and
    // start the picker so the first click answers quickly.
    $effect(() => {
        if (!ui.picking || !active || !canPick) return;
        untrack(() => {
            pickNote = "";
            layout = "assembled";
            window.panda.pick(projectId, { warm: true, parts: parts.map((p) => p.name) });
        });
    });
    $effect(() => {
        if (!parts.length && ui.picking && loaded) ui.picking = false;
    });

    async function onPick({ part, point, tol, shift }) {
        if (pickBusy) return;
        pickBusy = true;
        pickNote = "";
        const id = projectId;
        const r = await window.panda.pick(id, { part, point, tol });
        pickBusy = false;
        if (id !== projectId) return;
        if (r?.error) {
            pickNote = /no STEP export/.test(r.error) ? "This part has no STEP export to pick from." : "Could not identify that spot. Try again.";
            return;
        }
        // Each further pick on the same part gets the next contrasting colour.
        const color = viewer.pickColor(part, shift ? myPicks.filter((p) => p.part === part).length : 0);
        const thumb = viewer.pickThumb({ part, highlight: r.highlight, color });
        addPick(id, { part, point, kind: r.kind, label: r.label, partLabel: partLabel(parts.find((p) => p.name === part) || { name: part, info: {} }), description: r.description, highlight: r.highlight, thumb, color }, shift);
    }

    onMount(() => {
        viewer = new Viewer(host, { dark: ui.dark, canvas: { ...canvas } });
        return () => viewer.dispose();
    });

    $effect(() => {
        viewer?.setTheme(ui.dark);
    });
    $effect(() => {
        const c = { w: canvas.w, d: canvas.d, h: canvas.h };
        if (viewer && (c.w !== viewer.canvas.w || c.d !== viewer.canvas.d || c.h !== viewer.canvas.h)) {
            viewer.setCanvas(c);
            if (!parts.length) viewer.frameAll();
        }
    });

    async function load() {
        if (!viewer || !projectId) return;
        const mine = ++seq;
        loading = true;
        const key = projectId + "|" + layout;
        const reframe = loadedFor !== key;
        const next = await loadParts(projectId, layout, null, root, layout === "print" ? { ...canvas } : undefined, untrack(() => theme));
        if (mine !== seq) return;
        // Switching layout on the same design animates each part between its
        // two places; a different design starts fresh.
        const switching = reframe && loadedFor.startsWith(projectId + "|");
        if (reframe && !switching) hidden = new Set();
        const from = switching ? layoutMoves(parts, next, layout) : null;
        loadedFor = key;
        const old = parts;
        for (const p of next) p.preview = viewer.partPreview(p);
        parts = next;
        if (reframe) {
            viewer.autoFrame = true;
        }
        viewer.show(parts, { hidden, edges, from });
        if (!root) ui.shown = { projectId, parts: parts.length };
        // The outgoing meshes stay on screen while they animate away.
        setTimeout(() => old.forEach((p) => p.geometry?.dispose?.()), from ? 900 : 0);
        loading = false;
        loaded = true;
    }

    // Where each new part's mesh should start so it appears to move from its
    // place in the old layout. Parts with no known move are left to cross-fade.
    function layoutMoves(oldParts, newParts, to) {
        const from = new Map();
        const before = new Map(oldParts.map((p) => [p.name, p]));
        for (const n of newParts) {
            const o = before.get(n.name);
            if (!o || o.reference || n.reference) continue;
            if (to === "print") {
                // Print mesh = move × assembled mesh, so it starts at move⁻¹.
                const move = printMove(o.geometry, n.geometry, n.info);
                if (move) from.set(n.name, move.invert());
            } else {
                // Assembled mesh starts where the print layout had placed it.
                const move = printMove(n.geometry, o.geometry, n.info);
                if (move) from.set(n.name, placement(o).multiply(move));
            }
        }
        return from;
    }

    $effect(() => {
        version;
        projectId;
        layout;
        root;
        if (viewer) load();
    });
    $effect(() => {
        if (active) requestAnimationFrame(() => viewer?.fit());
    });
    // Recolour in place when the theme changes, without reloading or reframing.
    let shownTheme = untrack(() => theme);
    $effect(() => {
        if (theme === shownTheme) return;
        shownTheme = theme;
        if (!viewer || !parts.length) return;
        applyTheme(parts, theme);
        for (const p of parts) p.preview = viewer.partPreview(p);
        parts = [...parts];
        viewer.show(parts, { hidden, edges });
    });

    function toggle(name) {
        const next = new Set(hidden);
        next.has(name) ? next.delete(name) : next.add(name);
        hidden = next;
        viewer.setHidden(hidden);
    }

    const fmt = (v) => (v >= 100 ? v.toFixed(0) : v.toFixed(1));
    const printed = $derived(parts.filter((p) => !p.reference).length);
    const refs = $derived(parts.length - printed);
</script>

<div class="model">
    <div class="canvas" class:ready={loaded} bind:this={host}></div>

    {#if !parts.length && loaded && !loading}
        <div class="hint">
            {root ? "This version has no exported model" : `Blank canvas · ${canvas.w} × ${canvas.d} × ${canvas.h} mm`}
        </div>
    {/if}

    {#if parts.length}
        <div class="toolbar">
            <div class="float"><Segmented size="sm" bind:value={layout} options={[{ id: "assembled", label: "Assembled" }, { id: "print", label: "Print layout" }]} /></div>
            <div class="view-controls">
                <button class="pill float-btn" class:on={edges} role="switch" aria-checked={edges}
                    onclick={() => ((edges = !edges), viewer.show(parts, { hidden, edges }))}>Show edges <i></i></button>
                <ViewCube {viewer} />
            </div>
        </div>

        {#if ui.picking && canPick}
            <div class="pick-hint" role="status">
                {#if pickBusy}<LoaderCircle size={13} class="spin" /> Identifying…
                {:else if pickNote}{pickNote}
                {:else}{`Click a face or edge to select it · Shift-click to add more${myPicks.length ? ` · ${myPicks.length} selected` : ""}`}{/if}
                <button class="done" onclick={() => (ui.picking = false)} title="Stop selecting (Esc)">Done</button>
            </div>
        {/if}

        <div class="parts">
            <div class="parts-head"><Layers size={13} /> {printed} part{printed === 1 ? "" : "s"}{refs ? ` · ${refs} reference` : ""}</div>
            {#if parts.some((p) => p.overflow)}
                <div class="overflow" role="status">Layout exceeds the build volume</div>
            {/if}
            {#each parts as p (p.name)}
                <button class="part" class:off={hidden.has(p.name)} onclick={() => toggle(p.name)} aria-pressed={!hidden.has(p.name)} title={hidden.has(p.name) ? "Show part" : "Hide part"}>
                    <img class="preview" src={p.preview} alt="" draggable="false" />
                    <span class="ptext">
                        <span class="pname" title={p.name}>{partLabel(p)}{#if p.reference}<span class="reftag">reference</span>{/if}</span>
                        <span class="dims">{p.info.size.map(fmt).join(" × ")} mm</span>
                    </span>
                    {#if hidden.has(p.name)}<EyeOff size={13} />{:else}<Eye size={13} />{/if}
                </button>
            {/each}
        </div>
    {/if}
</div>

<style>
    .model {
        position: relative;
        flex: 1;
        min-height: 0;
        background: var(--viewer-bg);
    }
    .canvas {
        position: absolute;
        inset: 0;
        opacity: 0;
        transition: opacity 0.5s var(--ease);
    }
    .canvas.ready {
        opacity: 1;
    }
    .canvas :global(canvas) {
        width: 100%;
        height: 100%;
        display: block;
        outline: none;
    }
    .hint {
        position: absolute;
        left: 50%;
        bottom: 22px;
        transform: translateX(-50%);
        height: 32px;
        padding: 0 16px;
        display: flex;
        align-items: center;
        border-radius: 999px;
        background: var(--raised);
        backdrop-filter: blur(12px);
        border: 1px solid var(--line);
        color: var(--muted);
        font-size: 12.5px;
        white-space: nowrap;
        pointer-events: none;
        animation: rise 0.5s var(--ease);
    }
    .toolbar {
        position: absolute;
        left: 14px;
        right: 14px;
        top: 14px;
        display: flex;
        gap: 8px;
        align-items: flex-start;
        justify-content: space-between;
        pointer-events: none;
        animation: rise 0.4s var(--ease);
    }
    .toolbar > * {
        pointer-events: auto;
    }
    .view-controls {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 14px;
    }
    .float :global(.segmented) {
        background: var(--raised);
        backdrop-filter: blur(12px);
        box-shadow: var(--shadow-sm);
    }
    .float-btn {
        background: var(--raised);
        backdrop-filter: blur(12px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow-sm);
    }
    .pill {
        display: inline-flex;
        align-items: center;
        gap: 8px;
        height: 34px;
        padding: 0 9px 0 13px;
        border-radius: 999px;
        font-size: 12.5px;
        font-weight: 560;
        color: var(--muted);
        transition: color 0.2s;
    }
    .pill i {
        width: 26px;
        height: 16px;
        border-radius: 999px;
        background: var(--bg-3);
        position: relative;
        transition: background 0.25s var(--ease);
    }
    .pill i::after {
        content: "";
        position: absolute;
        top: 2px;
        left: 2px;
        width: 12px;
        height: 12px;
        border-radius: 50%;
        background: var(--surface);
        box-shadow: var(--shadow-sm);
        transition: transform 0.3s var(--spring);
    }
    .pill.on {
        color: var(--text);
    }
    .pill.on i {
        background: var(--accent);
    }
    .pill.on i::after {
        transform: translateX(10px);
        background: var(--on-accent);
    }
    .pick-hint {
        position: absolute;
        left: 50%;
        top: 62px;
        transform: translateX(-50%);
        height: 30px;
        padding: 0 14px;
        display: flex;
        align-items: center;
        gap: 7px;
        border-radius: 999px;
        background: var(--raised);
        backdrop-filter: blur(12px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow-sm);
        color: var(--text-2);
        font-size: 12.5px;
        white-space: nowrap;
        animation: rise 0.3s var(--ease);
    }
    .pick-hint .done {
        margin: 0 -8px 0 4px;
        padding: 3px 10px;
        border-radius: 999px;
        background: var(--accent);
        color: var(--on-accent);
        font-size: 12px;
        font-weight: 560;
    }
    .parts {
        position: absolute;
        left: 14px;
        bottom: 14px;
        max-width: calc(100% - 28px);
        min-width: 260px;
        background: var(--raised);
        backdrop-filter: blur(12px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow);
        border-radius: 18px;
        padding: 8px;
        max-height: 45%;
        overflow-y: auto;
        animation: rise 0.45s var(--ease);
    }
    .parts-head {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 11.5px;
        font-weight: 600;
        color: var(--muted);
        padding: 2px 8px 6px;
    }
    .overflow {
        color: var(--warn);
        background: var(--warn-bg);
        padding: 5px 8px;
        border-radius: 8px;
        font-size: 12px;
    }
    .part {
        display: flex;
        align-items: center;
        gap: 12px;
        width: 100%;
        padding: 6px 12px 6px 6px;
        border-radius: 14px;
        color: var(--muted);
        text-align: left;
        transition:
            background 0.15s,
            opacity 0.2s;
    }
    .part:hover {
        background: var(--bg-2);
    }
    .part.off {
        opacity: 0.45;
    }
    .preview {
        width: 42px;
        height: 40px;
        object-fit: contain;
        flex: none;
        filter: drop-shadow(0 2px 1px rgb(0 0 0 / 0.10));
    }
    .ptext {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
        gap: 1px;
        padding-right: 14px;
    }
    .pname {
        display: flex;
        align-items: center;
        gap: 7px;
        color: var(--text);
        font-size: 13px;
        font-weight: 600;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .reftag {
        font-size: 10.5px;
        font-weight: 500;
        padding: 1px 7px;
        border-radius: 999px;
        background: var(--bg-2);
        color: var(--muted);
    }
    .dims {
        font-family: var(--mono);
        font-size: 11px;
        white-space: nowrap;
    }
</style>
