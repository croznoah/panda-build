<script>
    import { onMount } from "svelte";
    import { ArrowLeft, ArrowRight, RotateCw, X, ExternalLink, Globe, ShieldCheck, ShieldOff } from "@lucide/svelte";
    import { overlayOpen, ui } from "./ui.svelte.js";

    let { active } = $props();
    let host;
    let state = $state({ url: "", title: "", loading: false, canBack: false, canForward: false, adblock: true, adsBlocked: 0 });
    let address = $state("");
    let focused = $state(false);

    const report = () => {
        if (!host) return;
        const r = host.getBoundingClientRect();
        window.panda.browser.setBounds({ x: r.left, y: r.top, width: r.width, height: r.height }, active && !overlayOpen());
    };

    onMount(() => {
        const ro = new ResizeObserver(report);
        ro.observe(host);
        addEventListener("resize", report);
        window.panda.browser.state().then((s) => (state = s));
        const off = window.panda.on.browser((s) => {
            state = s;
            if (!focused) address = s.url === "about:blank" ? "" : s.url;
        });
        return () => {
            ro.disconnect();
            removeEventListener("resize", report);
            off();
            window.panda.browser.setBounds({ x: 0, y: 0, width: 0, height: 0 }, false);
        };
    });

    $effect(() => {
        active;
        overlayOpen();
        requestAnimationFrame(report);
    });

    const blank = $derived(!state.url || state.url === "about:blank");
    // Menus and dialogs hide the live page (a native view drawn over the app). Hold its place meanwhile.
    const held = $derived(active && overlayOpen() && !blank);
    const site = $derived.by(() => {
        try {
            return new URL(state.url).hostname.replace(/^www\./, "");
        } catch {
            return state.url;
        }
    });
</script>

<div class="browser">
    <div class="bar">
        <button class="icon-btn" title="Back" disabled={!state.canBack} onclick={() => window.panda.browser.control("back")}><ArrowLeft size={16} /></button>
        <button class="icon-btn" title="Forward" disabled={!state.canForward} onclick={() => window.panda.browser.control("forward")}><ArrowRight size={16} /></button>
        {#if state.loading}
            <button class="icon-btn" title="Stop" onclick={() => window.panda.browser.control("stop")}><X size={16} /></button>
        {:else}
            <button class="icon-btn" title="Reload" onclick={() => window.panda.browser.control("reload")}><RotateCw size={15} /></button>
        {/if}
        <form
            class="addr"
            class:loading={state.loading}
            onsubmit={(e) => {
                e.preventDefault();
                if (address.trim()) window.panda.browser.navigate(address.trim());
                e.currentTarget.querySelector("input").blur();
            }}
        >
            <Globe size={13} />
            <input
                bind:value={address}
                placeholder="Search or enter address"
                spellcheck="false"
                onfocus={(e) => ((focused = true), e.currentTarget.select())}
                onblur={() => (focused = false)}
            />
        </form>
        <button
            class="shield"
            class:off={!state.adblock}
            title={state.adblock ? `Ad blocker on${state.adsBlocked ? ` · ${state.adsBlocked} ads and trackers blocked on this page` : ""}. Click to turn off.` : "Ad blocker off. Click to turn on."}
            aria-label={state.adblock ? "Turn off ad blocker" : "Turn on ad blocker"}
            aria-pressed={state.adblock}
            onclick={async () => (state = await window.panda.browser.adblock(!state.adblock))}
        >
            {#if state.adblock}<ShieldCheck size={15} />{:else}<ShieldOff size={15} />{/if}
            {#if state.adblock && state.adsBlocked}<span>{state.adsBlocked > 999 ? "999+" : state.adsBlocked}</span>{/if}
        </button>
        <button class="icon-btn" title="Open in your browser" disabled={blank} onclick={() => window.panda.browser.control("external")}><ExternalLink size={15} /></button>
    </div>
    <div class="view" bind:this={host}>
        {#if held}
            <div class="held">
                <Globe size={30} strokeWidth={1.4} />
                <b>{site || "This page"} is hidden while {ui.settings ? "Settings is" : ui.lightbox ? "the image viewer is" : "a menu is"} open</b>
                <p>Web pages draw on top of the app, so they would cover it. The page keeps running and comes back when it closes.</p>
            </div>
        {/if}
        {#if blank}
            <div class="blank">
                <Globe size={34} strokeWidth={1.4} />
                <p>Panda's browser. Pages the agent visits show up here, and you can take over at any time, for example to sign in or pass a bot check.</p>
            </div>
        {/if}
    </div>
</div>

<style>
    .browser {
        flex: 1;
        display: flex;
        flex-direction: column;
        min-height: 0;
    }
    .bar {
        display: flex;
        align-items: center;
        gap: 2px;
        padding: 8px 10px;
        border-bottom: 1px solid var(--line);
    }
    .addr {
        flex: 1;
        display: flex;
        align-items: center;
        gap: 8px;
        height: 36px;
        margin: 0 6px;
        padding: 0 16px;
        border-radius: 999px;
        background: var(--bg-2);
        border: 1px solid transparent;
        transition: background 0.2s var(--ease), border-color 0.2s var(--ease), box-shadow 0.2s var(--ease);
        color: var(--muted);
        position: relative;
        overflow: hidden;
    }
    .addr:focus-within {
        background: var(--surface);
        border-color: var(--line-2);
        box-shadow: var(--shadow-sm);
    }
    .addr.loading::after {
        content: "";
        position: absolute;
        left: 0;
        bottom: 0;
        height: 2px;
        width: 40%;
        border-radius: 2px;
        background: var(--text);
        animation: load 1.1s ease-in-out infinite;
    }
    @keyframes load {
        from {
            left: -40%;
        }
        to {
            left: 100%;
        }
    }
    .addr input {
        flex: 1;
        border: 0;
        outline: none;
        background: transparent;
        color: var(--text);
        font-size: 13px;
        user-select: text;
    }
    .shield {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        height: 32px;
        min-width: 32px;
        padding: 0 9px;
        border-radius: 999px;
        color: var(--text-2);
        font: 600 11.5px var(--mono);
        transition: background 0.18s var(--ease), color 0.18s var(--ease);
    }
    .shield:hover {
        background: var(--bg-2);
        color: var(--text);
    }
    .shield.off {
        color: var(--muted);
    }
    /* The live page is inset in the card and rounded to match it (main.js BROWSER_RADIUS). */
    .view {
        flex: 1;
        position: relative;
        margin: 6px;
        border-radius: 13px;
        overflow: hidden;
        background: var(--bg-1);
    }
    .held {
        position: absolute;
        inset: 0;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: 6px;
        padding: 24px;
        background: var(--bg-1);
        color: var(--muted);
        text-align: center;
        animation: fade 0.15s var(--ease);
    }
    .held b {
        max-width: 420px;
        margin-top: 4px;
        overflow: hidden;
        font-size: 14px;
        font-weight: 600;
        color: var(--text-2);
        white-space: nowrap;
        text-overflow: ellipsis;
    }
    .held p {
        max-width: 340px;
        margin: 0;
        font-size: 12px;
        line-height: 1.45;
    }
    .blank {
        position: absolute;
        inset: 0;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: 12px;
        color: var(--muted);
        text-align: center;
        padding: 40px;
        line-height: 1.6;
    }
    .blank p {
        max-width: 360px;
    }
</style>
