<script>
    // The model's own measured checks at the end of a turn that rebuilt it. All
    // passing reads as one quiet line; failures open up and lead.
    import { CircleCheck, CircleAlert, ChevronRight, TriangleAlert } from "@lucide/svelte";
    import { slide } from "svelte/transition";
    import { prefersReducedMotion } from "svelte/motion";

    let { block } = $props();
    const items = $derived(block.items || []);
    const failing = $derived(items.filter((r) => r.passed === false));
    const warnings = $derived(block.warnings || []);
    let open = $state(false);
    const shown = $derived(open || failing.length > 0);
    const ordered = $derived([...failing, ...items.filter((r) => r.passed !== false)]);
    const target = (r) => (r.op === "is" ? "" : `${r.op} ${Array.isArray(r.target) ? r.target.join(" to ") : r.target}${r.unit ? " " + r.unit : ""}`);
    const value = (r) => `${r.value}${r.unit && r.op !== "is" ? " " + r.unit : ""}`;
</script>

<div class="checks" class:bad={failing.length}>
    <button class="head" onclick={() => (open = !open)} aria-expanded={shown} disabled={failing.length > 0 && !items.length}>
        {#if failing.length}<CircleAlert size={15} />{:else}<CircleCheck size={15} />{/if}
        <span class="title">
            {#if !items.length}Model checks
            {:else if failing.length}{failing.length} of {items.length} check{items.length === 1 ? "" : "s"} fail{failing.length === 1 ? "s" : ""}
            {:else}All {items.length} check{items.length === 1 ? "" : "s"} pass{/if}
            {#if warnings.length}<span class="warn-count"> · {warnings.length} warning{warnings.length === 1 ? "" : "s"}</span>{/if}
        </span>
        {#if !failing.length}<span class="chev" class:open={shown}><ChevronRight size={14} /></span>{/if}
    </button>
    {#if shown}
        <div class="body" transition:slide={{ duration: prefersReducedMotion.current ? 0 : 200 }}>
            {#each ordered as r (r.name)}
                <div class="row" class:fail={r.passed === false}>
                    <span class="name" title={r.source ? `From: ${r.source}` : ""}>{r.name}</span>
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
        display: flex;
        align-items: center;
        gap: 8px;
        width: 100%;
        padding: 8px 12px;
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
        transition: transform 0.18s var(--ease);
    }
    .chev.open {
        transform: rotate(90deg);
    }
    .body {
        border-top: 1px solid var(--line);
        padding: 4px 0;
    }
    .row {
        display: grid;
        grid-template-columns: 1fr auto auto;
        gap: 10px;
        align-items: baseline;
        padding: 4px 12px;
        font-size: 12.5px;
    }
    .row.fail .name, .row.fail .val {
        color: var(--warn);
    }
    .name {
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }
    .val {
        font-family: var(--mono);
        font-size: 12px;
    }
    .tgt {
        font-size: 11.5px;
        color: var(--muted);
        white-space: nowrap;
    }
    .row.warning {
        grid-template-columns: auto 1fr;
        align-items: center;
        color: var(--muted);
    }
    .row.warning .name {
        white-space: normal;
    }
</style>
