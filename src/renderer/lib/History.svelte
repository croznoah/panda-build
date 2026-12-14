<script>
    import { History as HistoryIcon, Layers, Copy } from "@lucide/svelte";
    import Menu from "./Menu.svelte";

    let { projectId, tick, selected, onpreview } = $props();
    let versions = $state([]);
    let menu = $state(null);

    function openMenu(e, v) {
        e.preventDefault();
        menu = {
            x: e.clientX,
            y: e.clientY,
            items: [{ label: "Copy prompt", icon: Copy, onclick: () => navigator.clipboard.writeText(v.prompt || v.label) }],
        };
    }

    $effect(() => {
        tick;
        projectId;
        window.panda.versions.list(projectId).then((v) => (versions = v));
    });

    const clock = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
    const dates = new Intl.DateTimeFormat(undefined, { weekday: "long", month: "long", day: "numeric" });
    function dayLabel(date) {
        const today = new Date();
        if (date.toDateString() === today.toDateString()) return "Today";
        const y = new Date(today);
        y.setDate(today.getDate() - 1);
        return date.toDateString() === y.toDateString() ? "Yesterday" : dates.format(date);
    }
    const groups = $derived.by(() => {
        const days = new Map();
        for (const v of [...versions].reverse()) {
            const label = dayLabel(new Date(v.createdAt));
            if (!days.has(label)) days.set(label, []);
            days.get(label).push(v);
        }
        return [...days];
    });
    const latest = $derived(versions.at(-1)?.id);
</script>

<div class="history">
    <div class="scroll">
        {#each groups as [day, list] (day)}
            <h4>{day}</h4>
            {#each list as v, i (v.id)}
                {@const current = v.id === latest}
                {@const chosen = selected ? selected.id === v.id : current}
                <div class="version" class:chosen class:linked={i < list.length - 1}>
                    <button class="entry" onclick={() => onpreview(current ? null : v)} oncontextmenu={(e) => openMenu(e, v)}>
                        <span class="rail"><i class:current></i></span>
                        <span class="body">
                            <span class="top">
                                <time datetime={new Date(v.createdAt).toISOString()} title={new Date(v.createdAt).toLocaleString()}>{clock.format(v.createdAt)}</time>
                                {#if current}<span class="tag">Current</span>{/if}
                            </span>
                            <small>{v.label}</small>
                            {#if v.parts}<small class="parts"><Layers size={11} /> {v.parts} part{v.parts > 1 ? "s" : ""}</small>{/if}
                        </span>
                    </button>
                </div>
            {/each}
        {:else}
            <div class="empty">
                <HistoryIcon size={26} strokeWidth={1.5} />
                <p>Each time Panda finishes working, the design is saved here. Pick a version to preview it, then restore it or save it as a copy.</p>
            </div>
        {/each}
    </div>
</div>

{#if menu}<Menu {...menu} onclose={() => (menu = null)} />{/if}

<style>
    .history {
        height: 100%;
        display: flex;
        flex-direction: column;
    }
    .scroll {
        flex: 1;
        overflow-y: auto;
        padding: 6px 10px 16px;
    }
    h4 {
        margin: 16px 8px 6px;
        font-size: 12px;
        font-weight: 650;
        color: var(--muted);
    }
    .version {
        position: relative;
        border-radius: 16px;
        transition: background 0.2s var(--ease);
        animation: rise 0.35s var(--ease) both;
    }
    .version:hover {
        background: var(--bg-1);
    }
    .version.chosen {
        background: var(--bg-2);
    }
    /* Rounded connector between this version's dot and the next one,
       stopping a little short of both. */
    .version.linked::after {
        content: "";
        position: absolute;
        z-index: 1;
        left: 14px;
        width: 2px;
        top: 30px;
        bottom: -11px;
        border-radius: 2px;
        background: var(--line-2);
        pointer-events: none;
    }
    .entry {
        display: flex;
        gap: 10px;
        width: 100%;
        padding: 10px 12px 10px 8px;
        text-align: left;
    }
    .rail {
        width: 14px;
        display: flex;
        justify-content: center;
        padding-top: 6px;
    }
    .rail i {
        width: 9px;
        height: 9px;
        border-radius: 50%;
        border: 2px solid var(--muted);
        background: var(--bg);
    }
    .rail i.current {
        border-color: var(--text);
        background: var(--text);
    }
    .body {
        display: flex;
        flex-direction: column;
        gap: 2px;
        min-width: 0;
    }
    .top {
        display: flex;
        align-items: center;
        gap: 8px;
    }
    time {
        font-weight: 680;
        font-size: 14px;
    }
    .tag {
        height: 20px;
        padding: 0 8px;
        border-radius: 999px;
        background: var(--accent);
        color: var(--on-accent);
        font-size: 11px;
        font-weight: 620;
        display: inline-flex;
        align-items: center;
    }
    small {
        color: var(--text-2);
        font-size: 12.5px;
        overflow-wrap: anywhere;
        display: -webkit-box;
        -webkit-line-clamp: 2;
        line-clamp: 2;
        -webkit-box-orient: vertical;
        overflow: hidden;
    }
    .parts {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        color: var(--muted);
        font-size: 11.5px;
    }
    .empty {
        display: flex;
        flex-direction: column;
        align-items: center;
        gap: 10px;
        padding: 50px 18px;
        text-align: center;
        color: var(--muted);
        font-size: 13px;
        line-height: 1.55;
    }
</style>
