<script>
    // Text-only page tabs: no track, just a pill that slides to the selected tab.
    let { options, value = $bindable(), onchange = null } = $props();
    let buttons = $state([]);
    let thumb = $state({ x: 0, w: 0, ready: false });

    function measure() {
        const b = buttons[options.findIndex((o) => o.id === value)];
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

<div class="tabs" role="tablist">
    <span class="thumb" class:ready={thumb.ready} class:hidden={!thumb.w} style="transform:translateX({thumb.x}px);width:{thumb.w}px"></span>
    {#each options as o, i (o.id)}
        <button
            type="button"
            role="tab"
            bind:this={buttons[i]}
            aria-selected={value === o.id}
            class:on={value === o.id}
            onclick={() => {
                value = o.id;
                onchange?.(o.id);
            }}
        >
            {#if o.icon}<o.icon size={15} />{/if}
            <span>{o.label}</span>
            {#if o.badge}<i class="badge"></i>{/if}
        </button>
    {/each}
</div>

<style>
    .tabs {
        position: relative;
        display: inline-flex;
        flex: none;
    }
    .thumb {
        position: absolute;
        top: 0;
        bottom: 0;
        left: 0;
        border-radius: 999px;
        background: var(--bg-2);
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
        z-index: 1;
        display: inline-flex;
        align-items: center;
        gap: 7px;
        height: 30px;
        padding: 0 16px;
        border-radius: 999px;
        font-size: 13.5px;
        font-weight: 560;
        color: var(--muted);
        transition: color 0.2s var(--ease);
    }
    button:hover,
    button.on {
        color: var(--text);
    }
    button:focus-visible {
        outline-offset: -2px;
    }
    .badge {
        position: absolute;
        top: 5px;
        right: 5px;
        width: 6px;
        height: 6px;
        border-radius: 50%;
        background: var(--text);
        animation: pop 0.3s var(--spring);
    }
</style>
