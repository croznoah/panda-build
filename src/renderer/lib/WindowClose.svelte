<script>
    // The window has no system title bar (frame: false), so each page header ends with this.
    import { X } from "@lucide/svelte";
</script>

<button class="window-close" title="Close" aria-label="Close window" onclick={() => window.panda.window.close()}>
    <X size={18} />
</button>

<style>
    .window-close {
        display: inline-grid;
        place-items: center;
        width: 34px;
        height: 34px;
        margin-left: 4px;
        border-radius: 999px;
        background: var(--bg-3);
        color: var(--text);
        transition:
            background 0.18s var(--ease),
            color 0.18s var(--ease);
    }
    .window-close:hover {
        background: #e5484d;
        color: #fff;
    }
</style>
