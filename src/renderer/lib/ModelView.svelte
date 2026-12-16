<script>
    import { onMount, untrack } from "svelte";
    import { Eye, EyeOff, Layers, LoaderCircle, X, MousePointer2, CircleAlert } from "@lucide/svelte";
    import { fly, scale, slide } from "svelte/transition";
    import { cubicOut } from "svelte/easing";
    import { prefersReducedMotion } from "svelte/motion";
    import { Viewer, printMove, placement } from "./viewer.js";
    import { loadParts } from "./render-service.js";
    import { applyTheme, ghostColor } from "./theme-color.js";
    import { partLabel } from "./part-label.js";
    import ViewCube from "./ViewCube.svelte";
    import Segmented from "./Segmented.svelte";
    import { ui, addPick, clearPicks } from "./ui.svelte.js";

    // root: where the parts come from ("" = the working files). ghostRoot: another set
    // drawn as a translucent ghost over them, for comparing versions. previewing: a
    // saved version is in view, so nothing can be picked.
    let { previews = $bindable(), projectId, version, active, root = "", ghostRoot = null, previewing = false, canvas = { w: 220, d: 220, h: 250 }, edges = true, theme } = $props();
    let ghosts = [];
    let host;
    let viewer = $state.raw(null);
    let parts = $state([]);
    $effect(() => {
        previews = new Map(parts.map(p => [p.name, p.preview]));
    });
    let layout = $state("assembled");
    let hidden = $state(new Set());
    let loading = $state(false);
    let loaded = $state(false);
    let loadedFor = "";
    let seq = 0;
    let pickBusy = $state(false);
    let pickNote = $state("");

    // Picking: click a face or edge to point the agent at it.
    const canPick = $derived(!root && !previewing);
    const myPicks = $derived(ui.picks.projectId === projectId ? ui.picks.items : []);
    $effect(() => {
        const show = layout === "assembled" && canPick ? myPicks : [];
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
        const ghostFrom = layout === "assembled" ? ghostRoot : null;
        const nextGhosts = ghostFrom == null ? [] : (await loadParts(projectId, "assembled", null, ghostFrom, undefined, untrack(() => theme)))
            .filter((p) => !p.reference)
            .map((p) => ({ ...p, name: "ghost:" + p.name, ghost: true, color: ghostColor(untrack(() => theme)) }));
        if (mine !== seq) {
            for (const p of nextGhosts) p.geometry.dispose();
            return;
        }
        const oldGhosts = ghosts;
        ghosts = nextGhosts;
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
        viewer.show([...parts, ...ghosts], { hidden, edges, from });
        if (!previewing) ui.shown = { projectId, parts: parts.length };
        // The outgoing meshes stay on screen while they animate away.
        setTimeout(() => [...old, ...oldGhosts].forEach((p) => p.geometry?.dispose?.()), from ? 900 : 0);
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
        ghostRoot;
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
        for (const g of ghosts) g.color = ghostColor(theme);
        for (const p of parts) p.preview = viewer.partPreview(p);
        parts = [...parts];
        viewer.show([...parts, ...ghosts], { hidden, edges });
    });

    $effect(() => {
        const showEdges = edges;
        untrack(() => {
            if (parts.length) viewer.show([...parts, ...ghosts], { hidden, edges: showEdges });
        });
    });

    function toggle(name) {
        const next = new Set(hidden);
        next.has(name) ? next.delete(name) : next.add(name);
        hidden = next;
        viewer.setHidden(hidden);
    }

    // Selecting takes over the view: the layout switch and parts list step aside.
    const selecting = $derived(ui.picking && canPick);
    const pickState = $derived(pickBusy ? "busy" : pickNote ? "note" : "idle");
    // While a click is being identified only the icon changes, so the bar stays still between picks.
    const pickMessage = $derived(pickNote || "Click a face or edge");
    let messageWidth = $state(0);
    const ms = (t) => (prefersReducedMotion.current ? 0 : t);

    const fmt = (v) => (v >= 100 ? v.toFixed(0) : v.toFixed(1));
    const printed = $derived(parts.filter((p) => !p.reference).length);
    const refs = $derived(parts.length - printed);
</script>

<div class="model">
    <div class="canvas" class:ready={loaded} bind:this={host}></div>

    {#if !parts.length && loaded && !loading}
        <div class="hint">
            {root ? "This version has no exported model" : previewing ? "The current design has no exported model" : `Blank canvas · ${canvas.w} × ${canvas.d} × ${canvas.h} mm`}
        </div>
    {/if}

    {#if parts.length}
        <div class="toolbar">
            <div class="float" class:away={selecting} inert={selecting}><Segmented size="sm" bind:value={layout} options={[{ id: "assembled", label: "Assembled" }, { id: "print", label: "Print layout" }]} /></div>
            <ViewCube {viewer} />
        </div>

        {#if selecting}
            <div class="pick-wrap" transition:fly={{ y: -14, duration: ms(260), easing: cubicOut }}>
                <div class="pick-bar" role="status" aria-live="polite">
                    <span class="pick-icon" class:busy={pickState === "busy"} class:note={pickState === "note"} title={pickState === "busy" ? "Identifying…" : undefined}>
                        {#key pickState}
                            <span class="glyph" transition:scale={{ start: 0.5, duration: ms(200), easing: cubicOut }}>
                                {#if pickState === "busy"}<LoaderCircle size={14} strokeWidth={2.2} class="spin" />
                                {:else if pickState === "note"}<CircleAlert size={14} strokeWidth={2.2} />
                                {:else}<MousePointer2 size={13} strokeWidth={2.3} />{/if}
                            </span>
                        {/key}
                    </span>
                    <span class="pick-text" style:width={messageWidth ? messageWidth + "px" : null}>
                        {#key pickMessage}
                            <span class="message" in:fly={{ y: 10, duration: ms(220), delay: ms(110), easing: cubicOut }} out:fly={{ y: -10, duration: ms(130) }}>{pickMessage}</span>
                        {/key}
                        <span class="message measure" aria-hidden="true" bind:offsetWidth={messageWidth}>{pickMessage}</span>
                    </span>
                    {#if pickState !== "note"}
                        <span class="pick-more" transition:slide={{ axis: "x", duration: ms(240), easing: cubicOut }}>
                            <span><kbd>Shift</kbd> adds more</span>
                        </span>
                    {/if}
                    {#if myPicks.length}
                        <span class="pick-count" transition:slide={{ axis: "x", duration: ms(240), easing: cubicOut }}>
                            <span class="chip">
                                {#key myPicks.length}<span class="n" in:fly={{ y: 5, duration: ms(180) }}>{myPicks.length}</span>{/key}
                                selected
                                <button onclick={clearPicks} title="Clear selection" aria-label="Clear selection"><X size={11} strokeWidth={2.4} /></button>
                            </span>
                        </span>
                    {/if}
                    <button class="done" onclick={() => (ui.picking = false)} title="Stop selecting (Esc)">Done</button>
                </div>
            </div>
        {/if}

        <div class="parts" class:away={selecting} inert={selecting}>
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
    .float :global(.segmented) {
        background: var(--raised);
        backdrop-filter: blur(12px);
        box-shadow: var(--shadow-sm);
    }
    /* Controls that step aside while selecting, and come back after. */
    .float, .parts {
        transition: opacity 0.26s var(--ease), transform 0.32s var(--ease), visibility 0s linear 0s;
    }
    .float.away, .parts.away {
        opacity: 0;
        visibility: hidden;
        pointer-events: none;
        transition: opacity 0.2s var(--ease), transform 0.28s var(--ease), visibility 0s linear 0.28s;
    }
    .float.away { transform: translateY(-8px); }
    .parts.away { transform: translateY(12px); }
    .pick-wrap {
        position: absolute;
        left: 0;
        right: 0;
        top: 14px;
        display: flex;
        justify-content: center;
        pointer-events: none;
    }
    .pick-bar {
        pointer-events: auto;
        display: flex;
        align-items: center;
        height: 38px;
        padding: 0 4px 0 5px;
        border-radius: 999px;
        background: var(--raised);
        backdrop-filter: blur(12px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow-sm);
        color: var(--text);
        font-size: 13px;
        white-space: nowrap;
    }
    .pick-icon {
        position: relative;
        display: grid;
        flex: none;
        width: 28px;
        height: 28px;
        border-radius: 50%;
        background: var(--accent);
        color: var(--on-accent);
        transition: background 0.24s var(--ease), color 0.24s var(--ease);
    }
    .pick-icon.busy { background: var(--bg-3); color: var(--text); }
    .pick-icon.note { background: var(--warn-bg); color: var(--warn); }
    .pick-icon .glyph {
        grid-area: 1 / 1;
        display: grid;
        place-items: center;
    }
    /* Old and new messages share one cell while they cross; the cell's width follows the new one. */
    .pick-text {
        position: relative;
        display: grid;
        margin-left: 9px;
        overflow: hidden;
        transition: width 0.28s var(--ease);
    }
    .message {
        grid-area: 1 / 1;
        font-weight: 560;
        line-height: 38px;
    }
    .measure {
        position: absolute;
        visibility: hidden;
    }
    .pick-more, .pick-count {
        display: flex;
        overflow: hidden;
    }
    .pick-more > span {
        margin-left: 10px;
        padding-left: 10px;
        border-left: 1px solid var(--line-2);
        color: var(--muted);
        font-size: 12.5px;
        line-height: 16px;
    }
    kbd {
        display: inline-block;
        margin-right: 3px;
        padding: 0 5px;
        border: 1px solid var(--line-2);
        border-bottom-width: 2px;
        border-radius: 5px;
        font-family: inherit;
        font-size: 11px;
        font-weight: 600;
        line-height: 15px;
        color: var(--text-2);
        background: var(--bg-1);
    }
    .chip {
        display: flex;
        align-items: center;
        gap: 4px;
        height: 26px;
        margin-left: 10px;
        padding: 0 3px 0 10px;
        border-radius: 999px;
        background: color-mix(in srgb, var(--text) 7%, transparent);
        color: var(--text-2);
        font-size: 12.5px;
        font-weight: 560;
    }
    .chip .n {
        display: inline-block;
        min-width: 1ch;
        color: var(--text);
        font-variant-numeric: tabular-nums;
    }
    .chip button {
        display: grid;
        place-items: center;
        width: 20px;
        height: 20px;
        border-radius: 50%;
        color: var(--muted);
        transition: background 0.15s, color 0.15s;
    }
    .chip button:hover { background: color-mix(in srgb, var(--text) 10%, transparent); color: var(--text); }
    .done {
        flex: none;
        height: 30px;
        margin-left: 8px;
        padding: 0 14px;
        border-radius: 999px;
        background: var(--accent);
        color: var(--on-accent);
        font-size: 12.5px;
        font-weight: 600;
        transition: background 0.15s;
    }
    .done:hover { background: var(--accent-hover); }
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
        background: var(--accent-bg);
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
