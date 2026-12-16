<script>
    import { onMount, untrack } from "svelte";
    import { Eye, EyeOff, Layers, LoaderCircle, X, MousePointer2, CircleAlert, Box, History, ScanEye, SlidersHorizontal, Move3d } from "@lucide/svelte";
    import ParamsPanel from "./ParamsPanel.svelte";
    import AssemblyControls from "./AssemblyControls.svelte";
    import { jointPoses, explodePoses, combinePoses } from "./assembly.js";
    import { fly, scale, slide } from "svelte/transition";
    import { cubicOut } from "svelte/easing";
    import { prefersReducedMotion } from "svelte/motion";
    import { Viewer, printMove, placement } from "./viewer.js";
    import { loadParts } from "./render-service.js";
    import { applyTheme, ghostColor } from "./theme-color.js";
    import { partLabel } from "./part-label.js";
    import ViewCube from "./ViewCube.svelte";
    import Segmented from "./Segmented.svelte";
    import ProjectImage from "./ProjectImage.svelte";
    import { ui, addPick, clearPicks } from "./ui.svelte.js";

    // root: where the parts come from ("" = the working files). ghostRoot: another set
    // drawn as a translucent ghost over them, for comparing versions. previewing: a
    // saved version is in view, so nothing can be picked.
    // progress: Panda's stage, plan, builds and latest check image for this design; live: it is working on it now.
    let { previews = $bindable(), projectId, version, active, root = "", ghostRoot = null, previewing = false, canvas = { w: 220, d: 220, h: 250 }, edges = true, theme, progress = null, live = false, askPanda = null, filesVersion = 0, locked = false } = $props();

    // Each model Panda builds during a turn can be looked at again while it keeps working.
    const builds = $derived(!root && !previewing ? progress?.builds || [] : []);
    let viewing = $state(null); // the number of an earlier build in view, or null for the latest
    $effect(() => {
        if (viewing != null && !builds.some((b) => b.n === viewing)) viewing = null;
    });
    const latest = $derived(builds.at(-1));
    const shownBuild = $derived(builds.find((b) => b.n === viewing) || latest);
    const source = $derived(viewing != null ? `.panda/builds/${viewing}/` : root);
    let stripEl = $state();
    $effect(() => {
        builds.length;
        viewing;
        stripEl?.querySelector(".step.on")?.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
    });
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
    const canPick = $derived(!source && !previewing);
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
        loadAssembly(mine);
        loading = true;
        const [shownProject, shownLayout] = loadedFor.split("|");
        const newDesign = shownProject !== projectId;
        const next = await loadParts(projectId, layout, null, source, layout === "print" ? { ...canvas } : undefined, untrack(() => theme));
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
        const switching = !newDesign && shownLayout !== layout;
        if (newDesign) hidden = new Set();
        const from = switching ? layoutMoves(parts, next, layout) : null;
        loadedFor = projectId + "|" + layout;
        const old = parts;
        for (const p of next) p.preview = viewer.partPreview(p);
        parts = next;
        // A rebuild, an earlier build or a saved version keeps the camera where it is.
        if (newDesign || switching) viewer.autoFrame = true;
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
        source;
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

    // ---- parameters panel and motion ----------------------------------
    let paramsOpen = $state(localStorage.getItem("paramsOpen") === "1");
    let paramScope = $state(null);
    let motionOpen = $state(false);
    let assembly = $state(null); // out/assembly.json
    let jointValues = $state({});
    let explode = $state(0);
    $effect(() => localStorage.setItem("paramsOpen", paramsOpen ? "1" : "0"));
    const canParams = $derived(!source && !previewing);
    const joints = $derived(layout === "assembled" ? assembly?.joints || [] : []);
    const canMove = $derived(layout === "assembled" && !previewing && (joints.length > 0 || printed > 1));
    $effect(() => {
        if (!canMove) motionOpen = false;
    });
    async function loadAssembly(mine) {
        let next = null;
        try {
            const file = await window.panda.files.read(projectId, source + "out/assembly.json");
            next = file?.kind === "text" && file.text ? JSON.parse(file.text) : null;
        } catch {}
        if (mine !== seq) return;
        // Joints that no longer exist forget their values.
        const names = new Set((next?.joints || []).map((j) => j.name));
        jointValues = Object.fromEntries(Object.entries(jointValues).filter(([k]) => names.has(k)));
        assembly = next;
    }
    $effect(() => {
        projectId;
        untrack(() => {
            jointValues = {};
            explode = 0;
            motionOpen = false;
            paramScope = null;
        });
    });
    // Part boxes in assembled place, for the exploded view.
    const boxes = $derived(
        parts.filter((p) => !p.reference).map((p) => {
            p.geometry.computeBoundingBox?.();
            return { name: p.name, box: p.geometry.boundingBox.clone().applyMatrix4(placement(p)) };
        }),
    );
    $effect(() => {
        if (!viewer) return;
        const on = layout === "assembled" && (motionOpen || explode > 0 || Object.keys(jointValues).length);
        const poses = on ? combinePoses(jointPoses(joints, jointValues), explodePoses(boxes, motionOpen ? explode : 0)) : null;
        viewer.setPoses(poses);
    });
    $effect(() => {
        if (!paramsOpen || !canParams) viewer?.setFocus(null);
    });
    $effect(() => {
        if (!active) return;
        const key = (e) => {
            if (e.ctrlKey || e.metaKey || e.altKey || ui.menu || ui.lightbox || ui.settings) return;
            if (e.target.closest?.("input, textarea, [contenteditable=true], select")) return;
            if (e.key.toLowerCase() === "p" && canParams && parts.length) {
                e.preventDefault();
                paramsOpen = !paramsOpen;
            } else if (e.key === "Escape" && paramsOpen && !ui.picking) {
                paramsOpen = false;
            }
        };
        addEventListener("keydown", key);
        return () => removeEventListener("keydown", key);
    });

    // Selecting takes over the view: the layout switch and parts list step aside.
    const selecting = $derived(ui.picking && canPick);
    const pickState = $derived(pickBusy ? "busy" : pickNote ? "note" : "idle");
    // While a click is being identified only the icon changes, so the bar stays still between picks.
    const pickMessage = $derived(pickNote || "Click a face or edge");
    let messageWidth = $state(0);
    const ms = (t) => (prefersReducedMotion.current ? 0 : t);

    const fmt = (v) => (v >= 100 ? v.toFixed(0) : v.toFixed(1));

    // While Panda works, parts it has planned but not built yet stand on the canvas as boxes.
    const planned = $derived(
        live && !source && !previewing && layout === "assembled" ? (progress?.plan?.parts || []).filter((p) => !parts.some((q) => q.name === p.name)) : [],
    );
    $effect(() => {
        viewer?.setPlanned(planned.map((p) => ({ name: p.name, label: p.label, size: [...p.size], center: [...p.center], reference: p.reference })));
    });
    $effect(() => {
        projectId;
        viewing = null;
    });
    // The latest picture Panda checked its model with, until the user closes it.
    let dismissed = $state(0);
    const look = $derived(live && !previewing && progress?.look?.at > dismissed ? progress.look : null);
    const checksText = (c) => (c ? ` · ${c.passed}/${c.total} checks` : "");
    const printed = $derived(parts.filter((p) => !p.reference).length);
    const refs = $derived(parts.length - printed);
</script>

<div class="model" class:side={paramsOpen && canParams && parts.length && !selecting}>
    <div class="canvas" class:ready={loaded} bind:this={host}></div>

    {#if !parts.length && !planned.length && loaded && !loading}
        <div class="hint">
            {root ? "This version has no exported model" : previewing ? "The current design has no exported model" : `Blank canvas · ${canvas.w} × ${canvas.d} × ${canvas.h} mm`}
        </div>
    {/if}

    {#if parts.length || planned.length}
        <div class="toolbar">
            {#if parts.length}
                <div class="float" class:away={selecting} inert={selecting}><Segmented size="sm" bind:value={layout} options={[{ id: "assembled", label: "Assembled" }, { id: "print", label: "Print layout" }]} /></div>
            {:else}<span></span>{/if}
            {#if parts.length}
                <div class="tools float" class:away={selecting} inert={selecting}>
                    {#if canMove}
                        <button class="tool" class:on={motionOpen} onclick={() => (motionOpen = !motionOpen)} aria-pressed={motionOpen} title={joints.length ? "Move joints and explode" : "Exploded view"}>
                            <Move3d size={15} />{#if joints.length}<span class="badge">{joints.length}</span>{/if}
                        </button>
                    {/if}
                    {#if canParams}
                        <button class="tool" class:on={paramsOpen} onclick={() => (paramsOpen = !paramsOpen)} aria-pressed={paramsOpen} title="Parameters (P)"><SlidersHorizontal size={15} /></button>
                    {/if}
                </div>
            {/if}
            <span class="grow"></span>
            <ViewCube {viewer} />
        </div>
    {/if}

    {#if motionOpen && canMove && !selecting}
        <AssemblyControls {joints} {parts} bind:values={jointValues} bind:explode onclose={() => (motionOpen = false)} />
    {/if}

    {#if paramsOpen && canParams && parts.length && !selecting}
        <ParamsPanel {projectId} {version} {filesVersion} {parts} {locked} {askPanda} bind:scope={paramScope} onfocus={(names) => viewer?.setFocus(names)} onclose={() => (paramsOpen = false)} />
    {/if}

    {#if viewing != null && shownBuild}
        <div class="earlier" transition:fly={{ y: -10, duration: ms(220), easing: cubicOut }}>
            <History size={14} />
            <span>Build {shownBuild.n} of {latest.n}{live ? " · Panda is still working" : ""}</span>
            <button onclick={() => (viewing = null)}>Back to latest</button>
        </div>
    {/if}

    {#if look}
        {#key look.at}
            <div class="look" in:fly={{ x: 16, duration: ms(260), easing: cubicOut }}>
                <div class="look-head">
                    <ScanEye size={13} />
                    <span title={look.caption}>{look.caption || "Checked the model"}</span>
                    <button onclick={() => (dismissed = look.at)} title="Hide" aria-label="Hide Panda's check image"><X size={12} /></button>
                </div>
                <ProjectImage {projectId} rel={look.image} alt={look.caption} class="look-img" />
            </div>
        {/key}
    {/if}

    {#if builds.length && shownBuild && !selecting}
        <div class="builds" transition:fly={{ y: 12, duration: ms(260), easing: cubicOut }}>
            <div class="build-text">
                <span class="build-title"><strong>Build {shownBuild.n}</strong>{shownBuild.caption ? ` · ${shownBuild.caption}` : ""}</span>
                <span class="build-change">{shownBuild.change}{checksText(shownBuild.checks)}</span>
            </div>
            <div class="steps" bind:this={stripEl}>
                {#each builds as b (b.n)}
                    <button
                        class="step"
                        class:on={b === shownBuild}
                        class:fail={b.checks && b.checks.passed < b.checks.total}
                        onclick={() => (viewing = b === latest ? null : b.n)}
                        title={`Build ${b.n}${b.caption ? ": " + b.caption : ""}\n${b.change}${checksText(b.checks)}`}
                        aria-pressed={b === shownBuild}
                        in:scale={{ start: 0.6, duration: ms(220) }}>{b.n}</button>
                {/each}
                {#if live}<span class="step next" title="Panda is working on the next build"><LoaderCircle size={12} class="spin" /></span>{/if}
            </div>
        </div>
    {/if}

    {#if parts.length || planned.length}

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
            <div class="parts-head"><Layers size={13} />
                {#if parts.length}{printed} part{printed === 1 ? "" : "s"}{refs ? ` · ${refs} reference` : ""}{planned.length ? ` · ${planned.length} still planned` : ""}
                {:else}{planned.length} planned part{planned.length === 1 ? "" : "s"}{/if}</div>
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
            {#each planned as p (p.name)}
                <div class="part planned" title="Planned: Panda has not built this part yet">
                    <span class="preview ghostbox"><Box size={18} strokeWidth={1.6} /></span>
                    <span class="ptext">
                        <span class="pname">{p.label || partLabel({ name: p.name, reference: p.reference, info: {} })}<span class="reftag">{p.reference ? "reference" : "planned"}</span></span>
                        <span class="dims">≈ {p.size.map(fmt).join(" × ")} mm</span>
                    </span>
                </div>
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
        container: model / inline-size;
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
    .grow {
        flex: 1;
    }
    .tools {
        display: flex;
        gap: 4px;
        padding: 3px;
        border-radius: 12px;
        background: var(--raised);
        backdrop-filter: blur(12px);
        box-shadow: var(--shadow-sm);
    }
    .tool {
        position: relative;
        display: grid;
        place-items: center;
        width: 30px;
        height: 28px;
        border-radius: 9px;
        color: var(--muted);
    }
    .tool:hover {
        color: var(--text);
        background: var(--bg-2);
    }
    .tool.on {
        background: var(--accent);
        color: var(--on-accent);
    }
    .badge {
        position: absolute;
        right: 1px;
        top: 0;
        min-width: 13px;
        height: 13px;
        padding: 0 3px;
        border-radius: 7px;
        font-size: 9px;
        font-weight: 700;
        line-height: 13px;
        background: var(--text);
        color: var(--bg);
    }
    /* With the parameters panel open, the right-hand overlays move to its left. */
    .model.side .toolbar {
        right: 358px;
    }
    .model.side .builds {
        right: 358px;
    }
    .model.side .look {
        display: none;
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
    .part.planned:hover {
        background: none;
    }
    .ghostbox {
        display: grid;
        place-items: center;
        border: 1.5px dashed var(--line-2);
        border-radius: 10px;
        color: var(--muted);
        filter: none;
    }
    /* Floating cards on the canvas share one look. */
    .builds, .look, .earlier {
        position: absolute;
        background: var(--raised);
        backdrop-filter: blur(12px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow);
    }
    .builds {
        right: 14px;
        bottom: 14px;
        width: min(380px, calc(100% - 330px));
        min-width: 230px;
        border-radius: 18px;
        padding: 10px 10px 8px 14px;
        display: flex;
        flex-direction: column;
        gap: 8px;
    }
    .build-text {
        display: flex;
        flex-direction: column;
        gap: 2px;
        min-width: 0;
        padding-right: 4px;
    }
    .build-title, .build-change {
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .build-title {
        font-size: 12.5px;
        color: var(--text);
    }
    .build-change {
        font-size: 11.5px;
        color: var(--muted);
    }
    .steps {
        display: flex;
        gap: 5px;
        overflow-x: auto;
        scrollbar-width: none;
        padding: 1px;
    }
    .step {
        flex: none;
        display: grid;
        place-items: center;
        min-width: 26px;
        height: 24px;
        padding: 0 6px;
        border-radius: 999px;
        font-size: 11.5px;
        font-weight: 600;
        font-variant-numeric: tabular-nums;
        color: var(--muted);
        background: var(--bg-2);
        position: relative;
        transition: background 0.15s, color 0.15s;
    }
    .step:hover {
        color: var(--text);
        background: var(--bg-3);
    }
    .step.on {
        background: var(--accent);
        color: var(--on-accent);
    }
    .step.fail::after {
        content: "";
        position: absolute;
        right: 1px;
        top: 1px;
        width: 6px;
        height: 6px;
        border-radius: 50%;
        background: var(--warn);
    }
    .step.next {
        background: none;
        border: 1.5px dashed var(--line-2);
    }
    .earlier {
        left: 50%;
        top: 14px;
        transform: translateX(-50%);
        display: flex;
        align-items: center;
        gap: 8px;
        height: 34px;
        padding: 0 4px 0 12px;
        border-radius: 999px;
        font-size: 12.5px;
        color: var(--text);
        white-space: nowrap;
    }
    .earlier button {
        height: 26px;
        padding: 0 11px;
        border-radius: 999px;
        background: var(--accent);
        color: var(--on-accent);
        font-size: 12px;
        font-weight: 600;
    }
    .earlier button:hover {
        background: var(--accent-hover);
    }
    .look {
        right: 14px;
        top: 132px;
        width: 230px;
        border-radius: 16px;
        padding: 8px;
        display: flex;
        flex-direction: column;
        gap: 7px;
    }
    .look-head {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 11.5px;
        color: var(--muted);
        padding: 0 2px 0 4px;
    }
    .look-head span {
        flex: 1;
        min-width: 0;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .look-head button {
        display: grid;
        place-items: center;
        width: 22px;
        height: 22px;
        border-radius: 50%;
        color: var(--muted);
    }
    .look-head button:hover {
        background: var(--bg-2);
        color: var(--text);
    }
    .look :global(.look-img) {
        width: 100%;
        aspect-ratio: 4 / 3;
    }
    /* Narrow canvas: the build strip moves up out of the parts list's way. */
    @container model (max-width: 640px) {
        .builds {
            width: auto;
            left: 14px;
            bottom: auto;
            top: 64px;
        }
        .look {
            display: none;
        }
    }
</style>
