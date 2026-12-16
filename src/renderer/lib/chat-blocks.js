// Conversations saved while the automatic reviewer existed can have a review
// after a reply. Keep that check with the actions that produced the reply.
//
// Keep thinking summaries at their original positions and keyed by their own
// IDs so an expanded summary stays open when more work arrives.
export function chatBlocks(timeline) {
    const blocks = [];
    function action(item) {
        const last = blocks.at(-1);
        if (last?.kind === "tools") last.items.push(item);
        else blocks.push({ kind: "tools", id: "work-" + item.id, items: [item] });
    }
    for (let i = 0; i < timeline.length; i++) {
        const item = timeline[i];
        const next = timeline[i + 1];
        if (item.kind === "tool") action(item);
        else if (item.kind === "assistant" && item.progress) blocks.push(item);
        else if (item.kind === "assistant" && (item.superseded || (next?.kind === "tool" && next.name !== "review"))) {
            if (item.text) action(item);
        } else if (item.kind === "assistant" && next?.name === "review") {
            action(next);
            i++;
            if (next.status !== "running") blocks.push(item);
        } else blocks.push(item);
    }
    return blocks;
}

// Keep a stable container while work streams so it can slide shut when the
// turn marker arrives. A streamed reply may still become a progress update.
export function groupWork(blocks) {
    const rows = [];
    let pending = [];

    function flush(turn) {
        const last = pending.findLast(item => item.kind !== "checks" && !item.steer);
        const complete = turn && Number.isFinite(turn.seconds) && last?.kind === "assistant"
            && !last.progress && !last.streaming && last.text?.trim();
        const activity = item => item.kind === "thinking" || item.kind === "tools"
            || (item.kind === "assistant" && (item.progress || item !== last));
        const work = complete && pending.filter(activity);
        if (work?.length) {
            // Keep steering messages accessible to History and checks next to the answer.
            for (const item of pending) {
                if (item === last) rows.push({ kind: "work", id: "activity-" + work[0].id, items: work, turn });
                if (!activity(item)) rows.push(item);
            }
        } else {
            for (const item of pending) {
                if (!activity(item)) rows.push(item);
                else if (rows.at(-1)?.kind === "work") rows.at(-1).items.push(item);
                else rows.push({ kind: "work", id: "activity-" + item.id, items: [item] });
            }
            if (turn) rows.push(turn);
        }
        pending = [];
    }

    for (const block of blocks) {
        if (block.kind === "turn") flush(block);
        else if (block.kind === "user" && !block.steer) {
            flush();
            rows.push(block);
        } else pending.push(block);
    }
    flush();
    return rows;
}
