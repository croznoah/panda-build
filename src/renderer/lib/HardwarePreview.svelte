<script>
    import { Vector3 } from "three";
    import { onMount } from "svelte";
    import { Package, Rotate3d } from "@lucide/svelte";
    import { hardwareModel } from "./hardware-preview.js";

    let { row, studio } = $props();
    let host, canvas;
    let visible = $state(false);
    onMount(() => {
        const observer = new IntersectionObserver(([entry]) => visible = entry.isIntersecting, { rootMargin: "180px" });
        observer.observe(host);
        return () => observer.disconnect();
    });
    let available = $state(true);
    $effect(() => {
        if (!visible) return;
        const model = hardwareModel(row);
        available = !!model;
        if (!model) return;
        const el = canvas;
        const fastener = /screw|bolt/i.test(row.name);
        model.rotation.set(0.67, fastener ? 0 : -0.48, fastener ? 1.04 : 0.18, "ZXY");
        const rotate = (dx, dy) => {
            model.rotateOnWorldAxis(new Vector3(0,1,0), dx);
            model.rotateOnWorldAxis(new Vector3(1,0,0), dy);
            studio.draw(el, model);
        };
        const move = e => {
            if (!el.hasPointerCapture(e.pointerId)) return;
            rotate(e.movementX * 0.016, e.movementY * 0.016);
        };
        el.onpointerdown = e => el.setPointerCapture(e.pointerId);
        el.onpointermove = move;
        el.onkeydown = e => {
            if (!["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"].includes(e.key)) return;
            e.preventDefault();
            if (e.key === "ArrowUp" || e.key === "ArrowDown") rotate(0, e.key === "ArrowUp" ? -0.2 : 0.2);
            else rotate(e.key === "ArrowLeft" ? -0.2 : 0.2, 0);
        };
        studio.draw(el, model);
        return () => {
            el.onpointerdown = el.onpointermove = el.onkeydown = null;
            for (const child of model.children) {
                child.geometry.dispose();
                child.material.dispose();
            }
        };
    });
</script>

<div class="preview" bind:this={host}>
    <canvas bind:this={canvas} hidden={!available} width="640" height="360" tabindex="0" aria-label={row.name + " preview. Drag or use arrow keys to rotate."} title="Drag to rotate"></canvas>
    {#if available}<span><Rotate3d size={16}/></span>{:else}<Package size={46} strokeWidth={1.2}/>{/if}
</div>

<style>
    .preview { height: 172px; position: relative; background: var(--viewer-bg); display: grid; place-items: center; color: var(--muted); }
    canvas { position:absolute; width:100%; height:100%; object-fit:contain; cursor:grab; touch-action:none; filter:drop-shadow(0 9px 7px #0002); }
    canvas:active { cursor:grabbing; }
    span { position:absolute; right:14px; bottom:10px; pointer-events:none; }
</style>
