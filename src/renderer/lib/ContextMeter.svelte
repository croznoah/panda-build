<script>
    // How full this chat's context window is, as a ring that fills from
    // blue through amber to red. Clicking it opens a breakdown of where the
    // tokens went, colour coded by part, kept inside the chat panel.
    import { Info } from "@lucide/svelte";
    import { ui } from "./ui.svelte.js";

    // context: { parts: { system, tools, user, images, assistant, results }, exact }
    let { context = null } = $props();
    let open = $state(false);
    let trigger, pop = $state();

    const PARTS = [
        { key: "system", label: "System prompt", color: "#8e8f99" },
        { key: "tools", label: "Tool definitions", color: "#8b5cf6" },
        { key: "user", label: "Your messages", color: "#3b82f6" },
        { key: "images", label: "Images", color: "#f59e0b" },
        { key: "assistant", label: "Replies & tool calls", color: "#10b981" },
        { key: "results", label: "Tool results", color: "#06b6d4" },
    ];

    const model = $derived(ui.models.find((m) => m.id === ui.model) || ui.models[0]);
    const windowSize = $derived(model?.context || 200000);
    const rows = $derived(PARTS.map((p) => ({ ...p, tokens: context?.parts?.[p.key] || 0 })));
    const used = $derived(rows.reduce((s, r) => s + r.tokens, 0));
    const share = $derived(Math.min(1, used / windowSize));
    const level = $derived(share >= 0.9 ? "bad" : share >= 0.7 ? "warn" : "ok");

    const available = $derived(Math.max(0, windowSize - used));
    const breakdown = $derived.by(() => {
        if (!used) return "var(--track)";
        let total = 0;
        const stops = [];
        for (const { tokens, color } of rows) {
            if (!tokens) continue;
            total += tokens;
            stops.push(`${color} 0 ${100 * total / Math.max(windowSize, used)}%`);
        }
        stops.push("var(--track) 0 100%");
        return `conic-gradient(${stops.join(", ")})`;
    });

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

    const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
    const fmt = n => compact.format(n).replace("K", "k");
    const pct = (n) => {
        const v = Math.min(1, n / windowSize) * 100;
        return v > 0 && v < 1 ? "<1%" : Math.round(v) + "%";
    };

    function toggle() {
        if (open) return close();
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
    aria-label="Context used: {pct(used)}"
    title="Context: {pct(used)} used ({fmt(used)} of {fmt(windowSize)} tokens)"
>
    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke-width="3" aria-hidden="true">
        <circle cx="12" cy="12" r="9" class="track" />
        <circle cx="12" cy="12" r="9" class="fill" stroke={fillColor} transform="rotate(-90 12 12)"
            pathLength="100" stroke-dasharray="100" stroke-dashoffset={100 * (1 - share)}
            stroke-linecap={used ? "round" : "butt"} />
    </svg>
</button>

{#if open}
    <div class="pop" bind:this={pop} role="dialog" aria-label="Context window">
        <div class="top">
            <div class="chart {level}" style:background={breakdown}>
                <strong>{pct(used)}</strong>
            </div>
            <div>
                <h2>Context window</h2>
                <div class="usage">{fmt(used)} of {fmt(windowSize)} tokens used</div>
                <div class="source">
                    {#if model}{model.label}<span aria-hidden="true"> · </span>{/if}
                    {context?.exact ? "Last request" : "Estimated"}
                </div>
            </div>
        </div>
        <ul>
            {#each rows as r (r.key)}
                <li class:zero={!r.tokens}>
                    <span class="sw" style:background={r.color}></span>
                    <span>{r.label}</span>
                    <span class="n" title="{r.tokens.toLocaleString()} tokens">{fmt(r.tokens)}</span>
                    <span class="p">{pct(r.tokens)}</span>
                </li>
            {/each}
            <li class="free">
                <span class="sw"></span>
                <span>Available</span>
                <span class="n" title="{available.toLocaleString()} tokens">{fmt(available)}</span>
                <span class="p">{pct(available)}</span>
            </li>
        </ul>
        <p class="foot">
            <Info size={14} aria-hidden="true" />
            Panda trims older images and tool output as the chat grows.
        </p>
    </div>
{/if}

<style>
    .meter {
        anchor-name: --context-meter;
        flex: none;
        display: grid;
        place-items: center;
        height: var(--control-size);
        aspect-ratio: 1;
        border-radius: 50%;
        transition: background 0.2s var(--ease);
    }
    .meter:hover,
    .meter[aria-expanded="true"] {
        background: var(--bg-3);
    }
    .track { stroke: color-mix(in srgb, var(--text) 14%, transparent); }
    .fill { transition: stroke-dashoffset .5s var(--ease), stroke .5s var(--ease); }
    .pop {
        --track: color-mix(in srgb, var(--text) 10%, var(--surface));
        position: fixed;
        right: anchor(--chat-panel right);
        bottom: calc(anchor(--context-meter top) + 8px);
        width: min(300px, anchor-size(--chat-panel width));
        max-height: calc(100dvh - 90px);
        overflow-y: auto;
        z-index: 80;
        border-radius: 20px;
        background: var(--surface);
        border: 1px solid var(--line-2);
        box-shadow: var(--shadow-lg);
        font-size: 13px;
        font-variant-numeric: tabular-nums;
        animation: pop .22s var(--ease);
        transform-origin: bottom right;
    }
    .top {
        display: flex;
        align-items: center;
        gap: 14px;
        padding: 18px 16px 16px;
    }
    .chart, .chart strong {
        display: grid;
        place-items: center;
        border-radius: 50%;
        aspect-ratio: 1;
    }
    .chart { width: 68px; flex: none; }
    .chart strong {
        width: 54px;
        background: var(--surface);
        font-size: 17px;
        letter-spacing: -.5px;
        font-weight: 710;
    }
    .chart.warn { color: var(--warn); }
    .chart.bad { color: var(--bad); }
    h2 {
        margin: 0 0 2px;
        font-size: 16px;
        letter-spacing: -.35px;
        font-weight: 700;
    }
    .usage { font-weight: 520; }
    .source { margin-top: 2px; color: var(--text-2); font-size: 12px; }
    ul {
        margin: 0 16px;
        padding: 9px 0 0;
        border-top: 1px solid var(--line);
        list-style: none;
    }
    li {
        display: grid;
        grid-template-columns: 9px 1fr auto 38px;
        align-items: center;
        gap: 9px;
        padding: 5px 1px;
        font-weight: 510;
    }
    .sw { width: 9px; height: 9px; border-radius: 50%; }
    .free .sw { background: var(--track); }
    .free {
        border-top: 1px solid var(--line);
        margin-top: 9px;
        padding-block: 12px;
        font-weight: 650;
    }
    .n, .p { text-align: right; }
    .n { font-weight: 630; }
    .p, .zero { color: var(--text-2); }
    .zero .sw { opacity: .45; }
    .foot {
        display: flex;
        align-items: flex-start;
        gap: 8px;
        padding: 12px 16px;
        margin: 0;
        font-size: 12px;
        line-height: 1.45;
        color: var(--text-2);
        background: var(--bg-1);
        border-top: 1px solid var(--line);
    }
    .foot :global(svg) { flex: none; margin-top: 2px; }
</style>
