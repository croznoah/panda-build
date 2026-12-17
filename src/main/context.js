// Where a thread's context window goes. Token counts are estimated from the
// request (about 3.6 characters a token, a flat cost per image), then scaled
// so they add up to the prompt size the provider reported for the last request.

export const IMAGE_TOKENS = 850;
export const PARTS = ["system", "tools", "user", "images", "assistant", "results"];

const tokens = (text) => Math.ceil(String(text || "").length / 3.6);

/** Estimated tokens per part for a list of chat messages (and the tool definitions, if given). */
export function contextParts(messages, tools = null) {
    const parts = Object.fromEntries(PARTS.map((k) => [k, 0]));
    if (tools) parts.tools = tokens(JSON.stringify(tools));
    for (const m of messages) {
        let key = { system: "system", user: "user", assistant: "assistant", tool: "results" }[m.role] || "user";
        // In older chats, render and screenshot images are in a user message after the tool results.
        if (m.role === "user" && Array.isArray(m.content) && /^Images from the tool results/.test(m.content[0]?.text || "")) key = "results";
        if (Array.isArray(m.content)) {
            for (const p of m.content) {
                if (p.type === "image_url") parts.images += IMAGE_TOKENS;
                else parts[key] += tokens(p.text);
            }
        } else parts[key] += tokens(m.content);
        parts[key] += 4; // role and message framing
        parts.assistant += m.thought?.tokens || 0; // reasoning sent back with the message
        if (m.tool_calls?.length) parts.assistant += tokens(JSON.stringify(m.tool_calls.map((c) => c.function)));
    }
    return parts;
}

export const totalOf = (parts) => PARTS.reduce((sum, k) => sum + (parts[k] || 0), 0);

export function addParts(a, b) {
    return Object.fromEntries(PARTS.map((k) => [k, (a[k] || 0) + (b[k] || 0)]));
}

/** Multiply every part by ratio and round. */
export function scaleParts(parts, ratio = 1) {
    return Object.fromEntries(PARTS.map((k) => [k, Math.round((parts[k] || 0) * ratio)]));
}

/** The ratio between the provider's prompt count and our estimate, kept within sane bounds. */
export function calibrate(actual, estimate, previous = 1) {
    if (!(actual > 0) || !(estimate > 0)) return previous;
    return Math.min(4, Math.max(0.25, actual / estimate));
}
