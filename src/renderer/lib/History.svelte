<script>
    import { History as HistoryIcon, Copy, MessageSquare, Eye, GitCompareArrows, RotateCcw, Archive, Flag, Activity, SlidersHorizontal } from "@lucide/svelte";
    import Menu from "./Menu.svelte";
    import { makeVersionThumb } from "./render-service.js";
    import { SvelteSet } from "svelte/reactivity";

    let { projectId, tick, selected, theme, chats = [], onpreview, onopenchat } = $props();
    let versions = $state([]);
    let menu = $state(null);
    // Thumbnails drawn in this session, and versions with nothing to draw.
    let drawn = $state({});
    const failed = new SvelteSet();

    $effect(() => {
        tick;
        theme;
        const id = projectId;
        window.panda.versions.list(id).then((v) => {
            if (id !== projectId) return;
            versions = v;
            drawn = {};
        });
    });

    // Draw a version's thumbnail when its entry first scrolls into view.
    function lazyThumb(node, v) {
        if (v.thumb) return;
        const io = new IntersectionObserver(async ([e]) => {
            if (!e.isIntersecting) return;
            io.disconnect();
            const key = projectId + v.id;
            if (failed.has(key)) return;
            try {
                const data = await makeVersionThumb(projectId, v.id, theme);
                if (data) drawn[v.id] = data;
                else failed.add(key);
            } catch {
                failed.add(key);
            }
        });
        io.observe(node);
        return { destroy: () => io.disconnect() };
    }

    const hasChat = (v) => v.threadId && chats.some((t) => t.id === v.threadId);

    function openMenu(e, v, current) {
        e.preventDefault();
        const items = [];
        if (!current) items.push({ label: "Preview", icon: Eye, onclick: () => onpreview(v) });
        if (!current) items.push({ label: "Compare with current", icon: GitCompareArrows, onclick: () => onpreview(v, "overlay") });
        if (hasChat(v)) items.push({ label: "Open in chat", icon: MessageSquare, onclick: () => onopenchat(v.threadId, v.turnId) });
        if (v.prompt || v.kind === "turn") items.push({ label: "Copy prompt", icon: Copy, onclick: () => navigator.clipboard.writeText(v.prompt || v.label) });
        if (v.summary) items.push({ label: "Copy summary", icon: Copy, onclick: () => navigator.clipboard.writeText(v.summary) });
        if (items.length) menu = { x: e.clientX, y: e.clientY, items };
    }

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
    const byId = $derived(new Map(versions.map((v) => [v.id, v])));

    // Entries the app made rather than a chat turn.
    const SYSTEM = {
        "before-restore": { icon: Archive, text: () => "Saved before restoring an earlier version" },
        restore: { icon: RotateCcw, text: (v) => (byId.get(v.from) ? `Restored the version from ${clock.format(byId.get(v.from).createdAt)}` : v.label) },
        copy: { icon: Copy, text: (v) => v.label },
        initial: { icon: Flag, text: () => "Starting point" },
        params: { icon: SlidersHorizontal, text: (v) => v.label },
    };

    // "9:47 PM · 12 minutes ago" for the last day; the day heading covers older ones.
    const relative = new Intl.RelativeTimeFormat(undefined, { numeric: "auto" });
    let now = $state(Date.now());
    $effect(() => {
        const timer = setInterval(() => (now = Date.now()), 30_000);
        return () => clearInterval(timer);
    });
    function when(t) {
        const s = (now - t) / 1000;
        if (s < 45) return `${clock.format(t)} · just now`;
        if (s < 3600) return `${clock.format(t)} · ${relative.format(-Math.round(s / 60), "minute")}`;
        if (s < 86400) return `${clock.format(t)} · ${relative.format(-Math.round(s / 3600), "hour")}`;
        return clock.format(t);
    }
</script>

<div class="history">
    <div class="scroll">
        {#each groups as [day, list] (day)}
            <h4>{day}</h4>
            {#each list as v, i (v.id)}
                {@const current = v.id === latest}
                {@const chosen = selected ? selected.id === v.id : current}
                {@const system = SYSTEM[v.kind]}
                {@const thumb = v.thumb || drawn[v.id]}
                {@const headline = system ? system.text(v) : v.summary || v.label}
                <div class="version" class:chosen class:system class:linked={i < list.length - 1}>
                    <button class="entry" onclick={() => onpreview(current ? null : v)} oncontextmenu={(e) => openMenu(e, v, current)}>
                        <span class="rail">
                            {#if system}<span class="sys-icon"><system.icon size={11} strokeWidth={2.4} /></span>{:else}<i class:current></i>{/if}
                        </span>
                        <span class="body">
                            <span class="headline" title={headline}>{headline}</span>
                            <span class="sub">
                                <time datetime={new Date(v.createdAt).toISOString()} title={new Date(v.createdAt).toLocaleString()}>{when(v.createdAt)}</time>
                                {#if current}<span class="tag">Current</span>{/if}
                            </span>
                            {#if v.sim}
                                <span class="sim {v.sim.level || ''}" title={v.sim.title}>
                                    <Activity size={12} />
                                    <span class="sim-type">{v.sim.type}</span>
                                    <span class="sim-text">{v.sim.text}</span>
                                </span>
                            {/if}
                        </span>
                        <span class="thumb" use:lazyThumb={v}>
                            {#if thumb}<img src={thumb} alt="" draggable="false" />{:else if !failed.has(projectId + v.id)}<span class="placeholder"></span>{/if}
                        </span>
                    </button>
                    {#if hasChat(v) || !current}
                        <span class="actions">
                            {#if !current}
                                <button class="act" title="Compare with current" aria-label="Compare with current" onclick={() => onpreview(v, "overlay")}><GitCompareArrows size={14} /></button>
                            {/if}
                            {#if hasChat(v)}
                                <button class="act" title="Open in chat" aria-label="Open in chat" onclick={() => onopenchat(v.threadId, v.turnId)}><MessageSquare size={14} /></button>
                            {/if}
                        </span>
                    {/if}
                </div>
            {/each}
        {:else}
            <div class="empty">
                <HistoryIcon size={26} strokeWidth={1.5} />
                <p>Each time Panda finishes working, the design is saved here. Pick a version to preview it, compare it with the current design, then restore it or save it as a copy.</p>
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
        padding: 10px 10px 11px 8px;
        text-align: left;
    }
    .rail {
        width: 14px;
        flex: none;
        display: flex;
        justify-content: center;
        padding-top: 5px;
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
    .sys-icon {
        width: 18px;
        height: 18px;
        margin-top: -3px;
        border-radius: 50%;
        display: grid;
        place-items: center;
        background: var(--bg-2);
        border: 1px solid var(--line-2);
        color: var(--muted);
        position: relative;
        z-index: 2;
    }
    .body {
        flex: 1;
        display: flex;
        flex-direction: column;
        gap: 3px;
        min-width: 0;
    }
    .sub {
        display: flex;
        align-items: center;
        gap: 8px;
        min-height: 20px;
    }
    time {
        color: var(--muted);
        font-size: 12px;
        font-variant-numeric: tabular-nums;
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
    .headline {
        overflow-wrap: anywhere;
        display: -webkit-box;
        -webkit-box-orient: vertical;
        overflow: hidden;
        color: var(--text);
        font-size: 13.5px;
        font-weight: 560;
        line-height: 1.4;
        -webkit-line-clamp: 2;
        line-clamp: 2;
    }
    .system .headline {
        color: var(--text-2);
        font-weight: 500;
        font-size: 13px;
    }
    .sim {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        align-self: flex-start;
        max-width: 100%;
        margin-top: 4px;
        padding: 4px 9px;
        border-radius: 10px;
        border: 1px solid var(--line-2);
        font-size: 11.5px;
        color: var(--text-2);
    }
    .sim-type {
        font-weight: 640;
    }
    .sim-text {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }
    .sim.good { border-color: color-mix(in srgb, var(--ok) 35%, transparent); background: var(--ok-bg); }
    .sim.good :global(svg) { color: var(--ok); }
    .sim.fair { border-color: color-mix(in srgb, var(--warn) 35%, transparent); background: var(--warn-bg); }
    .sim.fair :global(svg) { color: var(--warn); }
    .sim.bad { border-color: color-mix(in srgb, var(--bad) 35%, transparent); background: var(--bad-bg); }
    .sim.bad :global(svg) { color: var(--bad); }
    .thumb {
        flex: none;
        width: 64px;
        height: 64px;
        border-radius: 12px;
        background: var(--bg-1);
        border: 1px solid var(--line);
        display: grid;
        place-items: center;
        overflow: hidden;
    }
    .system .thumb {
        width: 44px;
        height: 44px;
        border-radius: 10px;
        opacity: 0.85;
    }
    .version:hover .thumb,
    .chosen .thumb {
        background: var(--bg);
    }
    .thumb img {
        width: 100%;
        height: 100%;
        object-fit: contain;
        padding: 5px;
        animation: fade 0.3s var(--ease);
    }
    .placeholder {
        width: 100%;
        height: 100%;
        background: linear-gradient(100deg, transparent 30%, var(--bg-2) 50%, transparent 70%) 0 0 / 300% 100%;
        animation: shimmer 1.4s linear infinite;
    }
    @keyframes shimmer {
        to { background-position: -150% 0; }
    }
    /* Shortcuts appear over the thumbnail on hover. */
    .actions {
        position: absolute;
        z-index: 3;
        top: 8px;
        right: 8px;
        display: flex;
        gap: 2px;
        padding: 2px;
        border-radius: 10px;
        background: var(--surface);
        border: 1px solid var(--line);
        box-shadow: var(--shadow-sm);
        opacity: 0;
        transform: translateY(-2px);
        transition: opacity 0.15s var(--ease), transform 0.15s var(--ease);
        pointer-events: none;
    }
    .version:hover .actions,
    .version:focus-within .actions {
        opacity: 1;
        transform: none;
        pointer-events: auto;
    }
    .act {
        width: 26px;
        height: 26px;
        border-radius: 8px;
        display: grid;
        place-items: center;
        color: var(--text-2);
    }
    .act:hover {
        background: var(--bg-2);
        color: var(--text);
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
    @media (prefers-reduced-motion: reduce) {
        .placeholder { animation: none; }
    }
</style>
