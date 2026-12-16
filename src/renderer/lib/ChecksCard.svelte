<script>
    // The model's own measured checks at the end of a turn that rebuilt it. All
    // passing reads as one quiet line; failures open up and lead.
    import { CircleCheck, CircleAlert, ChevronRight, TriangleAlert } from "@lucide/svelte";
    import { cubicOut } from "svelte/easing";
    import { slide } from "svelte/transition";
    import { prefersReducedMotion } from "svelte/motion";

    let { block } = $props();
    const items = $derived(block.items || []);
    const failing = $derived(items.filter((r) => r.passed === false));
    const warnings = $derived(block.warnings || []);
    let open = $state(null);
    const shown = $derived(open ?? (failing.length > 0 || warnings.length > 0));
    const ordered = $derived([...failing, ...items.filter((r) => r.passed !== false)]);
    const symbols = { ">=": "≥", "<=": "≤", "==": "=" };
    const target = (r) => (r.op === "is" ? "" : `${symbols[r.op] || r.op} ${Array.isArray(r.target) ? r.target.join(" to ") : r.target}${r.unit ? " " + r.unit : ""}`);
    const value = (r) => `${r.value}${r.unit && r.op !== "is" ? " " + r.unit : ""}`;
</script>

<div class="checks" class:bad={failing.length || warnings.length}>
    <button class="head" onclick={() => (open = !shown)} aria-expanded={shown}>
        {#if failing.length || warnings.length}<CircleAlert size={15} />{:else}<CircleCheck size={15} />{/if}
        <span class="title">
            {#if !items.length}Model checks
            {:else if failing.length && items.length === 1}1 check failed
            {:else if failing.length}{items.length - failing.length} of {items.length} checks passed
            {:else}{items.length} check{items.length === 1 ? "" : "s"} passed{/if}
            {#if warnings.length}<span class="warn-count"> · {warnings.length} warning{warnings.length === 1 ? "" : "s"}</span>{/if}
        </span>
        <span class="chev" class:open={shown}><ChevronRight size={14} /></span>
    </button>
    {#if shown}
        <div class="body" transition:slide={{ duration: prefersReducedMotion.current ? 0 : 210, easing: cubicOut }}>
            {#if items.length}
                <div class="row labels"><span>Check</span><span>Actual</span><span>Target</span></div>
            {/if}
            {#each ordered as r, i (i)}
                <div class="row" class:fail={r.passed === false}>
                    <span class="name" title={r.source ? `${r.name} · ${r.source}` : r.name}>{r.name}</span>
                    <span class="val">{value(r)}</span>
                    <span class="tgt">{target(r)}</span>
                </div>
            {/each}
            {#each warnings as w, i (i)}
                <div class="row warning"><TriangleAlert size={12} /><span class="name">{w}</span></div>
            {/each}
        </div>
    {/if}
</div>

<style>
    .checks {
        margin: 2px 0 8px;
        border: 1px solid var(--line);
        border-radius: 12px;
        overflow: hidden;
    }
    .head {
        transition: color 160ms, background-color 150ms;
        display: flex;
        align-items: center;
        gap: 8px;
        width: 100%;
        padding: 11px 12px;
        color: var(--ok);
        font-size: 13px;
        text-align: left;
    }
    .bad .head {
        color: var(--warn);
    }
    .head:hover:not(:disabled) {
        background: var(--bg-2);
    }
    .title {
        flex: 1;
        color: var(--text);
        font-weight: 600;
    }
    .warn-count {
        color: var(--muted);
        font-weight: 500;
    }
    .chev {
        display: grid;
        color: var(--muted);
        transition: transform 0.21s var(--ease);
    }
    .chev.open {
        transform: rotate(90deg);
    }
    .body {
        border-top: 1px solid var(--line);
        padding: 4px 0 0;
        display: grid;
        grid-template-columns: minmax(0, 1fr) fit-content(27%) fit-content(30%);
        column-gap: 10px;
    }
    .row {
        transition: background-color 180ms;
        display: grid;
        grid-column: 1 / -1;
        grid-template-columns: subgrid;
        text-align: right;
        overflow-wrap: anywhere;
        align-items: baseline;
        padding: 4px 12px;
        font-size: 12.5px;
    }
    .row.labels {
        color: var(--muted);
        font-size: 11px;
        font-weight: 600;
    }
    .row > :first-child { text-align: left; }
    .row.fail {
        background: var(--warn-bg);
    }
    .row.fail .name, .row.fail .val {
        color: var(--warn);
    }
    .name {
        min-width: 0;
        text-align: left;
    }
    .val {
        font-family: var(--mono);
        font-size: 12px;
    }
    .tgt {
        font-size: 11.5px;
        color: var(--muted);
        font-variant-numeric: tabular-nums;
    }
    .row:last-child:not(.warning) { margin-bottom: 6px; }
    .row.warning {
        grid-template-columns: auto 1fr;
        gap: 7px;
        margin-top: 4px;
        padding: 9px 12px;
        border-top: 1px solid var(--line);
        align-items: center;
        color: var(--muted);
    }
    .row.warning :global(svg) {
        color: var(--warn);
    }
</style>
