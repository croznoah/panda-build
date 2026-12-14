<script>
    import { ArrowUp, Square, Plus, X } from "@lucide/svelte";
    import ModelPicker from "./ModelPicker.svelte";
    import { ui } from "./ui.svelte.js";

    let { onsend, onstop = null, running = false, placeholder = "Describe a part or paste a product link…", autofocus = false, large = false, draft = $bindable(null) } = $props();
    let text = $state("");
    let images = $state([]);
    let shared = $state(null); // a page shared from the user's Chrome

    // A capture from the extension lands here as a draft for the user to review.
    $effect(() => {
        if (!draft) return;
        const d = draft;
        draft = null;
        images = [...new Set([...images, ...d.images])].slice(0, 6);
        if (d.page?.url || d.page?.title) shared = d.page;
        if (!text.trim()) text = "Make a printable version of this.";
        requestAnimationFrame(() => input?.focus());
    });

    function pageContext(p) {
        const lines = [`Page shared from my own browser (Send to Panda extension): ${p.title || ""} ${p.url || ""}`.trim()];
        if (p.specs?.length) lines.push("Specs:\n" + p.specs.join("\n"));
        if (p.dims?.length) lines.push("Lines with measurements:\n" + p.dims.join("\n"));
        if (p.imageLinks?.length) lines.push("Gallery image links (not downloaded): " + p.imageLinks.join(" "));
        lines.push("The attached images are a screenshot and gallery images from that page.");
        return lines.join("\n");
    }
    let input, fileInput;
    let dragOver = $state(false);

    $effect(() => {
        if (autofocus) input?.focus();
    });

    async function addFiles(files) {
        for (const file of files) {
            if (!file.type.startsWith("image/") || images.length >= 6) continue;
            const url = await new Promise((resolve) => {
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result);
                reader.readAsDataURL(file);
            });
            if (!images.includes(url)) images = [...images, url];
        }
    }

    async function submit() {
        const value = text.trim();
        if ((!value && !images.length) || running) return;
        const message = (value || "Recreate this as a printable part.") + (shared ? "\n\n" + pageContext(shared) : "");
        const ok = await onsend(message, images);
        if (ok !== false) {
            text = "";
            images = [];
            shared = null;
        }
    }
</script>

<div
    class="composer"
    class:large
    class:drag={dragOver}
    role="group"
    ondragover={(e) => {
        e.preventDefault();
        dragOver = true;
    }}
    ondragleave={() => (dragOver = false)}
    ondrop={(e) => {
        e.preventDefault();
        dragOver = false;
        addFiles(e.dataTransfer.files);
    }}
>
    {#if shared}
        <div class="shared">
            <span>Shared from Chrome</span>
            <strong>{shared.title || shared.url}</strong>
            <button title="Remove page details" onclick={() => (shared = null)}><X size={12} /></button>
        </div>
    {/if}
    {#if images.length}
        <div class="thumbs">
            {#each images as src, i (i + src.slice(-24))}
                <div class="thumb">
                    <img {src} alt="Attachment {i + 1}" />
                    <button title="Remove" onclick={() => (images = images.filter((_, j) => j !== i))}><X size={12} /></button>
                </div>
            {/each}
        </div>
    {/if}
    <textarea
        bind:this={input}
        bind:value={text}
        rows="1"
        {placeholder}
        aria-label="Message to Panda"
        onpaste={(e) => {
            const files = [...(e.clipboardData?.files || [])];
            if (files.length) {
                e.preventDefault();
                addFiles(files);
            }
        }}
        onkeydown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
                e.preventDefault();
                submit();
            }
        }}
    ></textarea>
    <div class="row">
        <input
            bind:this={fileInput}
            type="file"
            accept="image/*"
            multiple
            hidden
            onchange={(e) => {
                addFiles([...e.currentTarget.files]);
                e.currentTarget.value = "";
            }}
        />
        <button class="attach" title="Attach images" aria-label="Attach images" onclick={() => fileInput.click()}>
            <Plus size={22} strokeWidth={1.8} />
        </button>
        {#if ui.efforts.length}
            <ModelPicker />
        {/if}
        {#if running}
            <button class="send stop" title="Stop" onclick={onstop}><Square size={13} fill="currentColor" /></button>
        {:else}
            <button class="send" title="Send" disabled={!text.trim() && !images.length} onclick={submit}><ArrowUp size={20} strokeWidth={2} /></button>
        {/if}
    </div>
</div>

<style>
    .composer {
        background: var(--surface);
        border: 1px solid var(--line);
        border-radius: 26px;
        padding: 10px 8px 8px;
        box-shadow: 0 2px 8px rgb(0 0 0 / 0.04), 0 4px 24px rgb(0 0 0 / 0.035);
        transition: border-color 0.2s var(--ease), box-shadow 0.2s var(--ease);
    }
    .composer:focus-within {
        border-color: var(--line-2);
    }
    .composer.drag {
        border-color: var(--muted);
        box-shadow: 0 0 0 4px var(--accent-bg);
    }
    textarea {
        display: block;
        field-sizing: content;
        width: 100%;
        resize: none;
        border: 0;
        outline: none;
        background: transparent;
        min-height: 34px;
        max-height: 260px;
        font-size: 16px;
        line-height: 22px;
        user-select: text;
        padding: 6px 10px;
    }
    textarea:focus-visible {
        outline: none;
    }
    .large textarea {
        font-size: 15.5px;
    }
    textarea::placeholder {
        color: color-mix(in srgb, var(--muted) 32%, var(--text-2));
    }
    .row {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-top: 12px;
    }
    .attach, .send {
        flex-shrink: 0;
        display: grid;
        place-items: center;
        width: 36px;
        height: 36px;
        border-radius: 50%;
        transition: background 0.2s var(--ease), transform 0.25s var(--spring);
    }
    .attach {
        margin-right: auto;
        color: var(--text);
    }
    .attach:hover {
        color: var(--text);
        background: var(--bg-3);
    }
    .send {
        background: var(--accent);
        color: var(--on-accent);
    }
    .send:hover:not(:disabled) {
        background: var(--accent-hover);
    }
    .send:active:not(:disabled) {
        transform: scale(0.92);
    }
    .send:disabled {
        background: var(--bg-3);
        color: var(--muted);
        cursor: default;
    }
    .send.stop {
        animation: pop 0.3s var(--spring);
    }
    .shared {
        display: flex;
        align-items: center;
        gap: 8px;
        margin: 4px 4px 8px 4px;
        padding: 6px 8px 6px 14px;
        border-radius: 999px;
        background: var(--bg-2);
        animation: rise 0.3s var(--ease);
        font-size: 12.5px;
        min-width: 0;
    }
    .shared span {
        color: var(--muted);
        font-weight: 560;
        white-space: nowrap;
    }
    .shared strong {
        font-weight: 520;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        flex: 1;
    }
    .thumbs {
        display: flex;
        gap: 8px;
        flex-wrap: wrap;
        margin: 4px 4px 8px;
    }
    .thumb {
        position: relative;
        width: 64px;
        height: 64px;
        border-radius: 14px;
        overflow: hidden;
        border: 1px solid var(--line-2);
        background: #fff;
        animation: pop 0.3s var(--spring);
    }
    .thumb img {
        width: 100%;
        height: 100%;
        object-fit: cover;
    }
    .thumb button {
        position: absolute;
        top: 3px;
        right: 3px;
        display: grid;
        place-items: center;
        width: 18px;
        height: 18px;
        border-radius: 50%;
        background: rgba(0, 0, 0, 0.7);
        color: #fff;
    }
</style>
