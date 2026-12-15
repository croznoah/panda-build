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
