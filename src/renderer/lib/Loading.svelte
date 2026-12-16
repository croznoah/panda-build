<script>
    // Centred spinner for content that is on its way. It fades in after a beat,
    // so quick loads don't flash it.
    import { LoaderCircle } from "@lucide/svelte";
    let { label = "Loading…" } = $props();
</script>

<div class="loading" role="status" aria-live="polite">
    <LoaderCircle size={18} class="spin" />
    <span>{label}</span>
</div>

<style>
    .loading {
        position: absolute;
        inset: 0;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: 10px;
        padding: 24px;
        color: var(--muted);
        font-size: 12.5px;
        text-align: center;
        pointer-events: none;
        animation: appear 0.2s var(--ease) 0.15s both;
    }
    span {
        max-width: 320px;
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
    }
    @keyframes appear {
        from {
            opacity: 0;
        }
    }
</style>
