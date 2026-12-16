<script>
    // First launch of an installed build: download Python and the CAD packages
    // into the user's app data (src/main/runtime-setup.js).
    import { onMount, untrack } from "svelte";
    import { Download, RotateCw } from "@lucide/svelte";

    let { runtime } = $props();
    // Seeded from the snapshot (an install may already be running), then kept live by events.
    const start = untrack(() => runtime);
    let installing = $state(start.installing);
    let step = $state(start.step || 1);
    let line = $state(start.lines?.at(-1) || "");
    let error = $state("");
    const update = $derived(runtime.installed && !runtime.current);

    onMount(() =>
        window.panda.on.runtime((e) => {
            if (e.done) {
                installing = false;
                error = e.error || "";
            } else {
                installing = true;
                step = e.step;
                line = e.line;
            }
        }),
    );

    function install() {
        installing = true;
        error = "";
        step = 1;
        line = "";
        window.panda.runtime.install();
    }
</script>

<div class="setup" class:failed={!!error}>
    <div class="words">
        {#if installing}
            <b>{step === 1 ? "Step 1 of 2: getting Python…" : "Step 2 of 2: installing CAD libraries…"}</b>
            <small>This can take several minutes. You can keep using the app.</small>
        {:else if error}
            <b>The CAD engine didn’t finish installing</b>
            <small>Check your internet connection and try again.</small>
        {:else if update}
            <b>Update the CAD engine</b>
            <small>This version of Panda Build needs some new CAD packages.</small>
        {:else}
            <b>Set up the CAD engine</b>
            <small>Panda needs a one-time download of Python and its CAD libraries (about 1 GB) before it can build designs.</small>
        {/if}
    </div>
    {#if !installing}
        <button class="btn primary" onclick={install}>
            {#if error}<RotateCw size={15} /> Try again{:else}<Download size={15} /> {update ? "Update" : "Install"}{/if}
        </button>
    {/if}
    {#if installing}
        <div class="bar" aria-hidden="true"><span></span></div>
    {/if}
    {#if (installing && line) || error}
        <code class="selectable">{error || line}</code>
    {/if}
</div>

<style>
    .setup {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 10px 16px;
        margin: 0 0 28px;
        padding: 14px 18px;
        border-radius: 16px;
        background: var(--warn-bg);
        color: var(--warn);
        font-size: 13px;
    }
    .failed {
        background: var(--bad-bg);
        color: var(--bad);
    }
    .words {
        flex: 1;
        min-width: 240px;
    }
    small {
        display: block;
        margin-top: 2px;
        opacity: 0.85;
    }
    .btn {
        gap: 6px;
        flex: none;
    }
    .bar {
        flex-basis: 100%;
        height: 4px;
        border-radius: 4px;
        background: color-mix(in srgb, currentColor 18%, transparent);
        overflow: hidden;
    }
    .bar span {
        display: block;
        width: 30%;
        height: 100%;
        border-radius: inherit;
        background: currentColor;
        animation: slide 1.4s var(--ease) infinite;
    }
    @keyframes slide {
        from { transform: translateX(-100%); }
        to { transform: translateX(340%); }
    }
    code {
        flex-basis: 100%;
        font: 11px var(--mono);
        white-space: pre-wrap;
        overflow-wrap: anywhere;
        max-height: 5.5em;
        overflow: hidden;
        opacity: 0.8;
    }
</style>
