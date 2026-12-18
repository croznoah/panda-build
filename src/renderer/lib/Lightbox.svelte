<script>
    import { X } from "@lucide/svelte";
    import { onMount } from "svelte";
    let { src, onclose } = $props();
    onMount(() => {
        const esc = (e) => e.key === "Escape" && onclose();
        addEventListener("keydown", esc);
        return () => removeEventListener("keydown", esc);
    });
</script>

<button class="lightbox" onclick={onclose} aria-label="Dismiss enlarged photo">
    <img {src} alt="Full size" />
</button>
<button class="close" title="Close photo" aria-label="Close photo" onclick={onclose}><X size={20} /></button>

<style>
    /* Below the 60px title bar, clear of the window's own close button. */
    .close {
        position: fixed;
        right: 20px;
        top: 72px;
        z-index: 46;
        display: grid;
        place-items: center;
        width: 40px;
        height: 40px;
        border-radius: 50%;
        color: var(--text);
        background: var(--surface);
        box-shadow: var(--shadow);
    }
    .close:hover { background: var(--bg-2); }
    .lightbox {
        position: fixed;
        inset: 0;
        z-index: 45;
        background: rgba(5, 6, 8, 0.86);
        display: grid;
        place-items: center;
        padding: 40px;
        cursor: zoom-out;
        animation: rise 0.15s ease;
    }
    img {
        max-width: 100%;
        max-height: 100%;
        border-radius: 10px;
        background: #fff;
        box-shadow: 0 30px 80px rgba(0, 0, 0, 0.6);
    }
</style>
