<script>
    import { ChevronRight } from "@lucide/svelte";
    import { slide } from "svelte/transition";
    import { cubicOut } from "svelte/easing";
    import { prefersReducedMotion } from "svelte/motion";
    import { formatDuration } from "./duration.js";

    let { turn, clock, ontoggle, children } = $props();
    let open = $state(false);
    const motion = $derived({ duration: prefersReducedMotion.current ? 0 : 260, easing: cubicOut });
    // Where the time went, for turns that recorded it.
    const split = $derived(turn?.model_ms != null ? `Model ${formatDuration(Math.round(turn.model_ms / 1000))} · Panda's tools ${formatDuration(Math.round(turn.tool_ms / 1000))}` : undefined);
</script>

<div class="work">
    {#if turn}
        <div transition:slide={motion}>
            <button aria-expanded={open} title={split} onclick={() => { ontoggle(); open = !open; }}>
                Worked for {formatDuration(turn.seconds)}
                <ChevronRight size={15} aria-hidden="true" />
                <span class="rule"></span>
                {#if turn.time}
                    <time datetime={new Date(turn.time).toISOString()} title={new Date(turn.time).toLocaleString()}>
                        {clock.format(turn.time)}
                    </time>
                {/if}
            </button>
        </div>
    {/if}
    {#if !turn || open}
        <div class="body" transition:slide={motion}>
            <div class="details" class:open>{@render children()}</div>
        </div>
    {/if}
</div>

<style>
    button {
        display: flex;
        align-items: center;
        width: 100%;
        gap: 5px;
        padding: 3px 2px;
        color: var(--text-2);
        font-size: 13px;
        font-weight: 610;
        font-variant-numeric: tabular-nums;
        transition: color 160ms;
    }
    button:hover { color: var(--text); }
    button :global(svg) { transition: transform 240ms var(--ease); }
    button[aria-expanded="true"] :global(svg) { transform: rotate(90deg); }
    .rule {
        flex: 1;
        height: 1px;
        margin: 0 6px;
        background: var(--line-2);
    }
    time { font-size: 12px; font-weight: 520; }
    .body { display: flow-root; }
    .details { display: flex; flex-direction: column; gap: 14px; }
    .open {
        margin: 10px 0 0 4px;
        padding: 2px 0 2px 14px;
        border-left: 1px solid var(--line-2);
    }
    @media (prefers-reduced-motion: reduce) {
        button, button :global(svg) { transition: none; }
    }
</style>
