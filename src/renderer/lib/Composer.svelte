<script>
    import WorkingDots from "./WorkingDots.svelte";
    import { flip } from "svelte/animate";
    import { prefersReducedMotion } from "svelte/motion";
    import { scale, slide } from "svelte/transition";
    import { pickInk } from "./pick-color.js";
    import { ArrowUp, Square, Plus, X, MousePointer2, Ruler, Box, FileText, CornerDownRight } from "@lucide/svelte";
    import ModelPicker from "./ModelPicker.svelte";
    import ContextMeter from "./ContextMeter.svelte";
    import { ui, removePick } from "./ui.svelte.js";

    // running: the agent is working on this conversation. A message sent then
    // steers it (text and model selections; attachments wait for the next turn).
    // busyElsewhere: the title of another chat of this design the agent is working in.
    let { onsend, onstop = null, running = false, placeholder = "Describe a part or paste a product link…", autofocus = false, large = false, draft = $bindable(null), projectId = null, floating = false, busyElsewhere = null, onshowbusy = null, context = undefined } = $props();
    const steering = $derived(running && !busyElsewhere);
    const picks = $derived(projectId && ui.picks.projectId === projectId ? ui.picks.items : []);
    // Selecting on the model is offered only when this design has one.
    const canSelect = $derived(!!projectId && ui.shown.projectId === projectId && ui.shown.parts > 0);
    let text = $state("");
    let images = $state([]);
    // CAD and document attachments: solids (STEP, IGES, BREP, FreeCAD) to design around, meshes (STL, 3MF, OBJ, PLY, glTF),
    // PDF datasheets and drawings, DXF and SVG outlines.
    let files = $state([]);
    // Model selections, images and files share one row of same-size tiles.
    const SOLID = /\.(step|stp|iges|igs|brep|brp|fcstd|stl|3mf|obj|ply|glb|gltf|off)$/i;
    const tiles = $derived([
        ...picks.map((item) => ({ kind: "pick", key: "pick:" + item.description, item })),
        ...images.map((src) => ({ kind: "image", key: "image:" + src, src })),
        ...files.map((file) => ({ kind: "file", key: "file:" + file.name, file })),
    ]);
    let thumbHeight = $state(0);
    let strip = $state();
    let lastCount = 0;
    // Fade whichever edge has more tiles past it.
    let moreLeft = $state(false), moreRight = $state(false);
    function edges() {
        if (!strip) return;
        moreLeft = strip.scrollLeft > 1;
        moreRight = strip.scrollLeft + strip.clientWidth < strip.scrollWidth - 1;
    }
    // Bring a newly added attachment into view at the end of the row.
    $effect(() => {
        const count = tiles.length;
        if (count > lastCount && strip) requestAnimationFrame(() => strip.scrollTo({ left: strip.scrollWidth, behavior: motion ? "smooth" : "auto" }));
        lastCount = count;
        requestAnimationFrame(edges);
    });
    // A plain mouse wheel scrolls the row sideways once it overflows.
    function wheel(e) {
        if (!strip || strip.scrollWidth <= strip.clientWidth || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
        e.preventDefault();
        strip.scrollLeft += e.deltaY;
    }
    const extension = (name) => name.split(".").pop().toUpperCase();
    const motion = $derived(prefersReducedMotion.current ? 0 : 240);
    const FILE_EXT = /\.(step|stp|iges|igs|brep|brp|fcstd|stl|3mf|obj|ply|glb|gltf|off|dxf|svg|pdf)$/i;
    const MAX_FILE = 50 * 1024 * 1024;

    // A prompt handed in from elsewhere (the Simulation tab) lands here as a draft.
    $effect(() => {
        if (!draft) return;
        const d = draft;
        draft = null;
        if (!d.prompt) return;
        text = [text.trim(), d.prompt].filter(Boolean).join("\n");
        requestAnimationFrame(() => input?.focus());
    });

    let input, fileInput;
    let dragOver = $state(false);

    $effect(() => {
        if (autofocus) input?.focus();
    });

    async function addFiles(list) {
        for (const file of list) {
            if (FILE_EXT.test(file.name)) {
                if (files.length >= 6 || file.size > MAX_FILE || files.some((f) => f.name === file.name)) continue;
                const bytes = await file.arrayBuffer();
                if (files.length < 6 && !files.some(f => f.name === file.name)) files = [...files, { name: file.name, size: file.size, bytes }];
                continue;
            }
            if (!file.type.startsWith("image/") || images.length >= 6) continue;
            const url = await new Promise((resolve) => {
                const reader = new FileReader();
                reader.onload = () => resolve(reader.result);
                reader.readAsDataURL(file);
            });
            if (!images.includes(url)) images = [...images, url];
        }
    }

    let sending = $state(false);
    async function submit() {
        const value = text.trim();
        if (busyElsewhere || sending) return;
        if (steering) {
            if (!value) return;
            sending = true;
            const ok = await onsend(value, [], []).finally(() => (sending = false));
            if (ok !== false) text = "";
            return;
        }
        if (!value && !images.length && !files.length) return;
        const fallback = files.length && !images.length ? "Use the attached files." : "Recreate this as a printable part.";
        const message = value || fallback;
        const ok = await onsend(message, images, files);
        if (ok !== false) {
            text = "";
            images = [];
            files = [];
        }
    }
</script>

<div
    class="composer"
    class:steering
    class:large
    class:floating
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
    {#if busyElsewhere}
        <div class="elsewhere" role="status">
            <WorkingDots size={11} />
            <span>Panda is working in <strong>{busyElsewhere}</strong></span>
            {#if onshowbusy}<button onclick={onshowbusy}>Go to chat</button>{/if}
        </div>
    {/if}
    {#if images.length}
        <div class="mat-tip" transition:slide={{ duration: motion }}>
            <Ruler size={13} />
            <span>For true size, photograph the part from above on the measuring mat:</span>
            <button onclick={() => window.panda.saveMat("a4")}>A4</button>
            <button onclick={() => window.panda.saveMat("letter")}>Letter</button>
        </div>
    {/if}
    <!-- Measure the row's natural height so adding the first item and removing the last both animate. -->
    <div class="gallery-row" style:height={thumbHeight + "px"}>
        <div class="thumbs" class:filled={tiles.length > 0} bind:offsetHeight={thumbHeight} bind:this={strip} onwheel={wheel} onscroll={edges}
            class:more-left={moreLeft} class:more-right={moreRight}>
            {#each tiles as tile (tile.key)}
                {@const color = tile.item?.color || "#1f6bff"}
                <div class="thumb" class:pick={tile.kind === "pick"} class:file={tile.kind === "file"}
                    title={tile.kind === "pick" ? tile.item.description : tile.kind === "file" ? `${tile.file.name} (${(tile.file.size / 1024 / 1024).toFixed(1)} MB)` : undefined}
                    style:--pick={tile.kind === "pick" ? color : null} style:--pick-ink={tile.kind === "pick" ? pickInk(color) : null}
                    animate:flip={{ duration: motion }} transition:scale={{ start: 0.88, duration: motion * 0.8 }}>
                    {#if tile.kind === "pick"}
                        {@const item = tile.item}
                        {#if item.thumb}<img src={item.thumb} alt="" draggable="false" />{/if}
                        <span class="badge"><MousePointer2 size={10} strokeWidth={2.4} /></span>
                        <span class="caption">{item.label}</span>
                        <button title="Remove selection" aria-label="Remove selection: {item.label}" onclick={() => removePick(picks.indexOf(item))}><X size={12} /></button>
                    {:else if tile.kind === "image"}
                        {@const n = images.indexOf(tile.src) + 1}
                        <img src={tile.src} alt="Image {n}" />
                        <button title="Remove" aria-label="Remove image {n}" onclick={() => (images = images.filter(src => src !== tile.src))}><X size={12} /></button>
                    {:else}
                        {@const f = tile.file}
                        <span class="glyph">
                            {#if SOLID.test(f.name)}<Box size={24} strokeWidth={1.6} />{:else}<FileText size={24} strokeWidth={1.6} />{/if}
                            <span class="ext">{extension(f.name)}</span>
                        </span>
                        <span class="caption">{f.name}</span>
                        <button title="Remove" aria-label="Remove {f.name}" onclick={() => (files = files.filter(file => file !== f))}><X size={12} /></button>
                    {/if}
                </div>
            {/each}
        </div>
    </div>
    <textarea
        bind:this={input}
        bind:value={text}
        rows="1"
        placeholder={steering ? "Steer Panda: it reads this at its next step…" : busyElsewhere ? "Wait for Panda to finish in the other chat…" : placeholder}
        aria-label={steering ? "Steering message to Panda" : "Message to Panda"}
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
            accept="image/*,.step,.stp,.iges,.igs,.brep,.brp,.fcstd,.stl,.3mf,.obj,.ply,.glb,.gltf,.off,.dxf,.svg,.pdf"
            multiple
            hidden
            onchange={(e) => {
                addFiles([...e.currentTarget.files]);
                e.currentTarget.value = "";
            }}
        />
        <button class="attach" class:solo={!canSelect} disabled={steering} title={steering ? "Attachments can be sent once Panda finishes" : "Attach images, CAD models (STEP, IGES, 3MF, STL, OBJ, FreeCAD…), DXF, SVG or PDFs"} aria-label="Attach files" onclick={() => fileInput.click()}>
            <Plus size={22} strokeWidth={1.8} />
        </button>
        {#if canSelect}
            <button
                class="select"
                class:active={ui.picking}
                aria-pressed={ui.picking}
                title={ui.picking ? "Stop selecting (Esc)" : "Select a face or edge on the model"}
                aria-label="Select on the model"
                onclick={() => (ui.picking = !ui.picking)}
            >
                <MousePointer2 size={18} strokeWidth={1.9} />
            </button>
        {/if}
        {#if ui.efforts.length}
            <ModelPicker />
        {/if}
        {#if context !== undefined}
            <ContextMeter {context} />
        {/if}
        {#if steering}
            {#if text.trim()}
                <button class="steer" title="Send now: Panda reads it at its next step and adjusts (Enter)" onclick={submit} disabled={sending}>
                    <CornerDownRight size={15} strokeWidth={2.2} /> Steer
                </button>
            {/if}
            <button class="send stop" title="Stop" aria-label="Stop" onclick={onstop}><Square size={13} fill="currentColor" /></button>
        {:else}
            <button class="send" title={busyElsewhere ? "Panda is working in another chat" : "Send"} disabled={!!busyElsewhere || (!text.trim() && !images.length && !files.length)} onclick={submit}><ArrowUp size={20} strokeWidth={2} /></button>
        {/if}
    </div>
</div>

<style>
    .gallery-row {
        position: relative;
        overflow: clip;
        transition: height 0.24s var(--ease);
    }
    .composer {
        background: var(--surface);
        border: 1px solid var(--line);
        border-radius: 26px;
        padding: 10px 8px 8px;
        box-shadow: 0 2px 8px rgb(0 0 0 / 0.04), 0 4px 24px rgb(0 0 0 / 0.035);
        transition: border-color 0.2s var(--ease), box-shadow 0.2s var(--ease);
    }
    /* Its own card in the editor sidebar, matching the panel above it. */
    .composer.floating {
        flex: none;
        border-radius: 20px;
        background: var(--bg);
        border-color: var(--line);
        box-shadow: none;
        padding: 12px 10px 10px;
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
    /* Attach and select sit close together, as do the model picker and the
       context meter; the send controls keep more room. */
    .row {
        --control-size: 36px;
        display: flex;
        align-items: center;
        gap: 2px;
        margin-top: 12px;
    }
    .row > .steer,
    .row > .send {
        margin-left: 6px;
    }
    .attach, .send, .select {
        flex-shrink: 0;
        display: grid;
        place-items: center;
        width: 36px;
        height: 36px;
        border-radius: 50%;
        transition: background 0.2s var(--ease), color 0.2s var(--ease), transform 0.25s var(--spring);
    }
    .attach.solo, .select {
        margin-right: auto;
    }
    .select {
        color: var(--text);
        animation: pop 0.3s var(--spring);
    }
    .select:hover {
        background: var(--bg-3);
    }
    .select.active {
        background: var(--accent);
        color: var(--on-accent);
    }
    .attach {
        color: var(--text);
    }
    .attach:hover:not(:disabled) {
        color: var(--text);
        background: var(--bg-3);
    }
    .attach:disabled {
        opacity: 0.35;
        cursor: default;
    }
    /* Steering: the agent is working, and what is typed now redirects it. */
    .composer.steering {
        border-color: color-mix(in srgb, var(--accent) 30%, var(--line));
    }
    .steer {
        flex-shrink: 0;
        display: inline-flex;
        align-items: center;
        gap: 6px;
        height: 36px;
        padding: 0 15px 0 12px;
        border-radius: 999px;
        background: var(--accent);
        color: var(--on-accent);
        font-size: 13.5px;
        font-weight: 640;
        animation: pop 0.3s var(--spring);
        transition: background 0.2s var(--ease), transform 0.25s var(--spring);
    }
    .steer:hover:not(:disabled) {
        background: var(--accent-hover);
    }
    .steer:active:not(:disabled) {
        transform: scale(0.95);
    }
    .steering .send.stop {
        background: var(--bg-3);
        color: var(--text);
    }
    .steering .send.stop:hover {
        background: var(--line-2);
    }
    .elsewhere {
        display: flex;
        align-items: center;
        gap: 7px;
        margin: -2px 0 8px;
        padding: 7px 8px 7px 12px;
        border-radius: 12px;
        background: var(--bg-2);
        font-size: 12.5px;
        color: var(--text-2);
        animation: rise 0.3s var(--ease);
    }
    .elsewhere span {
        flex: 1;
        min-width: 0;
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
    }
    .elsewhere strong {
        font-weight: 620;
        color: var(--text);
    }
    .elsewhere button {
        flex: none;
        height: 26px;
        padding: 0 10px;
        border-radius: 999px;
        border: 1px solid var(--line-2);
        font-size: 12px;
        font-weight: 580;
        color: var(--text);
    }
    .elsewhere button:hover {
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
    .mat-tip {
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 6px;
        margin: 2px 8px 6px;
        font-size: 12px;
        color: var(--muted);
    }
    .mat-tip button {
        padding: 1px 8px;
        border-radius: 999px;
        border: 1px solid var(--line-2);
        font-size: 11.5px;
        font-weight: 560;
        color: var(--text-2);
    }
    .mat-tip button:hover { background: var(--bg-2); color: var(--text); }
    /* One row that scrolls sideways; the padding leaves room for the pick outline. */
    .thumbs {
        display: flex;
        gap: 8px;
        overflow-x: auto;
        overscroll-behavior-x: contain;
        scrollbar-width: none;
        --fade-left: 0px;
        --fade-right: 0px;
        mask-image: linear-gradient(to right, transparent, #000 var(--fade-left), #000 calc(100% - var(--fade-right)), transparent);
    }
    .thumbs.more-left { --fade-left: 28px; }
    .thumbs.more-right { --fade-right: 28px; }
    .thumbs.filled {
        padding: 4px 4px 8px;
    }
    .thumb {
        position: relative;
        flex: none;
        width: 88px;
        height: 88px;
        border-radius: 16px;
        overflow: hidden;
        border: 1px solid var(--line-2);
        background: #fff;
    }
    .thumb img {
        width: 100%;
        height: 100%;
        object-fit: cover;
    }
    .thumb.pick {
        background: var(--bg-2);
        border: 1.5px solid var(--pick);
    }
    .thumb.pick img {
        object-fit: contain;
        padding: 4px 4px 18px;
    }
    .thumb.file {
        background: var(--bg-2);
        color: var(--text-2);
    }
    .glyph {
        position: absolute;
        inset: 0 0 18px;
        display: flex;
        flex-direction: column;
        align-items: center;
        justify-content: center;
        gap: 4px;
    }
    .ext {
        font-size: 9.5px;
        font-weight: 700;
        letter-spacing: .4px;
        color: var(--muted);
    }
    .thumb .badge {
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
    }
    .thumb .caption {
        position: absolute;
        left: 0;
        right: 0;
        bottom: 0;
        padding: 3px 6px 4px;
        font-size: 10.5px;
        font-weight: 600;
        line-height: 1.2;
        text-align: center;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
        color: var(--text);
        background: color-mix(in srgb, var(--surface) 88%, transparent);
    }
    .thumb button {
        position: absolute;
        top: 4px;
        right: 4px;
        display: grid;
        place-items: center;
        width: 20px;
        height: 20px;
        border-radius: 50%;
        background: rgba(0, 0, 0, 0.7);
        color: #fff;
    }
</style>
