<script>
    import { formatDuration } from "./duration.js";
    import WorkingDots from "./WorkingDots.svelte";
    import { ArrowLeft, SquarePen, Trash2, MessageSquareText, ChevronRight } from "@lucide/svelte";

    let { action, runStarted, usage, chatList = $bindable(false), threads = [], threadId, runningThread = null, unread = {}, onselect, onnew, ondelete } = $props();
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

    const metrics = $derived(elapsed == null ? "" : formatDuration(elapsed) + (usage ? ` · $${usage.cost.toFixed(2)}` : ""));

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

<div class="bar" class:overview={chatList}>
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
            <span class="live" title={[action, metrics].filter(Boolean).join(" · ")}>
                <WorkingDots size={10} label="Working" />
                {#if action !== "Working"}<span class="step">Working</span>{/if}
                <span class="action">{action}</span>
                {#if metrics}<span class="metrics">{metrics}</span>{/if}
            </span>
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
                        <ChevronRight class="arrow" size={16}/>
                    </button>
                    <button class="delete" title={runningThread === t.id ? "Stop Panda before deleting this chat" : "Delete"}
                        aria-label="Delete {t.title}" disabled={runningThread === t.id} onclick={() => ondelete(t.id)}>
                        <Trash2 size={15} />
                    </button>
                </div>
            {/each}
        {:else}
            <p>Send a message to start your first chat.</p>
        {/each}
    </nav>
{/if}

<style>
    .bar {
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
    .live {
        display: inline-flex;
        align-items: center;
        gap: 7px;
        max-width: 55%;
        min-width: 0;
        height: 28px;
        padding: 0 10px;
        border-radius: 999px;
        background: var(--surface);
        border: 1px solid var(--line-2);
        font-size: 12px;
        font-weight: 540;
        white-space: nowrap;
        animation: pop .3s var(--spring);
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
        font-size: 12.5px;
        font-weight: 640;
        margin: 7px 10px 6px;
    }
    h3::after {
        content: "";
        flex: 1;
        height: 1px;
        background: var(--line);
    }
    .row + h3 { margin-top: 14px; }
    h3:first-child { margin-top: 2px; }
    .row {
        position: relative;
        display: flex;
        align-items: center;
        border-radius: 14px;
        transition: background .16s;
    }
    .row:hover, .row:focus-within { background: var(--bg-1); }
    .pick {
        width: 100%;
        min-width: 0;
        display: flex;
        align-items: center;
        gap: 9px;
        padding: 8px 10px;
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
        box-shadow: 0 0 0 2px var(--bg);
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
    .pick :global(.arrow) { color: var(--muted); }
    .delete {
        position: absolute;
        right: 4px;
        display: grid;
        place-items: center;
        width: 30px;
        height: 30px;
        border-radius: 50%;
        color: var(--text-2);
        background: var(--bg-1);
        pointer-events: none;
        opacity: 0;
        transition: opacity .15s, background .15s, color .15s;
    }
    .row:hover .delete, .row:focus-within .delete {
        opacity: 1;
        pointer-events: auto;
    }
    .row :global(.arrow) { transition: opacity 150ms; }
    .row:hover :global(.arrow), .row:focus-within :global(.arrow) { opacity: 0; }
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
