<script>
    // Pill segmented control whose thumb slides to the selected option.
    let { options, value = $bindable(), size = "md", onchange = null } = $props();
    let buttons = $state([]);
    let thumb = $state({ x: 0, w: 0, ready: false });

    function measure() {
        const i = options.findIndex((o) => o.id === value);
        const b = buttons[i];
        if (b) thumb = { x: b.offsetLeft, w: b.offsetWidth, ready: thumb.ready || thumb.w > 0 };
    }
    $effect(() => {
        value;
        options.length;
        requestAnimationFrame(measure);
    });
    $effect(() => {
        const ro = new ResizeObserver(measure);
        for (const b of buttons) b && ro.observe(b);
        return () => ro.disconnect();
    });
</script>

<div class="segmented {size}" role="tablist">
    <span class="thumb" class:ready={thumb.ready} style="transform:translateX({thumb.x - 3}px);width:{thumb.w}px" class:hidden={!thumb.w}></span>
    {#each options as o, i (o.id)}
        <button
            type="button"
            bind:this={buttons[i]}
            role="tab"
            aria-selected={value === o.id}
            class:on={value === o.id}
            aria-label={o.label || o.title}
            title={o.title || o.label}
            onclick={() => {
                value = o.id;
                onchange?.(o.id);
            }}
        >
            {#if o.icon}<o.icon size={size === "sm" ? 14 : 15} />{/if}
            {#if o.label}<span>{o.label}</span>{/if}
            {#if o.badge}<i class="badge"></i>{/if}
        </button>
    {/each}
</div>

<style>
    .segmented {
        position: relative;
        display: inline-flex;
        padding: 3px;
        border-radius: 999px;
        background: var(--bg-2);
        border: 1px solid var(--line);
        flex: none;
    }
    .thumb {
        position: absolute;
        top: 3px;
        bottom: 3px;
        left: 3px;
        border-radius: 999px;
        background: var(--surface);
        box-shadow: var(--shadow-sm);
        border: 1px solid var(--line-2);
    }
    .thumb.ready {
        transition:
            transform 0.32s var(--ease),
            width 0.32s var(--ease);
    }
    .thumb.hidden {
        opacity: 0;
    }
    button {
        position: relative;
        display: inline-flex;
        align-items: center;
        gap: 7px;
        height: 30px;
        padding: 0 14px;
        border-radius: 999px;
        font-size: 13px;
        font-weight: 560;
        color: color-mix(in srgb, var(--text-2) 50%, var(--muted));
        transition: color 0.2s var(--ease);
        z-index: 1;
    }
    .sm button {
        height: 26px;
        padding: 0 11px;
        font-size: 12.5px;
    }
    button:hover:not(.on) {
        background: var(--accent-bg);
    }
    button:hover,
    button.on {
        color: var(--text);
    }
    .badge {
        position: absolute;
        top: 5px;
        right: 6px;
        width: 6px;
        height: 6px;
        border-radius: 50%;
        background: var(--text);
        animation: pop 0.3s var(--spring);
    }
</style>
