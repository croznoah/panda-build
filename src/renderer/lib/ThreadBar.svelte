<script>
    import { formatDuration } from "./duration.js";
    import WorkingDots from "./WorkingDots.svelte";
    import { loadImage } from "./ProjectImage.svelte";
    import { ui } from "./ui.svelte.js";
    import { ArrowLeft, SquarePen, Trash2, MessageSquareText, ScanEye, ChevronUp, ChevronDown } from "@lucide/svelte";
    import { fade, scale } from "svelte/transition";
    import { cubicOut } from "svelte/easing";
    import { prefersReducedMotion } from "svelte/motion";
    import { untrack } from "svelte";

    // look: the latest picture Panda checked its model with during this run ({ image, caption, at }).
    let { action, runStarted, usage, projectId = null, look = null, chatList = $bindable(false), threads = [], threadId, runningThread = null, unread = {}, onselect, onnew, ondelete } = $props();
    const stamp = t => t.updated || t.created;

    const current = $derived(threads.find((t) => t.id === threadId));
    const sorted = $derived(threads.filter(t => t.messages > 0).sort((a, b) => stamp(b) - stamp(a)));
    const othersUnread = $derived(threads.some((t) => t.id !== threadId && unread[t.id]));
    const othersRunning = $derived(runningThread && runningThread !== threadId);

    const liveHere = $derived(!!runningThread && runningThread === threadId);
    // The run's clock ticks every second, not only when Panda reports usage.
    let now = $state(Date.now());
    $effect(() => {
        if (!liveHere || chatList) return;
        now = Date.now();
        const timer = setInterval(() => (now = Date.now()), 1000);
        return () => clearInterval(timer);
    });
    const elapsed = $derived(runStarted ? (now - runStarted) / 1000 : usage?.seconds ?? null);

    const metrics = $derived(elapsed == null ? "" : formatDuration(elapsed));

    // The working pill opens into a card that shows Panda's latest check image.
    // A picture shows only once it has loaded, so the card never opens on a blank.
    const ms = (t) => (prefersReducedMotion.current ? 0 : t);
    let pic = $state(null);
    $effect(() => {
        const l = look;
        if (!l || !projectId) return void (pic = null);
        if (untrack(() => pic?.at === l.at)) return;
        let stale = false;
        loadImage(projectId, l.image).then((src) => {
            if (!stale && src) pic = { at: l.at, src, caption: l.caption || "Checked the model" };
        });
        return () => (stale = true);
    });
    // Hiding lasts until Panda looks again; clicking the pill brings it back.
    let hiddenAt = $state(null);
    const open = $derived(!!pic && pic.at !== hiddenAt);
    let barWidth = $state(0);
    let pillWidth = $state(0);
    let trayHeight = $state(0);
    const cardWidth = $derived(Math.max(pillWidth, Math.min(236, barWidth - 24)));

    // The picture comes into focus as it arrives: blurred, slightly large, then sharp.
    function develop(node, { delay = 0, duration = 460 } = {}) {
        return {
            delay: ms(delay),
            duration: ms(duration),
            easing: cubicOut,
            css: (t, u) => `opacity: ${t}; filter: blur(${u * 10}px) saturate(${0.4 + t * 0.6}); transform: translateY(${u * -10}px) scale(${1 + u * 0.06});`,
        };
    }

    const groups = $derived.by(() => {
        if (!chatList) return new Map();
        const today = new Date();
        today.setHours(0, 0, 0, 0);
        const yesterday = new Date(today);
        yesterday.setDate(today.getDate() - 1);
        const week = new Date(today);
        week.setDate(today.getDate() - 6);
        return Map.groupBy(sorted, t => {
            const time = stamp(t);
            if (time >= today) return "Today";
            if (time >= yesterday) return "Yesterday";
            if (time >= week) return "Previous 7 days";
            return new Date(time).toLocaleDateString(undefined, { month: "long", year: "numeric" });
        });
    });

    const clock = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
    const weekday = new Intl.DateTimeFormat(undefined, { weekday: "long" });
    const calendar = new Intl.DateTimeFormat(undefined, { month: "long", day: "numeric" });

    function lastUsed(time, period) {
        const day = period === "Today" || period === "Yesterday" ? period
            : period === "Previous 7 days" ? weekday.format(time) : calendar.format(time);
        return `${day} at ${clock.format(time)}`;
    }

    async function enter(id) {
        if (id) await onselect(id);
        else await onnew();
        chatList = false;
    }
</script>

<div class="bar" class:overview={chatList} bind:clientWidth={barWidth}>
    {#if chatList}
        <h2>Chats</h2>
        <button class="new" onclick={() => enter()} title="New chat in this design">
            <SquarePen size={15} />
            <span>New chat</span>
        </button>
    {:else}
        <button class="icon-btn back" title="Back to chats" aria-label="Back to chats" onclick={() => chatList = true}><ArrowLeft size={17} /></button>
        <span class="name" class:wrap={liveHere} title={current?.title}>{current?.title || "Chat"}</span>
        {#if liveHere}
            <div class="pill" class:open bind:clientWidth={pillWidth} out:scale={{ start: 0.94, duration: ms(180), easing: cubicOut }}>
                <!-- The pill's own background, which grows into the card. -->
                <div class="island" style:width={open ? `${cardWidth}px` : null} style:height={open && trayHeight ? `${28 + trayHeight}px` : null}>
                    {#if open}
                        <div class="tray" style:width="{cardWidth}px" bind:offsetHeight={trayHeight} in:develop={{ delay: 120 }} out:fade={{ duration: ms(120) }}>
                            {#key pic.at}
                                <div class="shot" in:develop={{ duration: 520 }} out:fade={{ duration: ms(260) }}>
                                    <button class="pic" onclick={() => (ui.lightbox = pic.src)} title="Open image">
                                        <img src={pic.src} alt={pic.caption} draggable="false" />
                                    </button>
                                    <span class="caption" title={pic.caption}><ScanEye size={12} />{pic.caption}</span>
                                </div>
                            {/key}
                            <button class="hide" onclick={() => (hiddenAt = pic.at)} title="Hide" aria-label="Hide Panda's check image"><ChevronUp size={14} strokeWidth={2.4} /></button>
                        </div>
                    {/if}
                </div>
                <svelte:element this={pic ? "button" : "span"} class="live" role={pic ? undefined : "status"}
                    title={pic ? (open ? "Hide Panda's check image" : "Show Panda's check image") : [action, metrics].filter(Boolean).join(" · ")}
                    aria-expanded={pic ? open : undefined}
                    onclick={pic ? () => (hiddenAt = open ? pic.at : null) : undefined}>
                    <WorkingDots size={10} label="Working" />
                    {#if action !== "Working"}<span class="step">Working</span>{/if}
                    <span class="action">{action}</span>
                    {#if metrics}<span class="metrics">{metrics}</span>{/if}
                    {#if pic && !open}<span class="peek" in:scale={{ start: 0.4, duration: ms(260), easing: cubicOut }}><ChevronDown size={13} strokeWidth={2.4} /></span>{/if}
                </svelte:element>
            </div>
        {:else if othersRunning}
            <span class="thread-busy" title="Working in another chat"><WorkingDots size={11} label="Working in another chat" /></span>
        {/if}
        {#if !othersRunning && othersUnread}<span class="dot" aria-label="New replies in another chat"></span>{/if}
    {/if}
</div>

{#if chatList}
    <nav class="list" aria-label="Chats in this design">
        {#each groups as [period, chats] (period)}
            <h3>{period}</h3>
            <div class="card">
                {#each chats as t (t.id)}
                    <div class="row">
                        <button class="pick" title={t.title} onclick={() => enter(t.id)}>
                            <span class="symbol" class:working={runningThread === t.id}>
                                {#if runningThread === t.id}<WorkingDots size={14} />
                                {:else}<MessageSquareText size={18} />{/if}
                                {#if unread[t.id]}<span class="dot" aria-label="Unread"></span>{/if}
                            </span>
                            <span class="summary">
                                <span class="tname">{t.title}</span>
                                <span class="meta">
                                    {#if runningThread === t.id}<strong>Working</strong><span aria-hidden="true">·</span>{/if}
                                    <time datetime={new Date(stamp(t)).toISOString()}>{lastUsed(stamp(t), period)}</time>
                                </span>
                            </span>
                        </button>
                        <button class="delete" title={runningThread === t.id ? "Stop Panda before deleting this chat" : "Delete"}
                            aria-label="Delete {t.title}" disabled={runningThread === t.id} onclick={() => ondelete(t.id)}>
                            <Trash2 size={15} />
                        </button>
                    </div>
                {/each}
            </div>
        {:else}
            <p>Send a message to start your first chat.</p>
        {/each}
    </nav>
{/if}

<style>
    .bar {
        position: relative;
        z-index: 3;
        container-type: inline-size;
        transition: height 220ms var(--ease), padding 220ms var(--ease), border-color 160ms;
        flex: none;
        display: flex;
        align-items: center;
        gap: 6px;
        height: 46px;
        padding: 0 12px;
        border-bottom: 1px solid var(--line);
    }
    .name {
        flex: 1;
        min-width: 0;
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
        font-size: 13px;
        font-weight: 600;
    }
    .name.wrap {
        display: -webkit-box;
        -webkit-box-orient: vertical;
        -webkit-line-clamp: 2;
        white-space: normal;
        overflow-wrap: anywhere;
        line-height: 1.25;
    }
    .back, .new {
        flex: none;
        height: 30px;
        border-radius: 999px;
        border: 1px solid var(--line-2);
        color: var(--text);
    }
    .back { width: 30px; margin-right: 3px; }
    .new {
        transition: background-color 150ms, scale 150ms var(--ease);
        margin-left: auto;
        display: flex;
        align-items: center;
        gap: 6px;
        padding: 0 11px;
        font-size: 12.5px;
        font-weight: 580;
    }
    .new:active { scale: .96; }
    .new:hover {
        background: var(--bg-2);
    }
    .dot {
        flex: none;
        width: 7px;
        height: 7px;
        border-radius: 50%;
        background: var(--ok);
    }
    .pill {
        position: relative;
        display: flex;
        max-width: 55%;
        min-width: 0;
        height: 28px;
        animation: pop .3s var(--spring);
    }
    .live {
        position: relative;
        display: inline-flex;
        align-items: center;
        gap: 7px;
        min-width: 0;
        height: 28px;
        padding: 0 10px;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 540;
        white-space: nowrap;
    }
    button.live:hover .action { text-decoration: underline; text-underline-offset: 2px; }
    /* Drawn behind the pill's text and anchored at its top right, it grows left and
       down into a card. Springy on the way out, a quick tuck on the way back. */
    .island {
        position: absolute;
        top: 0;
        right: 0;
        width: 100%;
        height: 100%;
        overflow: hidden;
        border-radius: 14px;
        background: var(--surface);
        box-shadow: inset 0 0 0 1px var(--line-2), 0 0 0 rgba(0, 0, 0, 0);
        transition:
            width .34s cubic-bezier(.32, .72, 0, 1),
            height .34s cubic-bezier(.32, .72, 0, 1),
            border-radius .34s cubic-bezier(.32, .72, 0, 1),
            box-shadow .3s var(--ease);
    }
    .open .island {
        border-radius: 18px;
        box-shadow: inset 0 0 0 1px var(--line-2), 0 18px 44px rgba(0, 0, 0, .22), 0 2px 8px rgba(0, 0, 0, .1);
        transition:
            width .56s cubic-bezier(.3, 1.28, .5, 1),
            height .62s cubic-bezier(.3, 1.22, .5, 1),
            border-radius .4s var(--ease),
            box-shadow .5s var(--ease);
    }
    .tray {
        position: absolute;
        top: 28px;
        right: 0;
        padding: 4px 8px 8px;
        display: grid;
    }
    .shot {
        grid-area: 1 / 1;
        display: flex;
        flex-direction: column;
        gap: 6px;
        min-width: 0;
    }
    /* The picture keeps its own proportions; the card's height follows it. */
    .pic {
        position: relative;
        display: block;
        border-radius: 10px;
        overflow: hidden;
        cursor: zoom-in;
    }
    .pic img {
        display: block;
        width: 100%;
        height: auto;
        transition: scale .4s var(--ease);
    }
    .pic:hover img { scale: 1.03; }
    /* A light sweep across the picture as it develops. */
    .pic::after {
        content: "";
        position: absolute;
        inset: 0;
        background: linear-gradient(105deg, transparent 35%, rgba(255, 255, 255, .7) 50%, transparent 65%);
        translate: -100% 0;
        animation: sweep .9s .28s var(--ease) both;
        pointer-events: none;
    }
    @keyframes sweep { to { translate: 100% 0; } }
    .caption {
        display: flex;
        align-items: center;
        gap: 5px;
        min-width: 0;
        padding: 0 26px 0 3px;
        font-size: 11.5px;
        font-weight: 520;
        color: var(--muted);
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .caption :global(svg) { flex: none; }
    .hide {
        position: absolute;
        right: 6px;
        bottom: 5px;
        display: grid;
        place-items: center;
        width: 22px;
        height: 22px;
        border-radius: 50%;
        color: var(--muted);
        transition: background .15s, color .15s;
    }
    .hide:hover { background: var(--bg-2); color: var(--text); }
    .peek {
        display: inline-flex;
        margin-left: -2px;
        color: var(--muted);
    }
    @media (prefers-reduced-motion: reduce) {
        .island, .open .island { transition: none; }
        .pic::after { display: none; }
    }
    .action { overflow: hidden; text-overflow: ellipsis; }
    .step, .metrics {
        flex: none;
    }
    .step { font-weight: 600; padding-right: 7px; border-right: 1px solid var(--line-2); }
    .metrics {
        padding-left: 7px;
        border-left: 1px solid var(--line-2);
        color: var(--muted);
        font-variant-numeric: tabular-nums;
    }
    @container (max-width: 580px) {
        .step { display: none; }
    }
    @container (max-width: 390px) {
        .metrics { display: none; }
    }
    .thread-busy {
        display: inline-flex;
        color: var(--text);
    }
    .overview {
        height: 54px;
        padding: 0 18px;
        border-color: transparent;
    }
    h2 { margin: 0; font-size: 19px; font-weight: 690; letter-spacing: -.65px; }
    .overview .new {
        height: 30px;
        padding: 0 12px;
        font-size: 13px;
        font-weight: 630;
        background: var(--accent);
        color: var(--on-accent);
        border: none;
    }
    .overview .new:hover { background: var(--accent-hover); }
    .list {
        flex: 1;
        overflow-y: auto;
        padding: 0 10px 14px;
    }
    h3 {
        display: flex;
        align-items: center;
        gap: 10px;
        color: var(--text-2);
        font-size: 14.5px;
        font-weight: 540;
        margin: 7px 10px 8px;
    }
    .card + h3 { margin-top: 16px; }
    h3:first-child { margin-top: 2px; }
    /* One rounded card per day, a hairline between its chats. */
    .card {
        border: 1px solid var(--line);
        border-radius: 16px;
        overflow: hidden;
        background: var(--bg-1);
    }
    .row {
        position: relative;
        display: flex;
        align-items: center;
        transition: background .16s;
    }
    .row + .row { border-top: 1px solid var(--line-2); }
    .row:hover, .row:focus-within { background: color-mix(in srgb, var(--text) 5%, var(--bg-1)); }
    .pick {
        width: 100%;
        min-width: 0;
        display: flex;
        align-items: center;
        gap: 9px;
        padding: 13px 12px;
        text-align: left;
        border-radius: inherit;
    }
    .symbol {
        position: relative;
        display: grid;
        place-items: center;
        width: 22px;
        height: 22px;
        flex: none;
        color: var(--text-2);
    }
    .symbol.working, strong { color: var(--text); }
    .symbol .dot {
        position: absolute;
        right: -2px;
        top: -2px;
        width: 8px;
        height: 8px;
        box-shadow: 0 0 0 2px var(--bg-1);
    }
    .summary { flex: 1; min-width: 0; }
    .tname {
        display: -webkit-box;
        -webkit-box-orient: vertical;
        -webkit-line-clamp: 2;
        overflow: hidden;
        overflow-wrap: anywhere;
        font-size: 15px;
        font-weight: 640;
        letter-spacing: -.2px;
        line-height: 1.35;
    }
    .meta {
        display: flex;
        align-items: center;
        gap: 6px;
        margin-top: 1px;
        font-size: 12.5px;
        font-weight: 480;
        color: var(--text-2);
    }
    .delete {
        position: absolute;
        right: 4px;
        display: grid;
        place-items: center;
        width: 30px;
        height: 30px;
        border-radius: 50%;
        color: var(--text-2);
        background: var(--bg);
        pointer-events: none;
        opacity: 0;
        transition: opacity .15s, background .15s, color .15s;
    }
    .row:hover .delete, .row:focus-within .delete {
        opacity: 1;
        pointer-events: auto;
    }
    .delete:hover:not(:disabled), .delete:focus-visible {
        background: var(--bad-bg);
        color: var(--bad);
    }
    .delete:disabled { color: var(--muted); cursor: default; }
    .list p {
        margin: 24px 10px;
        text-align: center;
        font-size: 13px;
        color: var(--text-2);
    }
</style>
