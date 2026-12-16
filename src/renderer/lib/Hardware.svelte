<script>
    import { onMount } from "svelte";
    import { LocateFixed } from "@lucide/svelte";
    import { studio } from "./hardware-preview.js";
    import HardwarePreview from "./HardwarePreview.svelte";

    let { rows, locate, notify } = $props();
    let renderer = $state.raw(null);
    onMount(() => {
        let instance;
        try { instance = studio(); }
        catch {
            notify("3D previews unavailable. Hardware specifications are still available.");
            return;
        }
        renderer = instance;
        return () => instance.dispose();
    });
</script>

<div class="scroll">
    <section>
        <h2>Hardware</h2>
        <div class="grid">
            {#each rows as row (row.key)}
                <article aria-label={row.name}>
                    {#if renderer}<HardwarePreview {row} studio={renderer}/>{/if}
                    <strong>× {row.qty}</strong>
                    <div class="info">
                        <div class="text">
                            <h3>{row.name}</h3>
                            {#if row.spec}<div class="spec">{row.spec}</div>{/if}
                            {#if (!row.catalog_id || row.family === "bearing.radial" || row.family === "bearing.linear" || row.family === "washer.flat") && row.dimensions.bore && row.dimensions.diameter && row.dimensions.width}
                                <p>Ø{row.dimensions.bore} inside · Ø{row.dimensions.diameter} outside · {row.dimensions.width} mm thick</p>
                            {/if}
                            {#if row.note}<p>{row.note}</p>{/if}
                            {#if row.parts.length}<p class="used">Used in {row.parts.join(", ").replaceAll("_", " ")}</p>{/if}
                        </div>
                        {#if row.parts.length || row.points.length}
                            <button class="btn locate" onclick={() => locate(row)}><LocateFixed size={15}/> Show on model</button>
                        {/if}
                    </div>
                </article>
            {/each}
        </div>
    </section>
</div>

<style>
    .scroll { flex:1; min-width:0; overflow:auto; background:var(--bg-1); }
    section { max-width:1240px; margin:auto; padding:clamp(16px, 3vw, 36px); }
    h2,h3,p { margin:0; }
    h2 { margin-bottom:20px; font-size:25px; letter-spacing:-.7px; }
    p { font-size:13px; color:var(--text-2); line-height:1.45; }
    p { margin-top:5px; }
    .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(min(260px,100%),1fr)); gap:16px; }
    article { background:var(--surface); border:1px solid var(--line); border-radius:16px; overflow:hidden; position:relative; display:flex; flex-direction:column; box-shadow:var(--shadow-sm); }
    strong { position:absolute; top:12px; left:12px; padding:4px 9px; border-radius:20px; background:var(--raised); font-size:13px; font-weight:650; pointer-events:none; }
    .info { user-select:text; padding:16px; flex:1; overflow-wrap:anywhere; display:flex; flex-direction:column; }
    .text { margin-bottom:14px; }
    h3 { font-size:17px; font-weight:650; letter-spacing:-.3px; }
    .spec { margin-top:5px; font:12px var(--mono); color:var(--text-2); }
    .used { margin-top:8px; }
    /* Pinned to the bottom so the buttons line up across a row. */
    .locate { margin-top:auto; align-self:flex-start; height:32px; padding:0 13px; user-select:none; }
</style>
