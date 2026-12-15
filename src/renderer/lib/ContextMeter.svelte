<script>
    // How full this chat's context window is, as a small pill that fills from
    // blue through amber to red. Clicking it opens a breakdown of where the
    // tokens went, colour coded by part, kept inside the chat panel.
    import { ui } from "./ui.svelte.js";

    // context: { parts: { system, tools, user, images, assistant, results }, exact }
    let { context = null } = $props();
    let open = $state(false);
    let trigger, pop = $state();
    let pos = $state({ left: 0, bottom: 0, width: 300 });

    const PARTS = [
        { key: "system", label: "System prompt", color: "#8e8f99" },
        { key: "tools", label: "Tool definitions", color: "#8b5cf6" },
        { key: "user", label: "Your messages", color: "#3b82f6" },
        { key: "images", label: "Images", color: "#f59e0b" },
        { key: "assistant", label: "Panda’s replies and tool calls", color: "#10b981" },
        { key: "results", label: "Tool results", color: "#06b6d4" },
    ];

    const model = $derived(ui.models.find((m) => m.id === ui.model) || ui.models[0]);
    const windowSize = $derived(model?.context || 200000);
    const rows = $derived(PARTS.map((p) => ({ ...p, tokens: context?.parts?.[p.key] || 0 })));
    const used = $derived(rows.reduce((s, r) => s + r.tokens, 0));
    const share = $derived(Math.min(1, used / windowSize));
    const level = $derived(share >= 0.9 ? "bad" : share >= 0.7 ? "warn" : "ok");

    // The fill's hue slides from blue (empty) through green and amber to red (full).
    const STOPS = [
        [0, 217],
        [0.45, 160],
        [0.7, 40],
        [0.85, 18],
        [1, 0],
    ];
    const fillColor = $derived.by(() => {
        const i = Math.max(1, STOPS.findIndex(([at]) => at >= share));
        const [a, ha] = STOPS[i - 1],
            [b, hb] = STOPS[i];
        const hue = ha + ((hb - ha) * (share - a)) / (b - a || 1);
        return `hsl(${hue.toFixed(0)} 88% 56%)`;
    });

    const fmt = (n) => (n >= 1e6 ? (n / 1e6).toFixed(n >= 1e7 ? 0 : 1) + "M" : n >= 1000 ? (n / 1000).toFixed(n >= 1e5 ? 0 : 1) + "k" : String(n));
    const pct = (n) => {
        const v = (n / windowSize) * 100;
        return v > 0 && v < 1 ? "<1%" : Math.round(v) + "%";
    };

    function toggle() {
        if (open) return close();
        const r = trigger.getBoundingClientRect();
        // Stay inside the panel the composer sits in (the chat sidebar), right-aligned to the pill.
        const panel = (trigger.closest(".side-inner") || trigger.closest(".composer") || document.body).getBoundingClientRect();
        const width = Math.min(300, panel.width - 16);
        const left = Math.min(Math.max(panel.left + 8, r.right + 6 - width), panel.right - 8 - width);
        pos = { left, bottom: innerHeight - r.top + 8, width };
        open = true;
        ui.menu = true;
    }
    function close() {
        open = false;
        ui.menu = false;
    }
    $effect(() => {
        if (!open) return;
        const away = (e) => !pop?.contains(e.target) && !trigger?.contains(e.target) && close();
        const key = (e) => e.key === "Escape" && close();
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
    $effect(() => () => open && (ui.menu = false));
</script>

<button
    class="meter"
    bind:this={trigger}
    onclick={toggle}
    aria-haspopup="dialog"
    aria-expanded={open}
    aria-label="Context used: {Math.round(share * 100)}%"
    title="Context: {Math.round(share * 100)}% used ({fmt(used)} of {fmt(windowSize)} tokens)"
>
    <span class="pill" aria-hidden="true">
        <span class="fill" style:width="max(var(--knob), {share * 100}%)" style:background={fillColor}></span>
    </span>
</button>

{#if open}
    <div class="pop" bind:this={pop} role="dialog" aria-label="Context window" style="left:{pos.left}px;bottom:{pos.bottom}px;width:{pos.width}px">
        <div class="top">
            <strong>Context window</strong>
            <span class="big {level}">{Math.round(share * 100)}%</span>
        </div>
        <div class="sub">
            {fmt(used)} of {fmt(windowSize)} tokens{#if model}<span class="dotsep">·</span>{model.label}{/if}
        </div>
        <div class="bar" aria-hidden="true">
            {#each rows as r (r.key)}
                {#if r.tokens}<span style="width:{(r.tokens / windowSize) * 100}%;background:{r.color}" title="{r.label}: {fmt(r.tokens)}"></span>{/if}
            {/each}
        </div>
        <ul>
            {#each rows as r (r.key)}
                <li class:zero={!r.tokens}>
                    <span class="sw" style="background:{r.color}"></span>
                    <span class="lbl">{r.label}</span>
                    <span class="n">{fmt(r.tokens)}</span>
                    <span class="p">{pct(r.tokens)}</span>
                </li>
            {/each}
            <li class="free">
                <span class="sw"></span>
                <span class="lbl">Free</span>
                <span class="n">{fmt(Math.max(0, windowSize - used))}</span>
                <span class="p">{Math.max(0, 100 - Math.round(share * 100))}%</span>
            </li>
        </ul>
        <p class="foot">
            {context?.exact ? "Sized from the last request’s token count." : "Estimated; it is measured once Panda replies in this chat."}
            Older images and tool output are trimmed automatically as the chat grows. Start a new chat for an unrelated change.
        </p>
    </div>
{/if}

<style>
    .meter {
        flex: none;
        display: grid;
        place-items: center;
        height: 30px;
        padding: 0 6px;
        border-radius: 999px;
        transition: background 0.2s var(--ease);
    }
    .meter:hover,
    .meter[aria-expanded="true"] {
        background: var(--bg-3);
    }
    /* A pill track; the fill is itself a pill, at least as wide as it is tall. */
    .pill {
        --knob: 11px;
        display: flex;
        width: 31px;
        height: 15px;
        padding: 2px;
        border-radius: 999px;
        /* A faint tint of the text colour: light grey on light, soft grey on dark. */
        background: color-mix(in srgb, var(--text) 9%, transparent);
        box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--text) 5%, transparent);
    }
    .fill {
        height: 100%;
        border-radius: 999px;
        transition:
            width 0.5s var(--ease),
            background 0.5s var(--ease);
    }
    .dotsep {
        margin: 0 5px;
    }
    .pop {
        position: fixed;
        z-index: 80;
        padding: 14px 14px 12px;
        border-radius: 16px;
        background: var(--surface);
        border: 1px solid var(--line-2);
        box-shadow: var(--shadow-lg);
        font-size: 12.5px;
        animation: pop 0.25s var(--spring);
        transform-origin: bottom right;
    }
    .top {
        display: flex;
        align-items: baseline;
        justify-content: space-between;
    }
    .top strong {
        font-size: 13.5px;
        font-weight: 680;
        color: var(--text);
    }
    .big {
        font-size: 18px;
        font-weight: 720;
        font-variant-numeric: tabular-nums;
        color: var(--text);
    }
    .big.warn {
        color: var(--warn);
    }
    .big.bad {
        color: var(--bad);
    }
    .sub {
        margin-top: 1px;
        color: var(--muted);
        font-variant-numeric: tabular-nums;
    }
    .bar {
        display: flex;
        gap: 1.5px;
        height: 8px;
        margin: 11px 0 10px;
        border-radius: 999px;
        overflow: hidden;
        background: var(--bg-3);
    }
    .bar span {
        min-width: 2px;
        height: 100%;
    }
    ul {
        margin: 0;
        padding: 0;
        list-style: none;
        display: grid;
        gap: 3px;
    }
    li {
        display: grid;
        grid-template-columns: 10px 1fr auto 38px;
        align-items: center;
        gap: 8px;
        padding: 3px 2px;
        color: var(--text);
    }
    li.zero {
        opacity: 0.5;
    }
    .sw {
        width: 10px;
        height: 10px;
        border-radius: 3px;
    }
    .free .sw {
        background: var(--bg-3);
        box-shadow: inset 0 0 0 1px var(--line-2);
    }
    .free {
        color: var(--muted);
        border-top: 1px solid var(--line);
        margin-top: 3px;
        padding-top: 6px;
    }
    .n,
    .p {
        text-align: right;
        font-variant-numeric: tabular-nums;
    }
    .p {
        color: var(--muted);
    }
    .foot {
        margin: 10px 2px 0;
        font-size: 11.5px;
        line-height: 1.45;
        color: var(--muted);
    }
</style>
