// Design requests go to the model picked in the composer, through OpenRouter or
// any OpenAI-compatible gateway set in Settings (for example a club or class
// proxy that holds the provider key, so students sign in with its token).
export const DEFAULT_API_BASE = "https://openrouter.ai/api/v1";
let apiBase = DEFAULT_API_BASE;
let lunaVision = false;
export function setApiBase(url) {
    const clean = String(url || "").trim().replace(/\/+$/, "");
    if (clean !== apiBase) lunaVision = false;
    apiBase = /^https:\/\/[^\s]+$|^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?(\/[^\s]*)?$/.test(clean) ? clean : DEFAULT_API_BASE;
    return apiBase;
}
export const usingOpenRouter = () => apiBase === DEFAULT_API_BASE;
const endpoint = () => apiBase + "/chat/completions";
// Auto picks a model for each message (see route.js): edits go to the low-cost model,
// everything else to the strong one, which also takes over an edit that runs into trouble.
export const AUTO_MODEL = "auto";
export const AUTO_EDIT = "mistralai/mistral-5-flash";
export const AUTO_OTHER = "openai/gpt-6.2-sol";
export const DEFAULT_MODEL = AUTO_MODEL;
// `context` is the fallback window in tokens; the provider's model list
// replaces it when it can be read (see loadContextWindows).
export const MODELS = [
    { id: AUTO_MODEL, label: "Auto", provider: "Mistral for edits, Sol for the rest", auto: true, note: "Recommended" },
    { id: "openai/gpt-6.2-sol", label: "GPT-6.2 Sol", provider: "OpenAI", context: 400000, cacheMinutes: 30 },
    { id: "google/gemini-4-neon", label: "Gemini Neon", provider: "Google", context: 1000000, cacheMinutes: 3 },
    // About a tenth of Sol's price in Dec 2026 tests: as good on small edits, slower and wordier on new designs.
    { id: "mistralai/mistral-5-flash", label: "Mistral 5 Flash", provider: "Mistral", context: 1000000, cacheMinutes: 3, note: "Low cost" },
];
/** How long after a reply the chat so far can usually be resent at the cached price. */
export const cacheMinutes = (id) => MODELS.find((m) => m.id === id)?.cacheMinutes ?? 0;
const windows = new Map();
/** The model's context window in tokens. */
export const contextWindow = (id) =>
    id === AUTO_MODEL ? Math.min(contextWindow(AUTO_EDIT), contextWindow(AUTO_OTHER)) : windows.get(id) || MODELS.find((m) => m.id === id)?.context || 200000;
/** Read context lengths from the gateway's model list (OpenRouter publishes them). Failures keep the fallbacks. */
export async function loadContextWindows() {
    try {
        const base = apiBase;
        const response = await fetch(base + "/models", { signal: AbortSignal.timeout(10000) });
        if (!response.ok) return;
        const data = await response.json();
        if (base !== apiBase) return;
        for (const m of data?.data || []) {
            if (m.id === TITLE_MODEL) lunaVision = m.architecture?.input_modalities?.includes("image") === true;
            const n = Number(m.context_length || m.top_provider?.context_length);
            if (MODELS.some((x) => x.id === m.id) && n > 1000) windows.set(m.id, n);
        }
    } catch {}
}
export const validModel = (id) => (MODELS.some((m) => m.id === id) ? id : DEFAULT_MODEL);
export const EFFORTS = [
    { id: "low", label: "Low" },
    { id: "medium", label: "Medium", note: "Recommended" },
    { id: "high", label: "High" },
    { id: "xhigh", label: "Extra" },
];

// A model's reasoning goes back with its tool calls, so it carries on from where it
// was instead of working things out again. It is mostly encrypted: only the model
// and gateway that produced it can read it, and its parts must go back unchanged.
// Gemini's cache depends on it too: without it, a user message anywhere after a tool
// call made everything since the system prompt full price again (measured Dec 2026).
const reasoningSource = (model) => model + " " + apiBase;

function withReasoning(messages, model, include) {
    return messages.map((m) => {
        if (!m.thought) return m;
        const { thought, ...rest } = m;
        return include && thought.from === reasoningSource(model) ? { ...rest, reasoning_details: thought.details } : rest;
    });
}

// The standard chat format allows only text in tool results. OpenRouter takes images
// there too; other gateways get them in a user message after the results.
function imagesAfterResults(messages) {
    const out = [];
    let images = [];
    const flush = () => {
        if (images.length) out.push({ role: "user", content: [{ type: "text", text: "Images from the tool results above:" }, ...images] });
        images = [];
    };
    for (const m of messages) {
        if (m.role !== "tool") flush();
        if (m.role === "tool" && Array.isArray(m.content)) {
            const [first, ...rest] = m.content;
            out.push({ ...m, content: first.text });
            images.push(...rest);
        } else out.push(m);
    }
    flush();
    return out;
}

/** Add streamed reasoning parts to a list, joining the pieces of one text or summary. */
export function addReasoning(details, parts) {
    for (const part of parts) {
        const last = details.at(-1);
        const key = { "reasoning.text": "text", "reasoning.summary": "summary" }[part?.type];
        if (key && last?.type === part.type && last.index === part.index && !last.signature) {
            const joined = (last[key] || "") + (part[key] || "");
            for (const [k, v] of Object.entries(part)) if (v != null) last[k] = v;
            last[key] = joined;
        } else if (part?.type) details.push({ ...part });
    }
    return details;
}

export async function chat({ apiKey, messages, tools, signal, onText, onReasoning, onRetry, onToolStart, reasoning = "medium", model = AUTO_OTHER, maxTokens = 16000 }) {
    let lastError;
    let sendReasoning = true;
    for (let attempt = 0; attempt < 3; attempt++) {
        try {
            if (attempt) onRetry?.();
            return await once();
        } catch (error) {
            lastError = error;
            // A provider that cannot read earlier reasoning (another one answered that step) does without it.
            if (error.status === 400 && sendReasoning && messages.some((m) => m.thought?.from === reasoningSource(model))) {
                sendReasoning = false;
                continue;
            }
            if (signal?.aborted || !error.retryable) throw error;
            await new Promise((r) => setTimeout(r, 1500 * (attempt + 1)));
        }
    }
    throw lastError;

    async function once() {
        const response = await fetch(endpoint(), {
            method: "POST",
            signal,
            headers: {
                Authorization: `Bearer ${apiKey}`,
                "Content-Type": "application/json",
                "HTTP-Referer": "https://localhost/panda-build",
                "X-Title": "Panda Build",
            },
            body: JSON.stringify({
                model,
                messages: withReasoning(usingOpenRouter() ? messages : imagesAfterResults(messages), model, sendReasoning),
                ...(tools ? { tools, tool_choice: "auto" } : {}),
                stream: true,
                usage: { include: true },
                reasoning: { effort: reasoning },
                max_tokens: maxTokens,
            }),
        });
        if (!response.ok) {
            const body = await response.text();
            let message = body.slice(0, 500);
            try {
                const parsed = JSON.parse(body);
                message = parsed.error?.metadata?.raw || parsed.error?.message || message;
            } catch {}
            const error = Error(
                response.status === 402
                    ? usingOpenRouter()
                        ? "Your OpenRouter account is out of credits for this request. Add credits at openrouter.ai/settings/credits, then send \"continue\"."
                        : "The model gateway refused this request for lack of credit (402). Ask whoever runs it, then send \"continue\"."
                    : response.status === 401
                      ? usingOpenRouter()
                          ? "OpenRouter rejected the API key. Check it in Settings."
                          : "The model gateway rejected your key or token. Check it in Settings."
                      : `Model request failed (${response.status}): ${message}`,
            );
            error.status = response.status;
            error.retryable = response.status === 429 || response.status >= 500;
            throw error;
        }
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "",
            content = "",
            usage = null,
            finish = null;
        const calls = [];
        const details = [];
        for (;;) {
            const { value, done } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            let nl;
            while ((nl = buffer.indexOf("\n")) >= 0) {
                const line = buffer.slice(0, nl).trim();
                buffer = buffer.slice(nl + 1);
                if (!line.startsWith("data:")) continue;
                const data = line.slice(5).trim();
                if (data === "[DONE]") continue;
                let chunk;
                try {
                    chunk = JSON.parse(data);
                } catch {
                    continue;
                }
                if (chunk.error) {
                    const error = Error("Model stream error: " + (chunk.error.message || JSON.stringify(chunk.error)));
                    error.retryable = !content && !calls.length;
                    throw error;
                }
                if (chunk.usage) usage = chunk.usage;
                finish = chunk.choices?.[0]?.finish_reason || finish;
                const delta = chunk.choices?.[0]?.delta;
                if (!delta) continue;
                if (Array.isArray(delta.reasoning_details)) addReasoning(details, delta.reasoning_details);
                // Reasoning arrives as `reasoning` (OpenRouter), `reasoning_content`
                // (some OpenAI-compatible gateways) or only as `reasoning_details`.
                // Encrypted reasoning has no readable text and is skipped.
                const thought =
                    (typeof delta.reasoning === "string" && delta.reasoning) ||
                    (typeof delta.reasoning_content === "string" && delta.reasoning_content) ||
                    (Array.isArray(delta.reasoning_details)
                        ? delta.reasoning_details.map((d) => (d?.type === "reasoning.encrypted" ? "" : d?.text || d?.summary || "")).join("")
                        : "");
                if (thought) onReasoning?.(thought);
                if (delta.content) {
                    content += delta.content;
                    onText?.(delta.content);
                }
                for (const tc of delta.tool_calls || []) {
                    if (!calls.length) onToolStart?.(content);
                    const slot = (calls[tc.index ?? calls.length] ||= {
                        id: "",
                        type: "function",
                        function: { name: "", arguments: "" },
                    });
                    if (tc.id) slot.id = tc.id;
                    if (tc.function?.name) slot.function.name += tc.function.name;
                    if (tc.function?.arguments) slot.function.arguments += tc.function.arguments;
                }
            }
        }
        const tool_calls = calls.filter(Boolean).map((c, i) => ({ ...c, id: c.id || `call_${Date.now()}_${i}` }));
        const message = { role: "assistant", content };
        if (tool_calls.length) message.tool_calls = tool_calls;
        if (details.length) message.thought = { from: reasoningSource(model), tokens: usage?.completion_tokens_details?.reasoning_tokens || 0, details };
        return {
            message,
            reasoningRefused: !sendReasoning,
            // The reply stopped at max_tokens: what it holds may be only reasoning, or half a call.
            cutOff: finish === "length",
            usage: {
                cost: usage?.cost || 0,
                prompt: usage?.prompt_tokens || 0,
                completion: usage?.completion_tokens || 0,
                reasoning: usage?.completion_tokens_details?.reasoning_tokens || 0,
                cached: usage?.prompt_tokens_details?.cached_tokens || 0,
            },
        };
    }
}

// Short names for designs come from a small, cheap model with reasoning off.
export const TITLE_MODEL = "openai/gpt-6-luna";

/**
 * Name a design from the user's first message: 2 to 5 words, title case,
 * no quotes. Returns null when the request fails or the reply is unusable;
 * callers keep their placeholder then.
 */
export async function designName({ apiKey, text, signal }) {
    const request = String(text || "").trim().slice(0, 2000);
    if (!apiKey || !request) return null;
    const reply = await lunaCompletion({
        apiKey, signal, text: request, maxTokens: 24,
        system: "You name CAD design projects. Reply with only the name: 2 to 5 words in Title Case naming the object being designed, " +
            "with key specs only if they identify it (\"M8 Hex Bolt\", \"GoPro Handlebar Mount\"). No quotes, no punctuation at the end, no explanation. " +
            "For a product link, name the product from the URL.",
    });
    const name = String(reply || "")
        .split("\n")[0]
        .replace(/^["'“”‘’`*#\s]+|["'“”‘’`*.\s]+$/g, "")
        .replace(/^(Title|Name):\s*/i, "")
        .trim();
    return name && name.length <= 60 ? name : null;
}

export const lunaCompletion = (options) => quickCompletion({ ...options, model: TITLE_MODEL });

/** One short answer from a small model with reasoning off. Returns null on any failure. */
export async function quickCompletion({ apiKey, model, system, text, image, maxTokens, signal }) {
    const content = image && (model !== TITLE_MODEL || lunaVision)
        ? [{ type: "text", text }, { type: "image_url", image_url: { url: image } }]
        : text;
    const response = await fetch(endpoint(), {
        method: "POST",
        signal: signal ?? AbortSignal.timeout(15000),
        headers: {
            Authorization: `Bearer ${apiKey}`,
            "Content-Type": "application/json",
            "HTTP-Referer": "https://localhost/panda-build",
            "X-Title": "Panda Build",
        },
        body: JSON.stringify({
            model,
            messages: [{ role: "system", content: system }, { role: "user", content }],
            reasoning: { effort: "none" },
            max_tokens: maxTokens,
        }),
    }).catch(() => null);
    if (!response?.ok) return null;
    const data = await response.json().catch(() => null);
    return data?.choices?.[0]?.message?.content || null;
}
