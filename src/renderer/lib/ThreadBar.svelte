<script>
    import WorkingDots from "./WorkingDots.svelte";
    import { ArrowLeft, SquarePen, Trash2, MessageSquareText, ChevronRight } from "@lucide/svelte";

    let { chatList = $bindable(false), threads = [], threadId, runningThread = null, unread = {}, onselect, onnew, ondelete } = $props();
    const stamp = t => t.updated || t.created;

    const current = $derived(threads.find((t) => t.id === threadId));
    const sorted = $derived(threads.filter(t => t.messages > 0).sort((a, b) => stamp(b) - stamp(a)));
    const othersUnread = $derived(threads.some((t) => t.id !== threadId && unread[t.id]));
    const othersRunning = $derived(runningThread && runningThread !== threadId);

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
            const date = new Date(time);
            return date.toLocaleDateString(undefined, date.getFullYear() === today.getFullYear() ? { month: "long" } : { month: "long", year: "numeric" });
        });
    });

    const clock = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
    const weekday = new Intl.DateTimeFormat(undefined, { weekday: "long" });
    const calendar = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" });

    // The group heading already names the day or month, so each row adds only what it leaves out.
    function lastUsed(time, period) {
        if (period === "Today" || period === "Yesterday") return clock.format(time);
        if (period === "Previous 7 days") return `${weekday.format(time)}, ${clock.format(time)}`;
        return calendar.format(time);
    }

    async function enter(id) {
        if (id) await onselect(id);
        else await onnew();
        chatList = false;
    }
</script>

<div class="bar" class:overview={chatList}>
    {#if chatList}
        <h2>Previous Threads</h2>
    {:else}
        <button class="icon-btn back" title="Back to threads" aria-label="Back to threads" onclick={() => chatList = true}><ArrowLeft size={17} /></button>
        <span class="name" title={current?.title}>{current?.title || "Chat"}</span>
        {#if othersRunning}<span class="thread-busy" title="Working in another chat"><WorkingDots size={11} label="Working in another chat" /></span>{:else if othersUnread}<span class="dot" aria-label="New replies in another chat"></span>{/if}
    {/if}
    <button class="new" onclick={() => enter()} title="New chat in this design">
        <SquarePen size={15} />
        <span>New chat</span>
    </button>
</div>

{#if chatList}
    <nav class="list" aria-label="Threads in this design">
        {#each groups as [period, chats] (period)}
            <h3>{period}</h3>
            {#each chats as t (t.id)}
                <div class="row">
                    <button class="pick" title={t.title} onclick={() => enter(t.id)}>
                        <span class="symbol" class:working={runningThread === t.id}>
                            {#if runningThread === t.id}<WorkingDots size={14} />
                            {:else}<MessageSquareText size={17} />{/if}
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
            <p>Send a message to start your first thread.</p>
        {/each}
    </nav>
{/if}

<style>
    .bar {
        flex: none;
        display: flex;
        align-items: center;
        gap: 6px;
        height: 46px;
        padding: 0 12px;
        border-bottom: 1px solid var(--line);
    }
    .name {
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
        font-size: 13px;
        font-weight: 600;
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
        margin-left: auto;
        display: flex;
        align-items: center;
        gap: 6px;
        padding: 0 11px;
        font-size: 12.5px;
        font-weight: 580;
    }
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
    .thread-busy {
        display: inline-flex;
        color: var(--text);
    }
    .overview {
        height: 54px;
        padding: 0 18px;
        border: none;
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
        color: var(--muted);
        font-size: 12px;
        font-weight: 600;
        letter-spacing: .1px;
        margin: 18px 10px 4px;
    }
    h3:first-child { margin-top: 4px; }
    .row {
        position: relative;
        display: flex;
        align-items: center;
        border-radius: 12px;
        transition: background .16s;
    }
    .row:hover, .row:focus-within { background: var(--bg-1); }
    .pick {
        width: 100%;
        min-width: 0;
        display: flex;
        align-items: flex-start;
        gap: 10px;
        padding: 9px 10px;
        text-align: left;
        border-radius: inherit;
    }
    .symbol {
        position: relative;
        display: grid;
        place-items: center;
        width: 20px;
        height: 20px;
        flex: none;
        color: var(--muted);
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
        font-size: 14px;
        font-weight: 600;
        letter-spacing: -.15px;
        line-height: 20px;
    }
    .meta {
        display: flex;
        align-items: center;
        gap: 5px;
        margin-top: 2px;
        font-size: 12px;
        font-weight: 450;
        font-variant-numeric: tabular-nums;
        color: var(--muted);
    }
    .pick :global(.arrow) { flex: none; align-self: center; color: var(--muted); }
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
