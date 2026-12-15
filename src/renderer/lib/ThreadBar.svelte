<script>
    // The design's chats: a switcher showing the open one, a list of all of
    // them (rename, delete, which one is working), and New chat.
    import { ChevronDown, SquarePen, Pencil, Trash2, LoaderCircle, MessagesSquare, Check } from "@lucide/svelte";
    import { tick } from "svelte";
    import { ui } from "./ui.svelte.js";

    let { threads = [], threadId, runningThread = null, unread = {}, onselect, onnew, onrename, ondelete } = $props();
    let open = $state(false);
    let editing = $state(null); // thread id being renamed
    let name = $state("");
    let trigger, list = $state();
    let pos = $state({ left: 0, top: 0, width: 300 });

    const current = $derived(threads.find((t) => t.id === threadId));
    const sorted = $derived([...threads].sort((a, b) => (b.updated || 0) - (a.updated || 0)));
    const othersUnread = $derived(threads.some((t) => t.id !== threadId && unread[t.id]));
    const othersRunning = $derived(runningThread && runningThread !== threadId);

    function ago(t) {
        const s = (Date.now() - t) / 1000;
        if (s < 60) return "just now";
        if (s < 3600) return `${Math.floor(s / 60)}m ago`;
        if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
        if (s < 86400 * 7) return `${Math.floor(s / 86400)}d ago`;
        return new Date(t).toLocaleDateString(undefined, { month: "short", day: "numeric" });
    }

    function toggle() {
        if (open) return close();
        const r = trigger.getBoundingClientRect();
        pos = { left: r.left, top: r.bottom + 6, width: Math.max(280, Math.min(360, r.width + 40)) };
        open = true;
        ui.menu = true;
    }
    function close() {
        open = false;
        editing = null;
        ui.menu = false;
    }
    $effect(() => {
        if (!open) return;
        const away = (e) => !list?.contains(e.target) && !trigger?.contains(e.target) && close();
        const key = (e) => e.key === "Escape" && !editing && close();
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

    async function startRename(t) {
        if (!open) toggle();
        editing = t.id;
        name = t.title;
        await tick();
        list?.querySelector("input.rename")?.select();
    }
    function commit() {
        const t = threads.find((x) => x.id === editing);
        const value = name.trim();
        if (t && value && value !== t.title) onrename(t.id, value);
        editing = null;
    }
</script>

<div class="bar">
    <button class="current" bind:this={trigger} onclick={toggle} aria-haspopup="listbox" aria-expanded={open} title="Switch chat" ondblclick={() => current && startRename(current)}>
        <MessagesSquare size={15} />
        <span class="name">{current?.title || "Chat"}</span>
        {#if othersRunning}<LoaderCircle size={13} class="spin thread-busy" aria-label="Working in another chat" />{:else if othersUnread}<span class="dot" aria-label="New replies in another chat"></span>{/if}
        <ChevronDown size={14} class="chev" />
    </button>
    <span class="count">{threads.length > 1 ? `${threads.length} chats` : ""}</span>
    <button class="new" onclick={() => (close(), onnew())} title="New chat in this design">
        <SquarePen size={15} />
        <span>New chat</span>
    </button>
</div>

{#if open}
    <div class="list" bind:this={list} role="listbox" aria-label="Chats in this design" style="left:{pos.left}px;top:{pos.top}px;width:{pos.width}px">
        <div class="caption">Chats in this design</div>
        <div class="rows">
            {#each sorted as t (t.id)}
                <div class="row" class:on={t.id === threadId} role="option" aria-selected={t.id === threadId}>
                    {#if editing === t.id}
                        <input
                            class="rename"
                            bind:value={name}
                            spellcheck="false"
                            aria-label="Chat name"
                            onkeydown={(e) => {
                                if (e.key === "Enter") commit();
                                if (e.key === "Escape") editing = null;
                            }}
                            onblur={commit}
                        />
                    {:else}
                        <button class="pick" onclick={() => (close(), t.id !== threadId && onselect(t.id))}>
                            <span class="title">
                                <span class="tname">{t.title}</span>
                                {#if runningThread === t.id}<LoaderCircle size={12} class="spin thread-busy" />{:else if unread[t.id] && t.id !== threadId}<span class="dot"></span>{/if}
                            </span>
                            <span class="meta">
                                {runningThread === t.id ? "Working · " : ""}{t.messages ? `${t.messages} message${t.messages === 1 ? "" : "s"}` : "Empty"} · {ago(t.updated || t.created)}
                            </span>
                        </button>
                        {#if t.id === threadId}<Check size={14} class="check" />{/if}
                        <span class="tools">
                            <button title="Rename" aria-label="Rename {t.title}" onclick={() => startRename(t)}><Pencil size={13} /></button>
                            <button title={runningThread === t.id ? "Stop Panda before deleting this chat" : "Delete"} aria-label="Delete {t.title}" disabled={runningThread === t.id} onclick={() => (close(), ondelete(t.id))}><Trash2 size={13} /></button>
                        </span>
                    {/if}
                </div>
            {/each}
        </div>
        <button class="add" onclick={() => (close(), onnew())}><SquarePen size={14} /> New chat</button>
    </div>
{/if}

<style>
    .bar {
        flex: none;
        display: flex;
        align-items: center;
        gap: 6px;
        height: 46px;
        padding: 0 8px 0 8px;
        border-bottom: 1px solid var(--line);
    }
    .current {
        display: flex;
        align-items: center;
        gap: 7px;
        min-width: 0;
        max-width: 70%;
        height: 32px;
        padding: 0 9px 0 10px;
        border-radius: 10px;
        font-size: 13px;
        font-weight: 600;
        color: var(--text);
    }
    .current:hover,
    .current[aria-expanded="true"] {
        background: var(--bg-2);
    }
    .current :global(svg) {
        flex: none;
    }
    .current :global(.chev) {
        color: var(--muted);
        transition: transform 0.2s var(--ease);
    }
    .current[aria-expanded="true"] :global(.chev) {
        transform: rotate(180deg);
    }
    .name {
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
    }
    .count {
        margin-right: auto;
        font-size: 12px;
        color: var(--muted);
        white-space: nowrap;
    }
    .new {
        flex: none;
        display: flex;
        align-items: center;
        gap: 6px;
        height: 30px;
        padding: 0 11px;
        border-radius: 999px;
        border: 1px solid var(--line-2);
        font-size: 12.5px;
        font-weight: 580;
        color: var(--text);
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
    :global(.thread-busy) {
        color: var(--ok);
    }
    .list {
        position: fixed;
        z-index: 80;
        display: flex;
        flex-direction: column;
        max-height: min(440px, 70vh);
        padding: 6px;
        border-radius: 16px;
        background: var(--surface);
        border: 1px solid var(--line-2);
        box-shadow: var(--shadow-lg);
        animation: pop 0.22s var(--spring);
        transform-origin: top left;
    }
    .caption {
        padding: 6px 10px 6px;
        font-size: 11.5px;
        font-weight: 600;
        color: var(--muted);
    }
    .rows {
        overflow-y: auto;
        min-height: 0;
    }
    .row {
        position: relative;
        display: flex;
        align-items: center;
        border-radius: 10px;
    }
    .row:hover,
    .row:focus-within {
        background: var(--bg-2);
    }
    .row.on {
        background: var(--accent-bg);
    }
    .pick {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
        align-items: flex-start;
        gap: 1px;
        padding: 7px 10px;
        text-align: left;
    }
    .title {
        display: flex;
        align-items: center;
        gap: 6px;
        max-width: 100%;
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
        font-size: 13px;
        font-weight: 560;
        color: var(--text);
    }
    .tname {
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .on .title {
        font-weight: 660;
    }
    .meta {
        font-size: 11.5px;
        color: var(--muted);
    }
    .row :global(.check) {
        flex: none;
        margin-right: 10px;
        color: var(--text-2);
    }
    .tools {
        display: none;
        gap: 2px;
        margin-right: 6px;
    }
    .row:hover .tools,
    .row:focus-within .tools {
        display: flex;
    }
    .row:hover :global(.check),
    .row:focus-within :global(.check) {
        display: none;
    }
    .tools button {
        display: grid;
        place-items: center;
        width: 26px;
        height: 26px;
        border-radius: 8px;
        color: var(--text-2);
    }
    .tools button:hover:not(:disabled) {
        background: var(--bg-3);
        color: var(--text);
    }
    .tools button:disabled {
        opacity: 0.35;
        cursor: default;
    }
    .rename {
        flex: 1;
        margin: 4px;
        height: 34px;
        padding: 0 10px;
        border-radius: 8px;
        border: 1px solid var(--line-2);
        background: var(--bg);
        color: var(--text);
        font: inherit;
        font-size: 13px;
        outline: none;
        box-shadow: 0 0 0 3px var(--accent-bg);
        user-select: text;
    }
    .add {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-top: 4px;
        padding: 9px 10px;
        border-top: 1px solid var(--line);
        border-radius: 0 0 10px 10px;
        font-size: 13px;
        font-weight: 560;
        color: var(--text);
    }
    .add:hover {
        background: var(--bg-2);
    }
</style>
