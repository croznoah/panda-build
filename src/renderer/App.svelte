<script>
    import { onMount, tick } from "svelte";
    import { agentView } from "./lib/activity.js";
    import Drive from "./lib/Drive.svelte";
    import Editor from "./lib/Editor.svelte";
    import Settings from "./lib/Settings.svelte";
    import Lightbox from "./lib/Lightbox.svelte";
    import { startRenderService, makeThumb } from "./lib/render-service.js";
    import { ui, transition, clearPicks } from "./lib/ui.svelte.js";

    let info = $state(null);
    let projects = $state([]);
    let currentId = $state(null);
    let heroId = $state(null); // the card that morphs into the editor
    let meta = $state(null);
    let timeline = $state([]);
    let running = $state({});
    let usage = $state(null);
    let modelVersion = $state(0);
    let filesVersion = $state(0);
    let toast = $state(null);
    let draft = $state(null);
    let autoFollow = $state(false);
    let views = $state({});
    let overrides = $state({});
    let toastTimer;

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
        for (const p of projects) if (p.running) r[p.id] = true;
        running = r;
        refreshThumbs();
    }

    // Draw missing or stale Drive thumbnails, one at a time. Bump THUMB_STYLE
    // when the thumbnail renderer changes so existing ones are redrawn once.
    const THUMB_STYLE = 3;
    const thumbStyle = (id) => Number(localStorage.getItem("thumbStyle:" + id)) || 1;
    let thumbing = false;
    async function refreshThumbs() {
        if (thumbing) return;
        thumbing = true;
        try {
            for (const p of projects) {
                if (!p.modelAt || running[p.id]) continue;
                if (p.thumbAt >= p.modelAt && thumbStyle(p.id) >= THUMB_STYLE) continue;
                const data = await makeThumb(p.id, p.theme).catch(() => null);
                localStorage.setItem("thumbStyle:" + p.id, THUMB_STYLE);
                const card = projects.find((x) => x.id === p.id);
                if (card) Object.assign(card, data ? { thumb: data, thumbAt: Date.now() } : { thumbAt: p.modelAt });
            }
        } finally {
            thumbing = false;
        }
    }

    async function load(id) {
        const data = await window.panda.projects.open(id);
        meta = data.meta;
        timeline = data.timeline;
        usage = null;
        if (data.running) running = { ...running, [id]: true };
        modelVersion++;
        filesVersion++;
    }

    async function open(id) {
        if (id === currentId) return;
        if (!id) {
            heroId = currentId;
            await transition(async () => {
                currentId = null;
                meta = null;
                timeline = [];
                await tick();
            });
            heroId = null;
            refreshProjects();
            return;
        }
        heroId = id;
        await load(id);
        await transition(async () => {
            currentId = id;
            await tick();
        });
        heroId = null;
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
        const r = await window.panda.agent.send({ projectId: id, text: String(text), images: Array.from(images || [], String), selections, files: attachments });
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
        if (e.kind === "running") {
            delete views[e.projectId];
            delete overrides[e.projectId];
            if (e.projectId === currentId) usage = null;
            running = { ...running, [e.projectId]: e.running };
            if (!e.running)
                refreshProjects().then(() => {
                    const p = projects.find((x) => x.id === e.projectId);
                    if (p && e.projectId === currentId) meta = { ...meta, cost: p.cost, title: p.title };
                });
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
        if (e.projectId !== currentId) return;
        if (e.kind === "item") timeline.push(e.item);
        else if (e.kind === "update") {
            const item = timeline.findLast((i) => i.id === e.id);
            if (item) Object.assign(item, e.patch);
        } else if (e.kind === "delta") {
            const item = timeline.findLast((i) => i.id === e.id);
            if (item) item.text += e.delta;
        } else if (e.kind === "remove") {
            const i = timeline.findLastIndex((x) => x.id === e.id);
            if (i >= 0) timeline.splice(i, 1);
        } else if (e.kind === "usage") usage = { ...e.totals, seconds: e.seconds };
    }

    async function changed(removedId) {
        await refreshProjects();
        if (removedId && removedId === currentId) open(null);
        else if (currentId) meta = { ...meta, ...projects.find((p) => p.id === currentId), path: meta?.path };
    }

    onMount(() => {
        window.panda.settings.get().then(s => autoFollow = s.followAgent);
        window.panda.info().then((i) => {
            info = i;
            ui.efforts = i.efforts || [];
            ui.effort = i.effort || "medium";
            ui.models = i.models || [];
            ui.model = i.model || "";
        });
        refreshProjects();
        const offs = [
            startRenderService(),
            window.panda.on.agent(onAgent),
            window.panda.on.model((e) => {
                if (e.projectId === currentId) modelVersion++;
            }),
            window.panda.on.files((e) => {
                if (e.projectId === currentId) filesVersion++;
            }),
            window.panda.on.capture(async (capture) => {
                // Shared from Chrome: attach to the open design, or start a new one.
                if (!currentId || running[currentId]) await create(capture.page?.title);
                draft = capture;
                notify("Page received from Chrome. Review it and press Enter to send.");
            }),
        ];
        const keys = (ev) => {
            if (ui.settings || ev.target.closest?.(".xterm")) return;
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
    {#if currentId && meta}
        <Editor
            {meta}
            {timeline}
            {info}
            {usage}
            {modelVersion}
            {filesVersion}
            view={views[currentId]}
            following={!!running[currentId] && (overrides[currentId] ?? autoFollow)}
            onfollow={(enabled) => overrides[currentId] = enabled}
            {notify}
            running={!!running[currentId]}
            bind:draft
            onhome={() => open(null)}
            onsend={(text, images, files) => send(text, images, currentId, files)}
            onstop={() => window.panda.agent.stop(currentId)}
            onrename={async (title) => {
                await window.panda.projects.rename(currentId, title);
                meta = { ...meta, title };
                refreshProjects();
            }}
            oncopy={async (versionId) => {
                const p = await window.panda.projects.copy(currentId, versionId);
                await refreshProjects();
                notify(`Saved a copy as “${p.title}”.`);
            }}
            onrestored={() => load(currentId)}
            ontheme={async (theme) => {
                meta = { ...meta, theme };
                await window.panda.projects.theme(currentId, theme);
            }}
            oncanvas={async (canvas) => {
                const next = await window.panda.projects.canvas(currentId, $state.snapshot(canvas));
                meta = { ...meta, canvas: next };
            }}
        />
    {:else}
        <Drive
            {projects}
            {running}
            {info}
            {heroId}
            onopen={open}
            oncreate={async (text, images, theme) => {
                const id = await create(undefined, theme);
                await send(text, images, id);
            }}
            onnew={() => create()}
            onchanged={changed}
            {notify}
        />
    {/if}
</div>

{#if ui.settings}
    <Settings
        {info}
        onclose={() => (ui.settings = false)}
        onsaved={(enabled) => {
            if (enabled !== autoFollow) overrides = {};
            autoFollow = enabled;
            window.panda.info().then(i => info = i);
        }}
    />
{/if}
{#if ui.lightbox}
    <Lightbox src={ui.lightbox} onclose={() => (ui.lightbox = null)} />
{/if}
{#if toast}
    {#key toast.id}
        <div class="toast" class:actions={toast.actions?.length} role="status" onpointerenter={() => clearTimeout(toastTimer)} onpointerleave={armToast}>
            <span>{toast.text}</span>
            {#each toast.actions || [] as a}
                <button onclick={() => { a.run(); toast = null; }}>{a.label}</button>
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
    @keyframes toast {
        from {
            opacity: 0;
            transform: translate(-50%, 16px) scale(0.96);
        }
    }
</style>
