<script>
    import { onMount, untrack } from "svelte";
    import { ArrowLeft, X, MessageSquare, History as HistoryIcon, Download, ChevronDown, Package, FileBox, FolderOpen, MoreHorizontal, Copy, Settings as SettingsIcon, SlidersHorizontal, DraftingCompass, LoaderCircle, Layers, Globe, Shapes, ListChecks } from "@lucide/svelte";
    import ObjectGlyph from "./ObjectGlyph.svelte";
    import Chat from "./Chat.svelte";
    import ThreadBar from "./ThreadBar.svelte";
    import Composer from "./Composer.svelte";
    import Panel from "./Panel.svelte";
    import History from "./History.svelte";
    import Properties from "./Properties.svelte";
    import { themeOf } from "./theme-color.js";
    import Tabs from "./Tabs.svelte";
    import Menu from "./Menu.svelte";
    import { ui } from "./ui.svelte.js";
    import WorkingDots from "./WorkingDots.svelte";
    import WindowControls from "./WindowControls.svelte";

    // running: the agent is working on this design; runningThread: in which chat.
    let {
        meta, timeline, info, usage, runStarted = null, modelVersion, filesVersion, view, progress = null, notify, running, draft = $bindable(null),
        chatList = $bindable(false), threads = [], threadId = null, runningThread = null, threadUnread = {}, context = null, onthread, onnewthread, ondeletethread,
        design, tabs, projectsById, runningById, onactivate, onclose, side = $bindable(), tab = $bindable(),
        onhome, onsend, onstop, onrename, oncopy, onrestored, oncanvas, ontheme,
    } = $props();
    const liveHere = $derived(!!runningThread && runningThread === threadId);
    const busyTitle = $derived(runningThread && runningThread !== threadId ? threads.find((t) => t.id === runningThread)?.title || "another chat" : null);

    let sideOpen = $state(localStorage.getItem("chatOpen") !== "0");
    let sideWidth = $state(Number(localStorage.getItem("chatWidth")) || 420);
    let edges = $state(true);
    let preview = $state(null); // a version being previewed
    let compare = $state("version"); // while previewing: version | current | overlay
    let chatFocus = $state(null); // a chat message to scroll to
    let strip;
    let menu = $state(null);
    let versionsTick = $state(0);
    let unread = $state(false);

    $effect(() => localStorage.setItem("chatOpen", sideOpen ? "1" : "0"));
    onMount(() => strip.querySelector(".active")?.scrollIntoView({ inline: "nearest", block: "nearest" }));
    // New agent output while the chat is out of view lights the Chat tab.
    let seen = untrack(() => timeline.length);
    $effect(() => {
        const n = timeline.length;
        if (n > seen && !(sideOpen && side === "chat")) unread = true;
        seen = n;
    });
    $effect(() => {
        if (sideOpen && side === "chat") unread = false;
    });
    function askPanda(prompt) {
        chatList = false;
        sideOpen = true;
        side = "chat";
        draft = { prompt };
    }
    const tool = $derived(liveHere ? timeline.at(-1) : null);
    const action = $derived(tool?.kind === "tool" && tool.status === "running"
        ? (tool.id === view?.id ? view.action : "Inspecting design") : tool?.kind === "thinking" ? "Thinking" : "Working");
    // The Model tab stays in front while Panda works. A simulation that finished
    // during the turn opens once the turn is over; one run outside a turn opens at once.
    let simulated = false;
    onMount(() => window.panda.on.simulation(({ projectId, completed }) => {
        if (!completed || projectId !== meta.id || preview) return;
        if (untrack(() => running)) simulated = true;
        else tab = "simulation";
    }));
    // A finished turn saves a version.
    let wasRunning = untrack(() => running);
    $effect(() => {
        if (wasRunning && !running) {
            versionsTick++;
            if (simulated && !untrack(() => preview) && untrack(() => tab) === "model") tab = "simulation";
            simulated = false;
        }
        wasRunning = running;
    });
    // Leaving the History tab ends a preview.
    $effect(() => {
        if (side !== "history" || !sideOpen) untrack(() => preview && (preview = null));
    });

    onMount(() => {
        const keys = (e) => {
            if (ui.settings) return;
            if ((e.ctrlKey || e.metaKey) && e.key === "b") {
                e.preventDefault();
                sideOpen = !sideOpen;
            }
            if (e.key === "Escape" && preview && !ui.settings && !ui.menu) preview = null;
        };
        addEventListener("keydown", keys);
        return () => removeEventListener("keydown", keys);
    });

    function drag(ev) {
        ev.preventDefault();
        const start = ev.clientX,
            width = sideOpen ? sideWidth : 0;
        ui.dragging = true;
        const move = (e) => {
            const want = width + (e.clientX - start);
            // From hidden, a short drag right brings the panel back.
            if (!sideOpen) {
                if (want < 60) return;
                sideOpen = true;
            }
            sideWidth = Math.min(Math.max(340, want), Math.min(720, innerWidth - 560));
        };
        const up = () => {
            removeEventListener("pointermove", move);
            removeEventListener("pointerup", up);
            ui.dragging = false;
            localStorage.setItem("chatWidth", String(sideWidth));
        };
        addEventListener("pointermove", move);
        addEventListener("pointerup", up);
    }

    // Export: files go into a top-level folder of the design (stl/, drawings/…), and the
    // toast links to it, so the design folder is where people find what they made.
    let exporting = $state(null); // kind being exported
    const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
    const EXPORTS = {
        stl: { done: (n) => `Saved ${plural(n, "print-ready STL file")}` },
        step: { done: (n) => `Saved ${plural(n, "STEP file")}` },
        iges: { done: (n) => `Saved ${plural(n, "IGES file")}` },
        brep: { done: (n) => `Saved ${plural(n, "BREP file")}` },
        "3mf": { done: () => "Saved a 3MF with every part" },
        glb: { done: () => "Saved a glTF scene (GLB, in metres)" },
        obj: { done: (n) => `Saved ${plural(n, "OBJ mesh", "OBJ meshes")}` },
        ply: { done: (n) => `Saved ${plural(n, "PLY mesh", "PLY meshes")}` },
        drawings: { done: () => "Saved drawings (PDF) and 1:1 DXF views" },
        bom: { done: () => "Saved the bill of materials (CSV)" },
    };
    async function runExport(kind) {
        if (exporting) return;
        exporting = kind;
        try {
            const r = await window.panda.files.exportAll(meta.id, kind);
            if (r?.error) return notify(r.error);
            const actions = [{ label: "Show in folder", link: true, run: () => window.panda.files.openExported(r.primary || r.files[0], "reveal") }];
            if (kind === "drawings") actions.push({ label: "Open PDF", run: () => window.panda.files.openExported(r.primary, "open") });
            notify(`${EXPORTS[kind].done(r.files.length)} to ${r.folder}/`, actions);
        } catch {
            notify("Export failed. Try again.");
        } finally {
            exporting = null;
        }
    }

    function exportMenu(e) {
        if (exporting) return;
        const r = e.currentTarget.getBoundingClientRect();
        menu = {
            x: r.right,
            y: r.bottom + 8,
            items: [
                { label: "STL", note: "For printing, one file per part", icon: Package, onclick: () => runExport("stl") },
                { label: "3MF", note: "One slicer plate with every part", icon: Layers, onclick: () => runExport("3mf") },
                "-",
                { label: "STEP", note: "SOLIDWORKS, Fusion, Onshape, any CAD", icon: FileBox, onclick: () => runExport("step") },
                { label: "IGES", note: "Older CAD and CAM tools", icon: FileBox, onclick: () => runExport("iges") },
                { label: "BREP", note: "FreeCAD and Open CASCADE", icon: FileBox, onclick: () => runExport("brep") },
                "-",
                { label: "glTF", note: "Web, slides and AR viewers", icon: Globe, onclick: () => runExport("glb") },
                { label: "OBJ", note: "Blender and rendering", icon: Shapes, onclick: () => runExport("obj") },
                { label: "PLY", note: "Mesh with colours", icon: Shapes, onclick: () => runExport("ply") },
                "-",
                { label: "Drawings", note: "PDF sheets and 1:1 DXF", icon: DraftingCompass, onclick: () => runExport("drawings") },
                { label: "Bill of materials", note: "Parts and hardware, CSV", icon: ListChecks, onclick: () => runExport("bom") },
            ],
        };
    }
    function moreMenu(e) {
        const r = e.currentTarget.getBoundingClientRect();
        menu = {
            x: r.right,
            y: r.bottom + 8,
            items: [
                { label: "Make a copy", icon: Copy, onclick: () => oncopy() },
                { label: "Show in folder", icon: FolderOpen, onclick: () => window.panda.projects.reveal(meta.id) },
                "-",
                { label: "Settings", icon: SettingsIcon, onclick: () => (ui.settings = true) },
            ],
        };
    }

    async function restore(version) {
        const r = await window.panda.versions.restore(meta.id, version.id);
        if (r?.error) return notify(r.error);
        preview = null;
        versionsTick++;
        await onrestored();
        notify("Version restored. The previous state was saved to history.");
    }

    // From History: show the chat a version came from, at the message that started it.
    async function openChatAt(tid, turnId) {
        chatList = false;
        side = "chat";
        sideOpen = true;
        await onthread(tid);
        chatFocus = turnId || null;
    }

    const sideTabs = $derived([
        { id: "chat", label: "Chat", icon: MessageSquare, badge: unread },
        { id: "history", label: "History", icon: HistoryIcon },
        { id: "properties", label: "Properties", icon: SlidersHorizontal },
    ]);
</script>

<div class="editor" class:collapsed={!sideOpen} style:--side-width={sideWidth + "px"}>
    <header class="window-drag">
        <nav aria-label="Open designs">
            <button class="icon-btn add" title="All designs" aria-label="All designs" onclick={onhome}><ArrowLeft size={19} /></button>
            <div class="strip" bind:this={strip} onwheel={(event) => {
                if (Math.abs(event.deltaY) > Math.abs(event.deltaX)) strip.scrollLeft += event.deltaY;
            }}>
                {#each tabs as item (item.key)}
                    {@const project = projectsById[item.id]}
                    {@const title = item.id === meta.id ? meta.title : project?.title ?? "Untitled"}
                    <div class="design-tab" class:active={item === design}>
                        <button class="select" {title} aria-current={item === design ? "page" : undefined} onclick={() => onactivate(item)}>
                            <span class="favicon">
                                {#if runningById[item.id]}
                                    <WorkingDots size={14} label="Working" />
                                {:else if project?.thumb}
                                    <img src={project.thumb} alt="" draggable="false" />
                                {:else}
                                    <ObjectGlyph size={22} centered />
                                {/if}
                            </span>
                            <span class="tab-title">{title}</span>
                        </button>
                        <button class="close" aria-label={`Close ${title}`} title="Close tab" onclick={() => onclose(item)}><X size={14} /></button>
                    </div>
                {/each}
            </div>
        </nav>
        <div class="actions">
            <button class="icon-btn sidebar-toggle" aria-label="Sidebar" aria-expanded={sideOpen} aria-controls="sidebar"
                title={sideOpen ? "Hide panel (Ctrl+B)" : "Show panel (Ctrl+B)"} onclick={() => (sideOpen = !sideOpen)}>
                <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" aria-hidden="true">
                    <rect x="2.5" y="3.5" width="19" height="17" rx="3" />
                    <path d="M9 4v16" />
                    <path class="panel-fill" fill="currentColor" stroke="none" d="M9 4H6a3 3 0 0 0-3 3v10a3 3 0 0 0 3 3h3Z" />
                </svg>
            </button>
            <button class="icon-btn" title="More" onclick={moreMenu}><MoreHorizontal size={18} /></button>
            <button class="btn primary export" onclick={exportMenu} disabled={!!exporting} aria-busy={!!exporting}>
                {#if exporting}<LoaderCircle size={15} class="spin" /> Exporting…{:else}<Download size={15} /> Export <ChevronDown size={14} />{/if}
            </button>
            <WindowControls />
        </div>
    </header>

    <div class="body">
        <aside class="side" id="sidebar" inert={!sideOpen}>
            <div class="side-inner">
                <div class="side-card">
                <div class="side-head">
                    <!-- Labels for every tab need about 115px each; narrower, show icons. -->
                    <Tabs options={sideTabs} bind:value={side} compact={sideTabs.length * 115 > sideWidth - 24} />
                </div>
                <div class="side-body">
                    <div class="pane" class:shown={side === "chat"}>
                        <div class="chat-col" class:overview={chatList}>
                            <ThreadBar {action} {runStarted} {usage} projectId={meta.id} look={liveHere && !preview ? progress?.look : null} bind:chatList {threads} {threadId} {runningThread} unread={threadUnread} onselect={onthread} onnew={onnewthread} ondelete={ondeletethread} />
                            {#if !chatList}
                                <Chat {meta} {timeline} running={liveHere} {info} {onsend} {onstop}
                                    recent={threads.filter((t) => t.messages > 0 && t.id !== threadId).length} onrecent={() => (chatList = true)}
                                    bind:draft bind:focus={chatFocus} />
                            {/if}
                        </div>
                    </div>
                    <div class="pane" class:shown={side === "history"}>
                        <History
                            projectId={meta.id}
                            tick={versionsTick}
                            selected={preview}
                            theme={themeOf(meta)}
                            chats={threads}
                            onpreview={(v, mode = "version") => {
                                preview = v;
                                compare = mode;
                                tab = "model";
                            }}
                            onopenchat={openChatAt}
                        />
                    </div>
                    <div class="pane" class:shown={side === "properties"}>
                        <Properties {onrename} bind:edges {meta} {oncanvas} {ontheme} {modelVersion} />
                    </div>
                </div>
                </div>
                <!-- The composer floats as its own card under the panel. -->
                <div class="composer-slot" inert={chatList || side !== "chat"}>
                    <div class="composer-card">
                        <Composer
                            bind:text={design.text} bind:images={design.images} bind:files={design.files}
                            floating
                            {onstop}
                            running={liveHere}
                            busyElsewhere={busyTitle}
                            onshowbusy={() => ((chatList = false), (side = "chat"), (sideOpen = true), onthread(runningThread))}
                            {context}
                            bind:draft
                            projectId={meta.id}
                            onsend={(...args) => ((chatList = false), (side = "chat"), onsend(...args))}
                            placeholder={!timeline.length ? (threads.length > 1 ? "Start a new conversation about this design…" : "Describe a part or paste a link…") : "Ask for changes or paste a link…"}
                        />
                    </div>
                </div>
            </div>
        </aside>
        <!-- Always shown, also with the panel hidden: dragging it out reopens the panel. -->
        <div class="divider" role="separator" aria-orientation="vertical" aria-controls="sidebar" title="Drag to resize" onpointerdown={drag}></div>

        <main class="stage" style="view-transition-name: design-hero">
            <Panel
                {askPanda}
                {edges}
                projectId={meta.id}
                canvas={meta.canvas}
                theme={themeOf(meta)}
                bind:tab
                {modelVersion}
                {filesVersion}
                {running}
                {progress}
                live={liveHere}
                {preview}
                bind:compare
                onrestore={restore}
                {notify}
            />
        </main>
    </div>
</div>

{#if menu}
    <Menu {...menu} align="right" onclose={() => (menu = null)} />
{/if}

<style>
    .editor {
        --gap: 16px;
        --inset: 12px;
        /* Between the side panel and the stage. */
        --split: 10px;
        height: 100%;
        display: flex;
        flex-direction: column;
        background: var(--bg-1);
    }
    header {
        height: 60px;
        flex: none;
        display: flex;
        align-items: center;
        gap: var(--gap);
        padding: 0 14px 0 var(--inset);
    }
    nav {
        display: flex;
        align-items: center;
        gap: 8px;
        min-width: 0;
        flex: 0 1 auto;
    }
    :global(.mac-lights) nav { padding-left: calc(var(--lights) - var(--inset)); }
    .strip {
        display: flex;
        gap: 4px;
        overflow-x: auto;
        scrollbar-width: none;
        app-region: no-drag;
        padding: 3px;
    }
    .design-tab {
        display: flex;
        align-items: center;
        flex: none;
        max-width: 280px;
        height: 38px;
        border: 1px solid transparent;
        border-radius: 12px;
        padding-right: 6px;
        color: var(--muted);
        position: relative;
    }
    .design-tab:hover, .close:hover { background: var(--bg-2); color: var(--text); }
    /* A hovered inactive tab is already --bg-2, so its close button needs a step darker. */
    .design-tab:not(.active) .close:hover { background: var(--bg-3); }
    /* Dividers sit in the gap between two inactive tabs, and hide next to the open or a hovered tab. */
    .design-tab + .design-tab::before {
        content: "";
        position: absolute;
        left: -3px;
        top: 50%;
        width: 1px;
        height: 18px;
        transform: translate(-50%, -50%);
        background: var(--line-2);
        pointer-events: none;
    }
    .design-tab.active::before,
    .design-tab.active + .design-tab::before,
    .design-tab:hover::before,
    .design-tab:hover + .design-tab::before { display: none; }
    .select {
        display: flex;
        align-items: center;
        gap: 7px;
        padding: 0 3px 0 10px;
        height: 100%;
        min-width: 0;
    }
    .favicon {
        flex: none;
        display: grid;
        place-items: center;
        width: 22px;
        height: 22px;
    }
    /* A fixed size: a percentage height in this grid cell resolves against a row
       sized by the image itself, so a tall thumbnail spilled out of the tab. */
    .favicon img {
        display: block;
        width: 22px;
        height: 22px;
        object-fit: contain;
    }
    .tab-title {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        font-size: 13.5px;
        font-weight: 560;
    }
    .close {
        display: grid;
        place-items: center;
        flex: none;
        width: 24px;
        height: 24px;
        border-radius: 7px;
    }
    .collapsed .side { width: 0; }
    .side, .side-inner {
        width: var(--side-width);
    }
    .sidebar-toggle .panel-fill {
        opacity: 0;
        transition: opacity 0.18s var(--ease);
    }
    .sidebar-toggle[aria-expanded="true"] .panel-fill {
        opacity: 1;
    }
    /* The side panel's colour, so it reads as part of the panel below. */
    .add { flex: none; width: 38px; height: 38px; }
    .add, .design-tab.active {
        background: var(--bg);
        border: 1px solid var(--line);
        box-shadow: var(--shadow-sm);
        color: var(--text);
    }
    .actions {
        flex: none;
        margin-left: auto;
        display: flex;
        align-items: center;
        gap: 4px;
    }
    .actions .btn {
        margin-left: 6px;
    }
    .body {
        flex: 1;
        min-height: 0;
        display: flex;
        padding: 0 var(--inset) 12px;
    }
    .side {
        flex: none;
        overflow: hidden;
        display: flex;
        justify-content: flex-end;
    }
    .side {
        transition: width 0.28s var(--ease);
    }
    @media (prefers-reduced-motion: reduce) {
        .side, .divider { transition: none; }
    }
    :global(.app.dragging) .side,
    :global(.app.dragging) .divider {
        transition: none;
    }
    .side-inner {
        anchor-name: --chat-panel;
        flex: none;
        height: 100%;
        display: flex;
        flex-direction: column;
        overflow: clip;
    }
    .side-card {
        flex: 1;
        min-height: 0;
        display: flex;
        flex-direction: column;
        border-radius: 20px;
        background: var(--bg);
        border: 1px solid var(--line);
        overflow: hidden;
    }
    .side-head {
        height: 56px;
        flex: none;
        display: flex;
        align-items: center;
        padding: 0 12px;
        border-bottom: 1px solid var(--line);
    }
    .side-body {
        flex: 1;
        min-height: 0;
        position: relative;
    }
    .pane {
        position: absolute;
        inset: 0;
        display: flex;
        flex-direction: column;
        visibility: hidden;
        opacity: 0;
        transform: translateY(6px);
        transition:
            opacity 0.22s var(--ease),
            transform 0.3s var(--ease),
            visibility 0s 0.22s;
    }
    .pane > :global(*) {
        flex: 1;
        min-height: 0;
    }
    /* Collapse the space below the panel while the intact composer slides offscreen. */
    .composer-slot {
        flex: none;
        display: grid;
        grid-template-rows: 1fr;
        transition: grid-template-rows .24s var(--ease), opacity .17s ease-out .04s;
    }
    .composer-card { min-height: 0; min-width: 0; }
    .composer-card > :global(.composer) { margin-top: 6px; }
    .composer-slot[inert] {
        grid-template-rows: 0fr;
        opacity: 0;
        visibility: hidden;
        transition: grid-template-rows .24s var(--ease), opacity .14s ease-in, visibility 0s .24s;
    }
    @media (prefers-reduced-motion: reduce) {
        .composer-slot, .composer-slot[inert] { transition: none; }
    }
    .side-body { overflow: clip; }
    .chat-col.overview { animation: show-list .22s var(--ease); }
    @keyframes show-list { from { opacity: 0; transform: translateX(-12px); } }
    @keyframes show-chat { from { opacity: 0; transform: translateX(12px); } }
    .chat-col {
        animation: show-chat .22s var(--ease);
        display: flex;
        flex-direction: column;
    }
    .pane.shown {
        visibility: visible;
        opacity: 1;
        transform: none;
        transition:
            opacity 0.22s var(--ease),
            transform 0.3s var(--ease),
            visibility 0s;
    }
    .divider {
        width: var(--split);
        flex: none;
        cursor: col-resize;
        position: relative;
        z-index: 1;
        transition: width 0.28s var(--ease);
    }
    /* The gap is narrow, so the grab area reaches a few pixels over each card's edge. */
    .divider::before {
        content: "";
        position: absolute;
        inset: 0 -4px;
    }
    /* With the panel hidden the divider takes no room, so the model sits as close to the
       left edge as to the right; it stays grabbable in the window's edge inset. */
    .collapsed .divider {
        width: 0;
    }
    .collapsed .divider::before {
        content: "";
        position: absolute;
        inset: 0 0 0 calc(-1 * var(--inset));
    }
    .collapsed .divider::after {
        left: calc(var(--inset) / -2 - 2px);
    }
    .divider::after {
        content: "";
        position: absolute;
        top: 50%;
        left: calc(50% - 2px);
        width: 4px;
        height: 40px;
        margin-top: -20px;
        border-radius: 4px;
        background: color-mix(in srgb, var(--muted) 55%, transparent);
        /* Hidden until the pointer is in the gap, so it reads as resizable without cluttering the layout. */
        opacity: 0;
        transition:
            opacity 0.2s,
            height 0.2s var(--ease),
            margin 0.2s var(--ease);
    }
    .divider:hover::after,
    :global(.app.dragging) .divider::after {
        opacity: 1;
        height: 64px;
        margin-top: -32px;
        background: var(--muted);
    }
    .stage {
        flex: 1;
        min-width: 0;
        position: relative;
        display: flex;
        border-radius: 20px;
        background: var(--bg);
        border: 1px solid var(--line);
        overflow: hidden;
        box-shadow: var(--shadow-sm);
    }
</style>
