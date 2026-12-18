<script>
    import { pickInk } from "./pick-color.js";
    import { tick, untrack } from "svelte";
    import { md } from "./markdown.js";
    import { Timer, CircleAlert, MessageCircleQuestion, ArrowDown, History, MousePointer2, CornerDownRight } from "@lucide/svelte";
    import Work from "./Work.svelte";
    import { chatBlocks, groupWork } from "./chat-blocks.js";
    import { formatDuration } from "./duration.js";
    import ToolGroup from "./ToolGroup.svelte";
    import ProjectImage from "./ProjectImage.svelte";
    import Thinking from "./Thinking.svelte";
    import ChecksCard from "./ChecksCard.svelte";
    import { ui } from "./ui.svelte.js";

    // running: the agent is working in this chat (not another of the design's chats).
    // focus: the id of a message to scroll to and highlight, cleared once shown.
    // recent: how many earlier chats the design has; onrecent opens the list of them.
    let { meta, timeline, running, info, onsend, onstop, recent = 0, onrecent, draft = $bindable(null), focus = $bindable(null) } = $props();
    let scroller, column;
    // Under Auto, which model answered a message and why.
    const modelLabel = (id) => ui.models.find((m) => m.id === id)?.label || id;
    function routeText(turn) {
        const a = turn.auto;
        if (a.handedOver) return { label: `${modelLabel(a.first)} → ${modelLabel(turn.model)}`, title: `Auto picked ${modelLabel(a.first)} (${a.reason}); it ${a.handedOver}, so ${modelLabel(turn.model)} finished the reply.` };
        return { label: modelLabel(turn.model), title: `Auto picked ${modelLabel(turn.model)}: ${a.reason}.` };
    }
    let pinned = $state(true);

    let inspectingWork = false;
    const blocks = $derived(chatBlocks(timeline));
    const rows = $derived(groupWork(blocks));

    $effect(() => {
        timeline.length;
        const last = timeline.at(-1);
        last?.text?.length;
        last?.status;
        running;
        inspectingWork = false;
        if (untrack(() => pinned)) tick().then(() => scroller && (scroller.scrollTop = scroller.scrollHeight));
    });

    // Images, tool groups and formatted text keep settling after the first scroll, so the
    // chat grows a little after it opens. While pinned, follow it down to the real bottom.
    $effect(() => {
        if (!column) return;
        const follow = new ResizeObserver(() => {
            // Expanding saved work should keep the disclosure under the pointer.
            if (inspectingWork && scroller) onscroll();
            else if (pinned && scroller) scroller.scrollTop = scroller.scrollHeight;
        });
        follow.observe(column);
        follow.observe(scroller);
        return () => follow.disconnect();
    });

    $effect(() => {
        const id = focus;
        if (!id || !timeline.some((i) => i.id === id)) return;
        // After the jump to the newest message that opening a chat makes.
        const timer = setTimeout(() => {
            const el = scroller?.querySelector(`[data-item="${CSS.escape(id)}"]`);
            focus = null;
            if (!el) return;
            // Scroll only the chat itself, not the panels around it. A jump, not
            // a glide: while gliding the chat still reads as pinned to the bottom
            // and would snap back there.
            const r = el.getBoundingClientRect(), box = scroller.getBoundingClientRect();
            scroller.scrollTop += r.top - box.top - Math.max(16, (box.height - r.height) / 3);
            pinned = false;
            el.classList.remove("flash");
            void el.offsetWidth;
            el.classList.add("flash");
        }, 80);
        return () => clearTimeout(timer);
    });

    function onscroll() {
        pinned = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 80;
    }

    const clock = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" });
    // Between steps nothing streams yet: hold the place with a "Thinking" label.
    const waiting = $derived.by(() => {
        if (!running) return false;
        // A steering message just sent doesn't end what is streaming above it.
        const last = timeline.findLast((i) => !i.steer);
        if (!last) return true;
        if (last.kind === "turn") return false;
        if (last.kind === "thinking" && last.streaming) return false;
        if (last.kind === "assistant" && last.streaming && last.text) return false;
        if (last.kind === "tool" && last.status === "running") return false;
        return true;
    });
    const steerNote = { pending: "Steering · read at Panda’s next step", delivered: "Steered", held: "Not read yet · goes with your next message" };


</script>

<section class="chat">

    <div class="scroll" bind:this={scroller} {onscroll}>
        <div class="col" bind:this={column}>
            {#if !timeline.length}
                <div class="empty">
                    <h3>What are we building?</h3>
                    <p>Describe a part, share a link, or attach a photo.</p>
                    {#if recent && onrecent}
                        <button class="recent" onclick={onrecent}><History size={15} />Recent chats</button>
                    {/if}
                </div>
            {/if}
            {#each rows as block (block.id)}
                {#if block.kind === "user"}
                    <div class="user" class:steer={block.steer} data-item={block.id}>
                        {#if block.steer}
                            <span class="steer-tag" class:pending={block.steer === "pending"}><CornerDownRight size={12} strokeWidth={2.2} />{steerNote[block.steer] || "Steered"}</span>
                        {/if}
                        {#if block.images?.length}
                            <div class="uimgs">
                                {#each block.images as rel}
                                    <ProjectImage projectId={meta.id} {rel} class="uimg" />
                                {/each}
                            </div>
                        {/if}
                        {#if block.files?.length}
                            <div class="ufiles">
                                {#each block.files as rel}
                                    <button class="ufile" title="Show {rel} in Files" onclick={() => window.panda.projects.reveal(meta.id, rel)}>{rel.replace(/^refs\//, "")}</button>
                                {/each}
                            </div>
                        {/if}
                        {#if block.picks?.length}
                            <div class="upicks" aria-label="Selected on the model">
                                {#each block.picks as p}
                                    {@const label = typeof p === "string" ? p : p.label}
                                    <span class="upick" style:--pick={p.color || "#1f6bff"} style:--pick-ink={pickInk(p.color || "#1f6bff")} title={typeof p === "string" ? p : [p.part, p.label].filter(Boolean).join(": ")}>
                                        {#if p.image}<ProjectImage projectId={meta.id} rel={p.image} alt={label} class="upick-img" />{:else}<span class="noimg"><MousePointer2 size={22} /></span>{/if}
                                        <span class="badge"><MousePointer2 size={10} strokeWidth={2.4} /></span>
                                        <span class="caption">{label}</span>
                                    </span>
                                {/each}
                            </div>
                        {/if}
                        {#if block.text}<div class="bubble selectable">{block.text}</div>{/if}
                    </div>
                {:else if block.kind === "assistant"}
                    {#if block.text}
                        <div class="assistant md">{@html md(block.text)}</div>
                    {/if}
                {:else if block.kind === "work"}
                    <Work {clock} turn={block.turn} ontoggle={() => inspectingWork = true}>
                        {#each block.items as item (item.id)}
                            {#if item.kind === "thinking"}
                                <Thinking {item} />
                            {:else if item.kind === "tools"}
                                <ToolGroup items={item.items} projectId={meta.id} live={running && (item === blocks.at(-1) || (blocks.at(-1)?.streaming && item === blocks.at(-2)))} />
                            {:else}
                                <div class="assistant md">{@html md(item.text)}</div>
                            {/if}
                        {/each}
                    </Work>
                {:else if block.kind === "question"}
                    <div class="question">
                        <MessageCircleQuestion size={17} />
                        <div class="md">{@html md(block.text)}</div>
                    </div>
                {:else if block.kind === "error"}
                    <div class="error"><CircleAlert size={16} /> <span class="selectable">{block.text}</span></div>
                {:else if block.kind === "checks"}
                    <ChecksCard {block} />
                {:else if block.kind === "note"}
                    <div class="note">{block.text}</div>
                {:else if block.kind === "turn"}
                    <div class="turn">
                        <span class="duration" title="Time spent on this reply">
                            <Timer size={14} aria-hidden="true" />{formatDuration(block.seconds)}
                        </span>
                        {#if block.auto}
                            {@const route = routeText(block)}
                            <span class="route" title={route.title}>Auto · {route.label}</span>
                        {/if}
                        {#if block.time}
                            <time datetime={new Date(block.time).toISOString()} title={new Date(block.time).toLocaleString()}>
                                {clock.format(block.time)}
                            </time>
                        {/if}
                    </div>
                {/if}
            {/each}
            {#if waiting}
                <Thinking />
            {/if}
        </div>
    </div>

    {#if !pinned}
        <button class="jump" onclick={() => ((pinned = true), (scroller.scrollTop = scroller.scrollHeight))}><ArrowDown size={15} /></button>
    {/if}
</section>

<style>
    .ufiles {
        display: flex;
        flex-wrap: wrap;
        justify-content: flex-end;
        gap: 6px;
        margin-bottom: 6px;
    }
    .ufile {
        max-width: 220px;
        padding: 4px 9px;
        overflow: hidden;
        font: inherit;
        font-size: 12px;
        color: var(--text);
        text-overflow: ellipsis;
        white-space: nowrap;
        background: var(--bg-2);
        border: 1px solid var(--line);
        border-radius: 8px;
        cursor: pointer;
    }
    .empty h3 {
        margin: 0;
        font-size: 20px;
        font-weight: 560;
        letter-spacing: -0.3px;
        color: var(--text);
    }
    .empty p {
        margin: 6px 0 0;
        max-width: 310px;
        text-wrap: balance;
        color: var(--text-2);
        font-size: 14.5px;
    }
    .recent {
        display: inline-flex;
        align-items: center;
        gap: 7px;
        height: 34px;
        margin-top: 18px;
        padding: 0 14px;
        border-radius: 999px;
        border: 1px solid var(--line-2);
        color: var(--text-2);
        font-size: 13px;
        font-weight: 560;
        transition: background .15s, color .15s;
    }
    .recent:hover, .recent:focus-visible {
        background: var(--bg-1);
        color: var(--text);
    }
    .chat {
        flex: 1;
        min-height: 0;
        display: flex;
        flex-direction: column;
        position: relative;
    }
    .scroll {
        flex: 1;
        overflow-y: auto;
        padding: 18px 18px 12px;
    }
    .col {
        max-width: 780px;
        margin: 0 auto;
        display: flex;
        flex-direction: column;
        gap: 14px;
    }
    .col:has(.empty) {
        min-height: 100%;
        justify-content: safe center;
        padding: 20px 0 5vh;
    }
    .empty {
        display: flex;
        flex-direction: column;
        align-items: center;

        text-align: center;
        animation: rise 0.5s var(--ease);
    }
    .upicks {
        display: flex;
        flex-wrap: wrap;
        justify-content: flex-end;
        gap: 6px;
        margin-bottom: 6px;
    }
    .upick {
        position: relative;
        width: 84px;
        height: 84px;
        border-radius: 14px;
        overflow: hidden;
        border: 1.5px solid var(--pick);
        background: var(--bg-2);
    }
    .upick :global(.upick-img) {
        width: 100%;
        height: 100%;
        padding: 2px 2px 15px;
        background: transparent;
        border: 0;
        border-radius: 0;
    }
    .upick :global(.upick-img img) {
        object-fit: contain;
    }
    .upick .noimg {
        display: grid;
        place-items: center;
        height: 100%;
        padding-bottom: 14px;
        color: var(--muted);
    }
    .upick .badge {
        position: absolute;
        top: 4px;
        left: 4px;
        display: grid;
        place-items: center;
        width: 16px;
        height: 16px;
        border-radius: 50%;
        background: var(--pick);
        color: var(--pick-ink);
        box-shadow: 0 0 0 1.5px var(--surface);
        pointer-events: none;
    }
    .upick .caption {
        position: absolute;
        left: 0;
        right: 0;
        bottom: 0;
        padding: 2px 5px 3px;
        font-size: 10px;
        font-weight: 600;
        text-align: center;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        background: color-mix(in srgb, var(--surface) 88%, transparent);
        pointer-events: none;
    }
    .user {
        align-self: flex-end;
        max-width: 90%;
        display: flex;
        flex-direction: column;
        align-items: flex-end;
        gap: 8px;
        animation: msg-in 0.4s var(--ease);
        transform-origin: bottom right;
    }
    @keyframes msg-in {
        from {
            opacity: 0;
            transform: translateY(10px) scale(0.97);
        }
    }
    .bubble {
        background: var(--accent);
        color: var(--on-accent);
        padding: 10px 16px;
        border-radius: 22px;
        font-size: 15px;
        box-shadow: var(--shadow-sm);
        line-height: 1.5;
        font-weight: 480;
        max-width: 100%;
        white-space: pre-wrap;
        overflow-wrap: anywhere;
    }
    .uimgs {
        display: flex;
        gap: 6px;
        flex-wrap: wrap;
        justify-content: flex-end;
    }
    .uimgs :global(.uimg) {
        width: 112px;
        height: 84px;
    }
    .assistant {
        padding: 2px;
        animation: rise 0.35s var(--ease);
    }
    .bubble::selection {
        background: color-mix(in srgb, var(--on-accent) 28%, transparent);
    }
    .question {
        display: flex;
        gap: 10px;
        padding: 13px 16px;
        border-radius: 18px;
        background: var(--warn-bg);
        color: var(--warn);
        animation: rise 0.35s var(--ease);
    }
    .question :global(svg) {
        flex: none;
        margin-top: 2px;
    }
    .question .md {
        color: var(--text);
    }
    .error {
        display: flex;
        gap: 9px;
        align-items: flex-start;
        padding: 11px 16px;
        border-radius: 18px;
        background: var(--bad-bg);
        color: var(--bad);
        font-size: 13px;
        animation: rise 0.35s var(--ease);
    }
    .error :global(svg) {
        flex: none;
        margin-top: 2px;
    }
    .error span {
        color: var(--text);
    }
    .note {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 13px;
        color: var(--muted);
        margin: -2px 0 6px;
    }
    .turn, .duration {
        display: flex;
        align-items: center;
        gap: 6px;
    }
    .turn {
        gap: 12px;
        margin: -2px 2px 6px;
        font-size: 12px;
        font-weight: 520;
        font-variant-numeric: tabular-nums;
        color: var(--text-2);
    }
    .duration { font-weight: 610; }
    .route { white-space: nowrap; }
    .turn time {
        flex: 1;
        display: flex;
        align-items: center;
        gap: 12px;
    }
    .turn time::before {
        content: "";
        flex: 1;
        height: 1px;
        background: var(--line-2);
    }
    /* A message opened from History glows briefly. */
    .user:global(.flash) .bubble {
        animation: flash 1.8s var(--ease);
    }
    @keyframes flash {
        0%, 35% { box-shadow: 0 0 0 4px color-mix(in srgb, var(--text) 22%, transparent); }
        100% { box-shadow: 0 0 0 4px transparent; }
    }
    .user.steer .bubble {
        background: var(--surface);
        color: var(--text);
        border: 1.5px dashed color-mix(in srgb, var(--accent) 55%, transparent);
        box-shadow: none;
    }
    .user.steer .bubble::selection {
        background: var(--accent-bg);
    }
    .steer-tag {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        margin-bottom: -2px;
        font-size: 11.5px;
        font-weight: 600;
        color: var(--muted);
    }
    .steer-tag.pending {
        color: var(--text-2);
        animation: pulse 1.6s var(--ease) infinite;
    }
    .jump {
        position: absolute;
        left: 50%;
        bottom: 14px;
        width: 36px;
        height: 36px;
        margin-left: -18px;
        border-radius: 50%;
        display: grid;
        place-items: center;
        background: var(--surface);
        border: 1px solid var(--line-2);
        box-shadow: var(--shadow);
        animation: pop 0.3s var(--spring);
    }
</style>
