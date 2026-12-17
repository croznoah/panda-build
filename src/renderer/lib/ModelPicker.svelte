<script>
    import { Check, ChevronRight, ChevronLeft } from "@lucide/svelte";
    import { ui, setEffort, setModel } from "./ui.svelte.js";

    let models = $state(), efforts = $state();
    let choosingEffort = $state(false);
    let open = $state(false);
    let trigger, el = $state();
    let pos = $state({ right: 0, bottom: 0 });

    const effort = $derived(ui.efforts.find((e) => e.id === ui.effort));
    const model = $derived(ui.models.find((m) => m.id === ui.model) || ui.models[0]);

    function toggle() {
        if (open) return close();
        const r = trigger.getBoundingClientRect();
        pos = { right: innerWidth - r.right, bottom: innerHeight - r.top + 6 };
        choosingEffort = false;
        open = true;
        ui.menu = true;
    }
    function close() {
        open = false;
        ui.menu = false;
    }
    function showEffort(show) {
        // Measure both pages at their natural height. Keep the bottom edge
        // anchored to the composer, even when reversing a running transition.
        const page = show ? efforts : models;
        el.style.height = page.offsetHeight + "px";
        choosingEffort = show;
    }

    function pickModel(id) {
        setModel(id);
        close();
    }

    function pickEffort(id) {
        setEffort(id);
        close();
    }

    $effect(() => {
        if (!open) return;
        const away = (e) => !el?.contains(e.target) && !trigger?.contains(e.target) && close();
        const key = (e) => {
            if ((e.metaKey || e.ctrlKey) && e.key === "b") return close();
            if (e.key === "Escape") {
                if (choosingEffort) showEffort(false);
                else close();
            }
        };
        const t = setTimeout(() => addEventListener("pointerdown", away), 0);
        addEventListener("keydown", key);
        addEventListener("blur", close);
        return () => {
            clearTimeout(t);
            removeEventListener("pointerdown", away);
            removeEventListener("keydown", key);
            removeEventListener("blur", close);
        };
    });
</script>

<button class="trigger" bind:this={trigger} title="Model and effort for the next message" aria-haspopup="menu" aria-expanded={open} onclick={toggle}>
    <span class="name">{model?.label || "Model"}</span>
    {#if effort}<span class="effort">{effort.label}</span>{/if}
</button>

{#if open}
    <div class="picker" role="menu" bind:this={el} style="right:{pos.right}px;bottom:{pos.bottom}px">
        <div class="page models" bind:this={models} inert={choosingEffort} aria-hidden={choosingEffort}>
            {#each ui.models as m (m.id)}
                <button role="menuitemradio" aria-checked={m.id === model?.id} onclick={() => pickModel(m.id)}>
                    <span class="text">
                        <span class="lbl">{m.label}</span>
                        {#if m.provider}<span class="sub">{m.provider}</span>{/if}
                    </span>
                    {#if m.note}<span class="pill">{m.note}</span>{/if}
                    <span class="end">{#if m.id === model?.id}<Check size={16} class="check" />{/if}</span>
                </button>
            {/each}
            <div class="sep"></div>
            <button role="menuitem" onclick={() => showEffort(true)}>
                <span class="lbl">Effort</span>
                <span class="end">{effort?.label || "Medium"} <ChevronRight size={15} /></span>
            </button>
        </div>
        <div class="page efforts" bind:this={efforts} inert={!choosingEffort} aria-hidden={!choosingEffort}>
            <button role="menuitem" onclick={() => showEffort(false)}><ChevronLeft size={15} /> Effort</button>
            <p class="desc">Higher reasoning effort can take longer and cost more.</p>
            {#each ui.efforts as e (e.id)}
                <button role="menuitemradio" aria-checked={e.id === ui.effort} onclick={() => pickEffort(e.id)}>
                    <span class="lbl">{e.label}</span>
                    {#if e.note}<span class="pill">{e.note}</span>{/if}
                    <span class="end">{#if e.id === ui.effort}<Check size={16} class="check" />{/if}</span>
                </button>
            {/each}
        </div>
    </div>
{/if}

<style>
    .trigger {
        display: inline-flex;
        align-items: center;
        min-width: 0;
        gap: 5px;
        height: var(--control-size);
        padding: 0 11px;
        border-radius: 999px;
        background: transparent;
        font-size: 13.5px;
        border: 0;
        color: var(--text-2);
        white-space: nowrap;
        transition: background 0.15s var(--ease);
        line-height: 20px;
    }
    .trigger:hover {
        background: var(--bg-2);
    }
    .name {
        overflow: hidden;
        text-overflow: ellipsis;
        color: var(--text);
        font-weight: 460;
    }
    .effort {
        color: var(--muted);
    }
    .picker {
        position: fixed;
        z-index: 80;
        box-sizing: content-box;
        width: 250px;
        padding: 6px;
        interpolate-size: allow-keywords;
        border-radius: 16px;
        background: var(--surface);
        border: 1px solid var(--line-2);
        box-shadow: var(--shadow-lg);
        animation: pop 0.18s var(--ease);
        transform-origin: bottom right;
        overflow: hidden;
        transition: height 240ms var(--ease);
    }
    .page {
        position: absolute;
        inset: auto 6px 6px;
        transition: transform 240ms var(--ease), opacity 150ms ease;
    }
    .models {
        position: relative;
        inset: auto;
    }
    .models[inert] {
        transform: translateX(-36px);
    }
    .efforts[inert] {
        transform: translateX(42px);
    }
    .page[inert] {
        opacity: 0;
        pointer-events: none;
    }
    @media (prefers-reduced-motion: reduce) {
        .picker, .page {
            animation: none;
            transition: none;
        }
    }
    .picker button {
        display: flex;
        align-items: center;
        gap: 8px;
        width: 100%;
        min-height: 38px;
        padding: 6px 12px;
        border-radius: 10px;
        font-size: 14px;
        color: var(--text);
        text-align: left;
        transition: background 0.12s;
    }
    .picker button:hover {
        background: var(--bg-2);
    }
    .lbl {
        white-space: nowrap;
    }
    .text {
        display: flex;
        flex-direction: column;
        min-width: 0;
    }
    .sub {
        color: var(--muted);
        font-size: 12px;
        line-height: 1.3;
    }
    .pill {
        padding: 1px 8px;
        border-radius: 999px;
        background: var(--bg-2);
        color: var(--muted);
        font-size: 11.5px;
        white-space: nowrap;
    }
    .end {
        margin-left: auto;
        display: inline-flex;
        align-items: center;
        gap: 4px;
        color: var(--muted);
    }
    .end :global(.check) {
        color: var(--accent);
    }
    .sep {
        margin: 5px 8px;
        height: 1px;
        background: var(--line);
    }
    .desc {
        margin: 2px 12px 6px;
        font-size: 12.5px;
        line-height: 1.45;
        color: var(--muted);
    }
</style>
