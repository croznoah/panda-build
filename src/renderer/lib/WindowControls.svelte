<script>
    // The window has no system title bar, so each page header ends with these.
    // macOS keeps its own traffic lights at the header's left: this only centres them on it.
    import { Minus, X } from "@lucide/svelte";
    import { appWindow } from "./ui.svelte.js";

    let anchor = $state();
    $effect(() => {
        if (!appWindow.mac || !anchor) return;
        const header = anchor.closest("header");
        if (!header) return;
        const place = () => {
            const r = header.getBoundingClientRect();
            window.panda.window.lights(r.top + r.height / 2 - 8);
        };
        place();
        const ro = new ResizeObserver(place);
        ro.observe(header);
        return () => ro.disconnect();
    });
</script>

{#if appWindow.mac}
    <span bind:this={anchor} hidden></span>
{:else}
    <div class="window-controls">
        <button title="Minimize" aria-label="Minimize window" onclick={() => window.panda.window.minimize()}>
            <Minus size={18} />
        </button>
        <button
            title={appWindow.maximized ? "Restore" : "Maximize"}
            aria-label={appWindow.maximized ? "Restore window" : "Maximize window"}
            onclick={() => window.panda.window.toggleMaximize()}
        >
            <svg width="15" height="15" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round" aria-hidden="true">
                {#if appWindow.maximized}
                    <rect x="2" y="5" width="9" height="9" rx="2" />
                    <path d="M5 5V4a2 2 0 0 1 2-2h5a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-1" />
                {:else}
                    <rect x="2.5" y="2.5" width="11" height="11" rx="2.5" />
                {/if}
            </svg>
        </button>
        <button class="close" title="Close" aria-label="Close window" onclick={() => window.panda.window.close()}>
            <X size={18} />
        </button>
    </div>
{/if}

<style>
    .window-controls {
        display: flex;
        align-items: center;
        gap: 6px;
        margin-left: 4px;
    }
    button {
        display: inline-grid;
        place-items: center;
        width: 34px;
        height: 34px;
        border-radius: 999px;
        background: var(--bg-3);
        color: var(--text);
        transition:
            background 0.18s var(--ease),
            color 0.18s var(--ease);
    }
    button:hover {
        background: color-mix(in srgb, var(--text) 14%, var(--bg-3));
    }
    .close:hover {
        background: #e5484d;
        color: #fff;
    }
</style>
