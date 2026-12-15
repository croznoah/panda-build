<script>
    import { House } from "@lucide/svelte";

    let { viewer, showHome = true } = $props();
    let cube;
    let drag;
    const faces = [
        ["Front", "rotateY(0deg)"], ["Right", "rotateY(90deg)"],
        ["Back", "rotateY(180deg)"], ["Left", "rotateY(-90deg)"],
        ["Top", "rotateX(90deg)"], ["Bottom", "rotateX(-90deg)"],
    ];

    $effect(() => {
        const { controls } = viewer;
        const sync = () => {
            // The viewer orbits Z. CSS has Y down and the front face points toward us.
            const pitch = controls.getPolarAngle() - Math.PI / 2;
            const yaw = -controls.getAzimuthalAngle();
            const transform = `rotateX(${pitch}rad) rotateY(${yaw}rad)`;
            cube.style.transform = transform;
        };
        sync();
        controls.addEventListener("change", sync);
        return () => controls.removeEventListener("change", sync);
    });

    function start(e) {
        if (!e.isPrimary || e.button !== 0) return;
        e.currentTarget.setPointerCapture(e.pointerId);
        drag = { id: e.pointerId, x: e.clientX, y: e.clientY, moved: false };
    }
    function move(e) {
        if (drag?.id !== e.pointerId) return;
        const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
        if (!drag.moved && Math.hypot(dx, dy) < 4) return;
        drag.moved = true;
        drag.x = e.clientX;
        drag.y = e.clientY;
        viewer.tween = null;
        viewer.controls.rotateLeft(dx * 0.018);
        viewer.controls.rotateUp(dy * 0.018);
    }
</script>

<div class="widget" role="group" aria-label="View cube">
    {#if showHome}
        <button class="home" title="Isometric view" aria-label="Isometric view" onclick={() => viewer.view("iso")}><House size={15} /></button>
    {/if}
    <div class="cube" bind:this={cube}>
        {#each faces as [label, rotation]}
            <button class="face" style:transform="{rotation} translateZ(30px)"
                title="{label} view · Drag to orbit" aria-label="{label} view"
                onpointerdown={start} onpointermove={move}
                onpointerup={() => { if (drag) drag.id = null; }}
                onpointercancel={() => drag = null}
                onclick={(e) => { if (!e.detail || !drag?.moved) viewer.view(label.toLowerCase()); }}>
                {label}
            </button>
        {/each}
    </div>
</div>

<style>
    .widget {
        width: 118px;
        height: 108px;
        position: relative;
        display: grid;
        place-items: center;
        filter: drop-shadow(0 4px 5px rgb(0 0 0 / 0.10));
    }
    .home {
        position: absolute;
        left: -6px;
        top: -2px;
        width: 26px;
        height: 26px;
        display: grid;
        place-items: center;
        color: var(--muted);
        border-radius: 8px;
    }
    .home:hover {
        color: var(--text);
        background: var(--raised);
    }
    .cube {
        width: 60px;
        height: 60px;
        transform-style: preserve-3d;
        pointer-events: none;
    }
    .face {
        position: absolute;
        inset: 0;
        pointer-events: auto;
        border: 1px solid color-mix(in srgb, var(--surface) 79%, var(--text));
        border-radius: 0;
        padding: 0;
        backface-visibility: hidden;
        color: var(--text-2);
        font-size: 12px;
        font-weight: 650;
        letter-spacing: -0.01em;
        touch-action: none;
        cursor: grab;
        background: linear-gradient(145deg, var(--surface), var(--bg-2));
        box-shadow: inset 0 1px 1px rgb(255 255 255 / 0.24), inset 0 -1px 2px rgb(0 0 0 / 0.06);
        transition: background 120ms;
    }
    .face:nth-child(even) { background: linear-gradient(145deg, var(--bg-2), var(--bg-3)); }
    .face:nth-child(5) { background: var(--surface); }
    .face:hover, .face:focus-visible {
        background: color-mix(in srgb, var(--surface) 80%, #609aff);
        color: var(--text);
    }
    .face:active { cursor: grabbing; }
</style>
