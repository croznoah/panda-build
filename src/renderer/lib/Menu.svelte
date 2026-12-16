<script>
    // Small popover menu anchored to its trigger. Items: { label, icon, onclick, danger, disabled, shortcut } or "-" for a divider.
    // Clicking an item leaves focus and the text selection where they were, so edit commands act on them.
    import { onMount } from "svelte";
    import { Check } from "@lucide/svelte";
    import { ui } from "./ui.svelte.js";

    let { items, x, y, onclose, anchor = null, align = "left" } = $props();
    let el;

    onMount(() => {
        ui.menu = true;
        const away = (e) => !el?.contains(e.target) && !anchor?.contains(e.target) && onclose();
        const esc = (e) => e.key === "Escape" && onclose();
        setTimeout(() => addEventListener("pointerdown", away), 0);
        addEventListener("keydown", esc);
        addEventListener("blur", onclose);
        // Keep the menu on screen.
        const r = el.getBoundingClientRect();
        if (r.bottom > innerHeight - 8) el.style.top = Math.max(8, y - r.height) + "px";
        if (r.right > innerWidth - 8) el.style.left = Math.max(8, innerWidth - 8 - r.width) + "px";
        return () => {
            ui.menu = false;
            removeEventListener("pointerdown", away);
            removeEventListener("keydown", esc);
            removeEventListener("blur", onclose);
        };
    });
</script>

<div class="menu" bind:this={el} role="menu" style="top:{y}px;{align === 'right' ? `right:${innerWidth - x}px` : `left:${x}px`}">
    {#each items as item}
        {#if item === "-"}
            <div class="sep"></div>
        {:else}
            <button
                role={item.role || "menuitem"}
                aria-checked={item.checked}
                class:danger={item.danger}
                disabled={item.disabled}
                onmousedown={(e) => e.preventDefault()}
                onclick={() => {
                    onclose();
                    item.onclick();
                }}
            >
                {#if item.icon}<item.icon size={15} />{/if}
                <span class="lbl">{item.label}{#if item.note}<small>{item.note}</small>{/if}</span>
                {#if item.shortcut}<kbd>{item.shortcut}</kbd>{/if}
                {#if item.checked}<Check size={15} class="check" />{/if}
            </button>
        {/if}
    {/each}
</div>

<style>
    .lbl {
        flex: 1;
        display: flex;
        flex-direction: column;
        text-align: left;
    }
    .lbl small {
        font-size: 11.5px;
        color: var(--muted);
        font-weight: 480;
    }
    .menu {
        position: fixed;
        z-index: 80;
        min-width: 200px;
        padding: 6px;
        border-radius: 16px;
        background: var(--surface);
        border: 1px solid var(--line-2);
        box-shadow: var(--shadow-lg);
        animation: pop 0.18s var(--ease);
        transform-origin: top right;
    }
    button {
        display: flex;
        align-items: center;
        gap: 10px;
        width: 100%;
        min-height: 38px;
        padding: 6px 12px;
        border-radius: 10px;
        font-size: 14px;
        font-weight: 500;
        color: var(--text);
        text-align: left;
        transition: background 0.12s;
    }
    button:hover:not(:disabled) {
        background: var(--bg-2);
    }
    button:disabled {
        opacity: 0.4;
        cursor: default;
    }
    kbd {
        font: inherit;
        font-size: 12.5px;
        color: var(--muted);
        padding-left: 16px;
    }
    button :global(svg) {
        color: var(--muted);
    }
    button[aria-checked="true"] {
        font-weight: 600;
    }
    button :global(.check) {
        color: var(--text);
    }
    .danger,
    .danger :global(svg) {
        color: var(--bad);
    }
    .sep {
        height: 1px;
        margin: 5px 6px;
        background: var(--line);
    }
</style>
