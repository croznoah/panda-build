<script>
    import { formatDuration } from "./duration.js";
    // A model's reasoning trace. While it streams, the last few lines show in a
    // clipped window that fades out at the top; once done it folds into a
    // "Thought for Ns" line that opens the full trace.
    // With no item, a bare "Thinking" label holds the place until tokens arrive.
    import { ChevronRight, Sparkle } from "@lucide/svelte";
    import { slide } from "svelte/transition";
    import { cubicOut } from "svelte/easing";
    import { md } from "./markdown.js";

    let { item = null } = $props();
    let open = $state(false);
    let now = $state(Date.now());
    let clip = $state();

    const live = $derived(!item || item.streaming);
    // Reasoning summaries mark each phase with a bold line; the latest one names what it is doing.
    const heading = $derived.by(() => {
        const all = [...(item?.text || "").matchAll(/^\s*\*\*([^*\n]{3,80})\*\*\s*$/gm)];
        return all.at(-1)?.[1].trim() || "";
    });
    // The clipped window shows the body: heading lines are already the label.
    const plain = $derived(
        (item?.text || "")
            .replace(/^\s*\*\*[^*\n]+\*\*\s*$/gm, "")
            .replace(/\*\*([^*\n]+)\*\*/g, "$1")
            .replace(/\n{2,}/g, "\n")
            .trim(),
    );
    const elapsed = $derived(item?.started ? Math.max(0, Math.round((now - item.started) / 1000)) : 0);
    const fmt = formatDuration;

    $effect(() => {
        if (!live) return;
        const t = setInterval(() => (now = Date.now()), 1000);
        return () => clearInterval(t);
    });
    // Keep the newest line in view.
    $effect(() => {
        plain;
        if (clip) clip.scrollTop = clip.scrollHeight;
    });
</script>

{#if live}
    <div class="thinking live" role="status" aria-live="polite">
        <div class="head">
            <Sparkle size={13} class="spark" />
            <span class="shimmer">{heading || "Thinking"}</span>
            {#if elapsed >= 2}<span class="time">{fmt(elapsed)}</span>{/if}
        </div>
        {#if plain}
            <div class="clip selectable" bind:this={clip} aria-label="Reasoning so far">{plain}</div>
        {/if}
    </div>
{:else if item.text?.trim()}
    <div class="thinking done">
        <button class="head" aria-expanded={open} onclick={() => (open = !open)}>
            <Sparkle size={13} />
            <span class="label">{heading || "Thinking summary"}</span>
            {#if item.interrupted}<span class="time">Interrupted</span>
            {:else if item.seconds}<span class="time">{fmt(item.seconds)}</span>{/if}
            <ChevronRight size={13} class="chev" />
        </button>
        {#if open}
            <div class="full md selectable" transition:slide={{ duration: 220, easing: cubicOut }}>{@html md(item.text)}</div>
        {/if}
    </div>
{/if}

<style>
    .thinking {
        font-size: 13px;
        color: var(--muted);
        animation: rise 0.3s var(--ease);
    }
    .head {
        display: flex;
        align-items: center;
        gap: 7px;
        padding: 2px 2px;
        min-height: 24px;
        font: inherit;
        font-weight: 560;
        color: var(--muted);
        background: none;
        border: 0;
    }
    button.head {
        cursor: pointer;
        max-width: 100%;
        color: var(--text-2);
        border-radius: 8px;
        padding: 2px 6px 2px 2px;
        margin-left: -2px;
    }
    button.head:hover, button.head[aria-expanded="true"] { color: var(--text); }
    .head :global(svg), .time { flex: none; }
    .label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .head :global(.chev) {
        transition: transform 0.2s var(--ease);
    }
    button[aria-expanded="true"] :global(.chev) {
        transform: rotate(90deg);
    }
    .live .head :global(.spark) {
        color: var(--text-2);
        animation: spin 3.2s linear infinite;
    }
    .shimmer {
        max-width: 100%;
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
        background: linear-gradient(90deg, var(--muted) 0%, var(--muted) 35%, var(--text) 50%, var(--muted) 65%, var(--muted) 100%);
        background-size: 250% 100%;
        background-clip: text;
        -webkit-background-clip: text;
        color: transparent;
        animation: shimmer 1.8s linear infinite;
    }
    .time {
        font-weight: 500;
        font-variant-numeric: tabular-nums;
        opacity: 0.8;
    }
    /* The clipped window: about four lines, newest at the bottom, fading out above. */
    .clip {
        margin: 4px 0 0 20px;
        max-height: calc(1.5em * 4);
        overflow: hidden;
        font-size: 12.5px;
        line-height: 1.5;
        white-space: pre-wrap;
        overflow-wrap: anywhere;
        color: var(--text-2);
        opacity: 0.85;
        mask-image: linear-gradient(to bottom, transparent 0, #000 60%);
        -webkit-mask-image: linear-gradient(to bottom, transparent 0, #000 60%);
    }
    .full {
        margin: 6px 0 4px 8px;
        padding: 2px 0 2px 12px;
        border-left: 2px solid var(--line-2);
        max-height: 360px;
        overflow-y: auto;
        font-size: 14px;
        line-height: 1.55;
        color: var(--text-2);
    }
    .full :global(p) {
        margin: 0 0 8px;
    }
    .full :global(strong) {
        color: var(--text);
    }
    @keyframes shimmer {
        from {
            background-position: 100% 0;
        }
        to {
            background-position: -150% 0;
        }
    }
    @media (prefers-reduced-motion: reduce) {
        .shimmer {
            animation: none;
            color: var(--text-2);
        }
        .live .head :global(.spark) {
            animation: none;
        }
    }
</style>
