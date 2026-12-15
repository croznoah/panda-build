// Conversations saved while the automatic reviewer existed can have a review
// after a reply. Keep that check with the actions that produced the reply.
//
// Reasoning traces ("thinking" items) join the work group of the step they
// planned. A trace that is still streaming, or that led to the final answer,
// stands on its own.
export function chatBlocks(timeline) {
    const blocks = [];
    const skip = new Set();
    function action(item) {
        const last = blocks.at(-1);
        if (last?.kind === "tools") last.items.push(item);
        else blocks.push({ kind: "tools", id: "work-" + item.id, items: [item] });
    }
    for (let i = 0; i < timeline.length; i++) {
        const item = timeline[i];
        if (skip.has(item)) continue;
        const next = timeline[i + 1];
        if (item.kind === "thinking") {
            let j = i + 1;
            while (timeline[j]?.kind === "thinking") j++;
            const after = timeline[j];
            if (item.streaming || !after) blocks.push(item);
            else if (after.kind === "tool") action(item);
            else if (after.kind === "assistant" && after.progress) {
                // The step's progress line reads first, then its trace opens the work group.
                blocks.push(after);
                skip.add(after);
                blocks.push({ kind: "tools", id: "work-" + item.id, items: [item] });
            } else if (after.kind === "assistant" && timeline[j + 1]?.kind === "tool" && timeline[j + 1].name !== "review") action(item);
            else blocks.push(item);
        } else if (item.kind === "tool") action(item);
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
