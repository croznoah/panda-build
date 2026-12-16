<script>
    // Move the design's joints and pull it apart. Each joint's track marks in red
    // where motion_check found parts colliding, and the handle turns red there.
    import { Move3d, RotateCcw, X, CircleAlert } from "@lucide/svelte";
    import { fly } from "svelte/transition";
    import { cubicOut } from "svelte/easing";
    import { prefersReducedMotion } from "svelte/motion";
    import { clashAt } from "./assembly.js";
    import { partLabel } from "./part-label.js";

    let { joints = [], values = $bindable({}), explode = $bindable(0), parts = [], onclose } = $props();
    const ms = (t) => (prefersReducedMotion.current ? 0 : t);
    const unit = (j) => (j.kind === "revolute" ? "°" : " mm");
    const span = (j) => j.range[1] - j.range[0] || 1;
    const at = (j, v) => ((v - j.range[0]) / span(j)) * 100;
    const value = (j) => values[j.name] ?? j.rest;
    // Whole degrees; sliders in steps that suit their travel.
    const stepOf = (j) => (j.kind === "revolute" ? (span(j) > 20 ? 1 : 0.5) : span(j) > 50 ? 1 : span(j) > 10 ? 0.5 : 0.1);
    const name = (n) => partLabel(parts.find((p) => p.name === n) || { name: n, info: {} });
    const moved = $derived(explode > 0 || joints.some((j) => value(j) !== j.rest));
    // Interpolate joint coordinates so coupled parts follow the same path as a manual drag.
    let resetFrame;
    function stopReset() {
        cancelAnimationFrame(resetFrame);
    }
    $effect(() => {
        joints;
        return stopReset;
    });
    function resetMotion(only = null) {
        stopReset();
        const start = performance.now();
        const duration = ms(240);
        const initial = explode;
        const moving = joints.filter((j) => !j.follows && (!only || only === j) && value(j) !== j.rest)
            .map((j) => ({ joint: j, from: value(j) }));
        function step(now) {
            const t = duration ? Math.min(1, Math.max(0, (now - start) / duration)) : 1;
            const remaining = 1 - cubicOut(t);
            if (!only) explode = initial * remaining;
            const next = { ...values };
            for (const { joint, from } of moving) {
                next[joint.name] = joint.rest + (from - joint.rest) * remaining;
            }
            values = t === 1 && !only ? {} : next;
            if (t < 1) resetFrame = requestAnimationFrame(step);
        }
        step(start);
    }
</script>

<div class="assembly" transition:fly={{ y: -6, duration: ms(200), easing: cubicOut }} role="dialog" aria-label="Move and explode">
    <header>
        <Move3d size={14} />
        <h3>Motion</h3>
        {#if joints.length}<span class="count">{joints.length} joint{joints.length === 1 ? "" : "s"}</span>{/if}
        <span class="grow"></span>
        <button class="icon" onclick={() => resetMotion()} disabled={!moved} title="Reset motion" aria-label="Reset motion"><RotateCcw size={13} /></button>
        <button class="icon" onclick={onclose} title="Close" aria-label="Close"><X size={14} /></button>
    </header>
    <label class="row">
        <span class="top"><span class="label">Exploded view</span><span class="val">{Math.round(explode * 100)}%</span></span>
        <input type="range" min="0" max="1" step="0.01" oninput={stopReset} bind:value={explode} />
    </label>
    {#each joints.filter((j) => !j.follows) as j (j.name)}
        {@const v = value(j)}
        {@const driven = joints.filter((k) => k.follows === j.name)}
        {@const clash = clashAt(j, v)}
        <label class="row" class:clash>
            <span class="top">
                <span class="label" title={`${name(j.child)} on ${name(j.parent)}`}>{j.label || j.name}</span>
                <span class="val">{+Number(v).toFixed(1)}{unit(j)}</span>
            </span>
            <span class="slider">
                <span class="marks" aria-hidden="true">
                    {#each j.clashes || [] as c, i (i)}
                        <i style:left={`${at(j, c.from)}%`} style:width={`max(3px, ${at(j, c.to) - at(j, c.from)}%)`}></i>
                    {/each}
                </span>
                <input type="range" aria-label={j.label || j.name} min={j.range[0]} max={j.range[1]} step={stepOf(j)} value={v} oninput={(e) => { stopReset(); values = { ...values, [j.name]: Number(e.currentTarget.value) }; }} ondblclick={() => resetMotion(j)} />
            </span>
            <span class="bounds" aria-hidden="true"><span>{j.range[0]}{unit(j)}</span><span>{j.range[1]}{unit(j)}</span></span>
            {#if clash}
                <span class="note"><CircleAlert size={11} /> {name(clash.part)} hits {name(clash.other)} here</span>
            {:else if j.clashes == null}
                <span class="note quiet">Collisions not checked</span>
            {:else if j.min_gap}
                <span class="note quiet">Minimum clearance {j.min_gap.mm.toFixed(2)} mm at {+Number(j.min_gap.at).toFixed(1)}{unit(j)}</span>
            {/if}
            {#if driven.length}
                <span class="note quiet">Also moves {driven.map((k) => `${k.label || name(k.child)}${k.ratio != null && k.ratio !== 1 ? ` (×${+Number(k.ratio).toFixed(3)})` : ""}`).join(", ")}</span>
            {/if}
        </label>
    {/each}
</div>

<style>
    .icon, .row, .val, .note, input[type="range"] {
        transition: color 160ms, background-color 160ms, opacity 160ms, accent-color 160ms;
    }
    .clash .val { color: var(--warn); }
    .assembly {
        position: absolute;
        top: 60px;
        max-height: calc(100% - 190px);
        overflow-y: auto;
        left: 14px;
        width: min(280px, calc(100% - 28px));
        padding: 6px 6px 8px;
        background: var(--raised);
        backdrop-filter: blur(14px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow);
        border-radius: 16px;
        z-index: 3;
    }
    header {
        display: flex;
        align-items: center;
        gap: 7px;
        padding: 4px 2px 4px 8px;
        color: var(--text);
    }
    h3 {
        margin: 0;
        font-size: 13px;
        font-weight: 650;
    }
    .grow {
        flex: 1;
    }
    .icon {
        display: grid;
        place-items: center;
        width: 26px;
        height: 26px;
        border-radius: 8px;
        color: var(--muted);
    }
    .icon:hover:not(:disabled) {
        background: var(--bg-2);
        color: var(--text);
    }
    .icon:disabled {
        opacity: 0.35;
    }
    .row {
        display: flex;
        flex-direction: column;
        gap: 4px;
        padding: 10px 8px;
        border-radius: 10px;
    }
    @container model (max-width: 570px) {
        .assembly { top: 108px; max-height: calc(100% - 270px); }
    }
    .row + .row { border-top: 1px solid var(--line); }
    .row:hover {
        background: var(--accent-bg);
    }
    .top {
        display: flex;
        justify-content: space-between;
        gap: 8px;
        font-size: 13px;
        font-weight: 550;
        color: var(--text);
    }
    .label {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }
    .val {
        font-family: var(--mono);
        font-size: 11.5px;
        color: var(--muted);
        font-variant-numeric: tabular-nums;
    }
    .slider {
        position: relative;
        display: block;
    }
    .marks {
        position: absolute;
        left: 8px;
        right: 8px;
        top: 50%;
        height: 4px;
        z-index: 1;
        transform: translateY(-50%);
        pointer-events: none;
    }
    .marks i {
        position: absolute;
        top: 0;
        bottom: 0;
        border-radius: 3px;
        background: var(--warn);
        opacity: 0.85;
    }
    input[type="range"] {
        width: 100%;
        accent-color: var(--accent);
        position: relative;
        display: block;
        margin: 0;
        cursor: pointer;
        background: transparent;
    }
    .clash input[type="range"] {
        accent-color: var(--warn);
    }
    .count { font-size: 11.5px; color: var(--muted); }
    .bounds {
        display: flex;
        justify-content: space-between;
        font-size: 11px;
        color: var(--muted);
    }
    .note {
        animation: fade 150ms var(--ease);
        display: flex;
        align-items: center;
        gap: 4px;
        font-size: 11px;
        color: var(--warn);
    }
    .note.quiet {
        color: var(--text-2);
    }
</style>
