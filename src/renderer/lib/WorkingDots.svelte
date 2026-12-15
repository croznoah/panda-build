<script>
    // Four rounded squares that light up in turn, clockwise: Panda is working.
    // size: the whole 2×2 block in px. Takes the colour of the text around it.
    let { size = 10, label = null } = $props();
    const cell = $derived(Math.max(2, Math.round((size * 0.8) / 2)));
    const gap = $derived(Math.max(1, size - cell * 2));
</script>

<span
    class="working-dots"
    style:--cell="{cell}px"
    style:--gap="{gap}px"
    role={label ? "img" : undefined}
    aria-label={label}
    aria-hidden={label ? undefined : "true"}
><i></i><i></i><i></i><i></i></span>

<style>
    .working-dots {
        flex: none;
        display: inline-grid;
        grid-template-columns: var(--cell) var(--cell);
        grid-template-areas: "a b" "d c";
        gap: var(--gap);
        vertical-align: middle;
    }
    i {
        width: var(--cell);
        height: var(--cell);
        border-radius: calc(var(--cell) * 0.32);
        background: currentColor;
        opacity: 0.2;
        animation: working 1.2s ease-in-out infinite;
    }
    i:nth-child(1) { grid-area: a; }
    i:nth-child(2) { grid-area: b; animation-delay: 0.3s; }
    i:nth-child(3) { grid-area: c; animation-delay: 0.6s; }
    i:nth-child(4) { grid-area: d; animation-delay: 0.9s; }
    @keyframes working {
        0%, 100% { opacity: 0.2; transform: scale(0.8); }
        25% { opacity: 1; transform: scale(1.1); }
        50% { opacity: 0.2; transform: scale(0.8); }
    }
    @media (prefers-reduced-motion: reduce) {
        i { animation: none; opacity: 0.6; }
    }
</style>
