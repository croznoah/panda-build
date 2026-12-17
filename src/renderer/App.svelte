<script>
    import { onMount, tick } from "svelte";
    import { agentView } from "./lib/activity.js";
    import Drive from "./lib/Drive.svelte";
    import Editor from "./lib/Editor.svelte";
    import Settings from "./lib/Settings.svelte";
    import Lightbox from "./lib/Lightbox.svelte";
    import Menu from "./lib/Menu.svelte";
    import { FolderOpen, Undo2, Redo2, Scissors, Copy, ClipboardPaste, TextSelect } from "@lucide/svelte";
    import { startRenderService, makeThumb } from "./lib/render-service.js";
    import { ui, transition, clearPicks } from "./lib/ui.svelte.js";

    let tutorial = $state(false);
    function dismissTutorial() {
        localStorage.setItem("tutorialSeen", "1");
        tutorial = false;
    }

    let info = $state(null);
    let projects = $state([]);
    let tabs = $state([]);
    let activeTab = $state(null);
    let currentId = $derived(activeTab?.id ?? null);
    let nextKey = 0;
    let navigation = 0;
    const projectsById = $derived(Object.fromEntries(projects.map(p => [p.id, p])));
    let heroId = $state(null); // the card that morphs into the editor
    let meta = $state(null);
    let timeline = $state([]);
    // Chats of the open design. running maps a design to the chat its agent works in.
    let threads = $state([]);
    let threadId = $state(null);
    let chatList = $state(false);
    let threadUnread = $state({});
    let context = $state(null);
    let running = $state({});
    let usage = $state(null);
    let runStarted = $state(null); // when the open design's current run began
    let modelVersion = $state(0);
    let filesVersion = $state(0);
    let toast = $state(null);
    let draft = $state(null);
    let views = $state({});
    let progress = $state(null); // the open design's stage, plan, builds and latest image
    let editMenu = $state(null); // right-click menu for text fields and selected text
    let toastTimer;

    // Built from what Electron reports about the field or selection under the pointer.
    const MOD = window.panda.window.platform === "darwin" ? "⌘" : "Ctrl+";
    function showEditMenu({ x, y, editable, flags, misspelled, suggestions }) {
        const run = (action, word) => () => window.panda.edit(action, word);
        const items = [];
        if (misspelled) {
            for (const word of suggestions) items.push({ label: word, onclick: run("replace", word) });
            if (!suggestions.length) items.push({ label: "No spelling suggestions", disabled: true, onclick: () => {} });
            items.push("-");
        }
        if (editable) items.push(
            { label: "Undo", icon: Undo2, shortcut: MOD + "Z", disabled: !flags.canUndo, onclick: run("undo") },
            { label: "Redo", icon: Redo2, shortcut: MOD + "Shift+Z", disabled: !flags.canRedo, onclick: run("redo") },
            "-",
            { label: "Cut", icon: Scissors, shortcut: MOD + "X", disabled: !flags.canCut, onclick: run("cut") },
        );
        items.push({ label: "Copy", icon: Copy, shortcut: MOD + "C", disabled: !flags.canCopy, onclick: run("copy") });
        if (editable) items.push(
            { label: "Paste", icon: ClipboardPaste, shortcut: MOD + "V", disabled: !flags.canPaste, onclick: run("paste") },
            "-",
            { label: "Select all", icon: TextSelect, shortcut: MOD + "A", disabled: !flags.canSelectAll, onclick: run("selectAll") },
        );
        editMenu = { x, y, items };
    }

    // notify(text) or notify(text, [{ label, run }]): toasts with actions stay longer
    // and don't vanish while the pointer is over them.
    const notify = (text, actions = []) => {
        toast = { text, actions, id: Date.now() };
        armToast();
    };
    function armToast() {
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => (toast = null), toast?.actions?.length ? 9000 : 4200);
    }

    async function refreshProjects() {
        projects = await window.panda.projects.list();
        const r = {};
        for (const p of projects) if (p.running) r[p.id] = p.runningThread || true;
        running = r;
        refreshThumbs();
    }

    // Draw missing or stale Drive thumbnails, one at a time. Bump THUMB_STYLE
    // when the thumbnail renderer changes so existing ones are redrawn once.
    const THUMB_STYLE = 3;
    const thumbStyle = (id) => Number(localStorage.getItem("thumbStyle:" + id)) || 1;
    let thumbing = false;
    let refreshPending = false;
    async function refreshThumbs() {
        if (thumbing) {
            refreshPending = true;
            return;
        }
        refreshPending = false;
        thumbing = true;
        try {
            for (const p of projects) {
                if (!p.modelAt || running[p.id]) continue;
                if (p.thumbAt >= p.modelAt && thumbStyle(p.id) >= THUMB_STYLE) continue;
                const { modelAt, theme } = p;
                const data = await makeThumb(p.id, theme).catch(() => null);
                localStorage.setItem("thumbStyle:" + p.id, THUMB_STYLE);
                const card = projects.find((x) => x.id === p.id);
                if (card && card.modelAt === modelAt && card.theme === theme) Object.assign(card, data ? { thumb: data, thumbAt: Date.now() } : { thumbAt: p.modelAt });
            }
        } finally {
            thumbing = false;
            if (refreshPending) refreshThumbs();
        }
    }

    function applyDesign(id, data) {
        meta = data.meta;
        timeline = data.timeline;
        threads = data.threads;
        threadId = data.threadId;
        context = data.context;
        threadUnread = {};
        usage = null;
        runStarted = data.runStarted || null;
        progress = data.progress || null;
        if (data.running) running = { ...running, [id]: data.running };
        modelVersion++;
        filesVersion++;
    }

    // A design has at most one tab: opening it again goes back to that tab, draft and all.
    function open(id) {
        if (!id) return activate(null);
        return activate(tabs.find((t) => t.id === id) ?? { key: ++nextKey, id, side: "chat", panel: "model", text: "", images: [], files: [] });
    }

    async function activate(target, closing = null) {
        const request = ++navigation;
        if (target === activeTab) return;
        const home = !target || !activeTab;
        let data;
        if (target) {
            try {
                data = await window.panda.projects.open(target.id);
            } catch (error) {
                if (request === navigation) notify(error.message);
                return;
            }
        }
        if (request !== navigation) return;
        if (home) heroId = target?.id ?? currentId;
        const update = async () => {
            if (request !== navigation) return;
            if (closing) tabs = tabs.filter(t => t !== closing);
            if (target) {
                // Two openings of one design can race here; the second reuses the first's tab.
                const existing = tabs.find((t) => t.id === target.id);
                if (!existing) tabs.push(target);
                activeTab = existing ?? tabs.find((t) => t.key === target.key);
                applyDesign(target.id, data);
            } else {
                activeTab = null;
                meta = null;
                timeline = [];
                threads = [];
                threadId = null;
            }
            chatList = false;
            await tick();
        };
        if (home) await transition(update);
        else await update();
        if (request === navigation) heroId = null;
        if (!target) refreshProjects();
    }

    function closeTab(tab) {
        if (tab !== activeTab) {
            navigation++;
            tabs = tabs.filter(t => t !== tab);
            return;
        }
        const index = tabs.indexOf(tab);
        activate(tabs[index + 1] ?? tabs[index - 1] ?? null, tab);
    }

    // ---- Chats within the open design
    async function openThread(tid) {
        const origin = activeTab;
        if (!currentId || !tid) return;
        if (tid === threadId) {
            delete threadUnread[tid];
            return;
        }
        const data = await window.panda.threads.open(currentId, tid);
        if (origin !== activeTab) return;
        threadId = data.thread.id;
        timeline = data.timeline;
        threads = data.threads;
        context = data.context;
        delete threadUnread[tid];
    }
    async function newThread() {
        const origin = activeTab;
        if (!currentId) return;
        const data = await window.panda.threads.create(currentId);
        if (origin !== activeTab) return;
        threads = data.threads;
        if (data.thread.id !== threadId) {
            const opened = await window.panda.threads.open(currentId, data.thread.id);
            if (origin !== activeTab) return;
            threadId = opened.thread.id;
            timeline = opened.timeline;
            context = opened.context;
        }
        requestAnimationFrame(() => document.querySelector(".composer.floating textarea")?.focus());
    }
    async function deleteThread(tid) {
        const origin = activeTab;
        const r = await window.panda.threads.remove(currentId, tid);
        if (origin !== activeTab) return;
        if (r?.error) return notify(r.error);
        if (r?.cancelled) return;
        threads = r.threads;
        delete threadUnread[tid];
        if (tid === threadId) {
            threadId = null;
            await openThread(r.threadId);
        }
        notify("Chat deleted.");
    }

    async function create(title, theme) {
        const p = await window.panda.projects.create();
        if (title) await window.panda.projects.rename(p.id, title);
        if (theme) await window.panda.projects.theme(p.id, theme);
        await refreshProjects();
        await open(p.id);
        return p.id;
    }

    async function send(text, images, projectId = currentId, files = []) {
        let id = projectId;
        if (!id) id = await create();
        // Plain values only: Svelte state proxies cannot cross IPC.
        const selections = ui.picks.projectId === id
            ? ui.picks.items.map((p) => ({ label: p.label, partLabel: p.partLabel || "", description: p.description, point: p.point ? [...p.point] : null, thumb: p.thumb || null, color: p.color || null }))
            : [];
        const attachments = Array.from(files || [], (f) => ({ name: String(f.name), bytes: f.bytes }));
        const thread = id === currentId ? threadId : null;
        const r = await window.panda.agent.send({ projectId: id, threadId: thread, text: String(text), images: Array.from(images || [], String), selections, files: attachments });
        if (r?.error) {
            notify(r.error);
            if (/API key/.test(r.error)) ui.settings = true;
            return false;
        }
        if (selections.length) clearPicks();
        ui.picking = false;
        return true;
    }

    function onAgent(e) {
        const here = e.projectId === currentId;
        const inView = here && e.threadId === threadId;
        if (e.kind === "running") {
            delete views[e.projectId];
            if (here) {
                usage = null;
                runStarted = e.running ? e.started || Date.now() : null;
            }
            running = { ...running, [e.projectId]: e.running ? e.threadId || true : false };
            if (!e.running) {
                // A chat that finished out of view gets a dot in the chat list.
                if (here && (!inView || chatList)) threadUnread = { ...threadUnread, [e.threadId]: true };
                if (here) window.panda.threads.list(e.projectId).then((list) => e.projectId === currentId && (threads = list));
                refreshProjects().then(() => {
                    const p = projects.find((x) => x.id === e.projectId);
                    if (p && e.projectId === currentId) meta = { ...meta, cost: p.cost, title: p.title };
                });
            }
            return;
        }
        if (e.kind === "thread") {
            if (here) threads = threads.map((t) => (t.id === e.thread.id ? { ...t, ...e.thread, messages: Math.max(t.messages || 0, e.thread.messages || 0) } : t));
            return;
        }
        if (e.kind === "context") {
            if (inView) context = e.context;
            return;
        }
        if (e.kind === "meta") {
            const p = projects.find((x) => x.id === e.projectId);
            if (p) Object.assign(p, e.meta);
            if (e.projectId === currentId) meta = { ...meta, ...e.meta, path: meta?.path };
            return;
        }
        // Track the destination even while paused or viewing another project.
        if (e.kind === "item" && e.item.kind === "tool") {
            const view = agentView(e.item);
            if (view) views[e.projectId] = { ...view, id: e.item.id };
        }
        if (e.kind === "usage" && here) usage = { ...e.totals, seconds: e.seconds };
        if (!inView) return;
        if (e.kind === "item") {
            timeline.push(e.item);
            // A new message in this chat moves it to the top of the switcher.
            if (e.item.kind === "user") threads = threads.map((t) => (t.id === threadId ? { ...t, messages: (t.messages || 0) + 1, updated: Date.now() } : t));
        }
        else if (e.kind === "update") {
            const item = timeline.findLast((i) => i.id === e.id);
            if (item) Object.assign(item, e.patch);
        } else if (e.kind === "delta") {
            const item = timeline.findLast((i) => i.id === e.id);
            if (item) item.text += e.delta;
        } else if (e.kind === "remove") {
            const i = timeline.findLastIndex((x) => x.id === e.id);
            if (i >= 0) timeline.splice(i, 1);
        }
    }

    async function changed(removedId) {
        await refreshProjects();
        if (removedId) tabs = tabs.filter(t => t.id !== removedId);
        else if (currentId) meta = { ...meta, ...projects.find((p) => p.id === currentId), path: meta?.path };
    }

    onMount(() => {
        window.panda.info().then((i) => {
            info = i;
            ui.efforts = i.efforts || [];
            ui.effort = i.effort || "medium";
            ui.models = i.models || [];
            ui.model = i.model || "";
        });
        refreshProjects().then(() => {
            if (localStorage.getItem("tutorialSeen")) return;
            if (projects.length) localStorage.setItem("tutorialSeen", "1");
            else if (!activeTab && !ui.settings) tutorial = true;
        });
        const offs = [
            startRenderService(),
            window.panda.on.agent(onAgent),
            window.panda.on.model((e) => {
                if (e.projectId === currentId) modelVersion++;
                const project = projectsById[e.projectId];
                if (project && project.modelAt !== e.version) {
                    project.modelAt = e.version;
                    if (!e.parts.length) project.thumb = null;
                    else refreshThumbs();
                }
            }),
            window.panda.on.files((e) => {
                if (e.projectId === currentId) filesVersion++;
            }),
            window.panda.on.progress((e) => {
                if (e.projectId === currentId) progress = e.progress;
            }),
            // The CAD runtime finished installing: the sandbox is usable now.
            window.panda.on.runtime((e) => {
                if (e.done) window.panda.info().then((i) => (info = i));
            }),
            window.panda.on.editMenu(showEditMenu),
        ];
        const keys = (ev) => {
            if (ui.settings || tutorial) return;
            const mod = ev.ctrlKey || ev.metaKey;
            if (mod && ev.key === "n") {
                ev.preventDefault();
                create();
            }
            if (mod && ev.key === ",") {
                ev.preventDefault();
                ui.settings = true;
            }
        };
        addEventListener("keydown", keys);
        return () => {
            offs.forEach((off) => off());
            removeEventListener("keydown", keys);
        };
    });
</script>

<div class="app" class:dragging={ui.dragging}>
    {#each activeTab ? [activeTab] : [] as design (design.key)}
        <Editor
            {tabs}
            {design}
            {projectsById}
            runningById={running}
            bind:side={design.side}
            bind:tab={design.panel}
            onactivate={activate}
            onclose={closeTab}
            {meta}
            {timeline}
            {info}
            {usage}
            {runStarted}
            {modelVersion}
            {filesVersion}
            view={views[currentId]}
            {progress}
            {notify}
            running={!!running[currentId]}
            {threads}
            {threadId}
            runningThread={typeof running[currentId] === "string" ? running[currentId] : null}
            {threadUnread}
            bind:chatList
            {context}
            onthread={openThread}
            onnewthread={newThread}
            ondeletethread={deleteThread}
            bind:draft
            onhome={() => open(null)}
            onsend={(text, images, files) => send(text, images, currentId, files)}
            onstop={() => window.panda.agent.stop(currentId)}
            onrename={async (title) => {
                await window.panda.projects.rename(design.id, title);
                if (currentId === design.id) meta = { ...meta, title };
                refreshProjects();
            }}
            oncopy={async (versionId) => {
                const p = await window.panda.projects.copy(currentId, versionId);
                await refreshProjects();
                notify(`Saved a copy as “${p.title}”.`);
            }}
            onrestored={async () => {
                const tid = threadId;
                const data = await window.panda.projects.open(design.id);
                if (activeTab !== design) return;
                applyDesign(design.id, data);
                if (tid && tid !== threadId) await openThread(tid);
            }}
            ontheme={async (theme) => {
                if (currentId === design.id) meta = { ...meta, theme };
                await window.panda.projects.theme(design.id, theme);
                const project = projectsById[design.id];
                if (project) {
                    project.theme = theme;
                    project.thumbAt = 0;
                    refreshThumbs();
                }
            }}
            oncanvas={async (canvas) => {
                const next = await window.panda.projects.canvas(design.id, $state.snapshot(canvas));
                if (currentId === design.id) meta = { ...meta, canvas: next };
            }}
        />
    {:else}
        <Drive
            ontutorial={() => (tutorial = true)}
            openIds={new Set(tabs.map(tab => tab.id))}
            {projects}
            {running}
            {info}
            {heroId}
            onopen={open}
            oncreate={async (text, images, theme) => {
                const id = await create(undefined, theme);
                await send(text, images, id);
            }}
            onimport={async (files) => {
                const r = await window.panda.projects.import(files.map((f) => ({ name: String(f.name), bytes: f.bytes })));
                if (r?.error) return notify(r.error);
                await refreshProjects();
                await open(r.id);
                if (r.skipped?.length) notify(`Imported ${r.parts} part${r.parts === 1 ? "" : "s"}. Skipped ${r.skipped.join("; ")}`);
            }}
            onnew={() => create()}
            onchanged={changed}
            {notify}
        />
    {/each}
</div>

{#if tutorial && info}
    {#await import("./lib/Tutorial.svelte") then module}
        <module.default {info} onclose={dismissTutorial} onsaved={() => {
            info.hasKey = true;
            notify("Key saved in Settings");
        }} />
    {:catch}
        <button class="toast" onclick={dismissTutorial}>Couldn’t load the tour. Dismiss</button>
    {/await}
{/if}
{#if ui.settings}
    <Settings
        {info}
        onclose={() => (ui.settings = false)}
        onsaved={() => window.panda.info().then((i) => (info = i))}
    />
{/if}
{#if editMenu}
    {#key editMenu}
        <Menu {...editMenu} onclose={() => (editMenu = null)} />
    {/key}
{/if}
{#if ui.lightbox}
    <Lightbox src={ui.lightbox} onclose={() => (ui.lightbox = null)} />
{/if}
{#if toast}
    {#key toast.id}
        <div class="toast" class:actions={toast.actions?.length} role="status" onpointerenter={() => clearTimeout(toastTimer)} onpointerleave={armToast}>
            <span>{toast.text}</span>
            {#each toast.actions || [] as a}
                <button class:link={a.link} onclick={() => { a.run(); toast = null; }}>
                    {#if a.link}<FolderOpen size={14} strokeWidth={2.2} />{/if}{a.label}
                </button>
            {/each}
        </div>
    {/key}
{/if}

<style>
    .app {
        height: 100%;
    }
    .app.dragging {
        cursor: col-resize;
    }
    .toast {
        position: fixed;
        left: 50%;
        bottom: 28px;
        transform: translateX(-50%);
        background: var(--accent);
        color: var(--on-accent);
        padding: 11px 20px;
        border-radius: 999px;
        box-shadow: var(--shadow-lg);
        font-size: 13.5px;
        font-weight: 540;
        z-index: 90;
        max-width: min(640px, 90vw);
        animation: toast 0.45s var(--spring);
    }
    .toast.actions {
        display: flex;
        align-items: center;
        gap: 6px;
        padding: 6px 6px 6px 20px;
    }
    .toast span {
        margin-right: 6px;
    }
    .toast button {
        height: 30px;
        padding: 0 14px;
        font: inherit;
        font-size: 13px;
        font-weight: 600;
        color: inherit;
        white-space: nowrap;
        background: color-mix(in srgb, currentColor 16%, transparent);
        border: 0;
        border-radius: 999px;
        cursor: pointer;
    }
    .toast button:hover {
        background: color-mix(in srgb, currentColor 26%, transparent);
    }
    /* "Show in folder": a link, so the file's place in the design folder reads as the point. */
    .toast button.link {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        padding: 0 8px;
        background: none;
        text-decoration: underline;
        text-decoration-color: color-mix(in srgb, currentColor 45%, transparent);
        text-underline-offset: 3px;
    }
    .toast button.link:hover {
        background: none;
        text-decoration-color: currentColor;
    }
    @keyframes toast {
        from {
            opacity: 0;
            transform: translate(-50%, 16px) scale(0.96);
        }
    }
</style>
