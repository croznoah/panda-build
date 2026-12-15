<script>
    import { Box, Globe, SquareTerminal, Folder, Eye, RotateCcw, X, SlidersHorizontal, Activity } from "@lucide/svelte";
    import { onMount, untrack } from "svelte";
    import Simulation from "./Simulation.svelte";
    import ModelView from "./ModelView.svelte";
    import BrowserPanel from "./BrowserPanel.svelte";
    import TerminalPanel from "./TerminalPanel.svelte";
    import FilesPanel from "./FilesPanel.svelte";
    import ParamsPanel from "./ParamsPanel.svelte";
    import Tabs from "./Tabs.svelte";
    import { ui } from "./ui.svelte.js";

    let { askPanda, projectId, canvas, theme, edges, tab = $bindable(), modelVersion, filesVersion, running, notify, preview, onexitpreview, onrestore } = $props();
    let width = $state(900);
    let simulationOpened = $state(false);
    $effect(() => {
        if (tab === "simulation") {
            if (preview) tab = "model";
            else simulationOpened = true;
        }
    });
    let activity = $state({});
    onMount(() => window.panda.on.simulation((event) => {
        if (event.projectId === projectId && tab !== "simulation") activity.simulation = true;
    }));

    // The Parameters tab appears once model.py has named numeric constants,
    // and hides while an old version is previewed.
    let params = $state([]);
    let computed = $state([]);
    let requirements = $state([]);
    let paramSeq = 0;
    $effect(() => {
        projectId;
        modelVersion;
        filesVersion;
        running;
        const mine = ++paramSeq;
        Promise.all([window.panda.params.get(projectId), window.panda.params.derived(projectId), window.panda.requirements(projectId)]).then(([list, d, reqs]) => {
            if (mine !== paramSeq) return;
            params = list || [];
            computed = d || [];
            requirements = reqs || [];
        });
    });
    const showParams = $derived(params.length > 0 && !preview);
    $effect(() => {
        if (tab === "params" && !showParams) untrack(() => (tab = "model"));
    });

    // Selecting on the model needs the model in view; leaving it stops selecting.
    $effect(() => {
        if (ui.picking) untrack(() => tab !== "model" && (tab = "model"));
    });
    $effect(() => {
        if (tab !== "model") untrack(() => ui.picking && (ui.picking = false));
    });

    // A dot on tabs that changed while hidden.
    let lastModel = untrack(() => modelVersion);
    $effect(() => {
        if (modelVersion !== lastModel && tab !== "model") activity.model = true;
        lastModel = modelVersion;
    });
    $effect(() => {
        activity[tab] = false;
    });

    const tabs = $derived([
        { id: "model", label: "Model", icon: Box, badge: activity.model && tab !== "model" },
        ...(showParams ? [{ id: "params", label: "Parameters", icon: SlidersHorizontal }] : []),
        ...(!preview ? [{ id: "simulation", label: "Simulation", icon: Activity, badge: activity.simulation && tab !== "simulation" }] : []),
        { id: "browser", label: "Browser", icon: Globe },
        { id: "terminal", label: "Terminal", icon: SquareTerminal },
        { id: "files", label: "Files", icon: Folder },
    ]);
    const clock = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
</script>

<section class="panel">
    <div class="bar" bind:clientWidth={width}>
        <Tabs compact={width < tabs.length * 122 + (running ? 150 : 0)} options={tabs} bind:value={tab} />
        {#if running}<span class="follow">Following the agent</span>{/if}
    </div>
    {#if preview}
        <div class="preview">
            <Eye size={15} />
            <span>Previewing the version from <strong>{clock.format(preview.createdAt)}</strong></span>
            <button class="btn primary" disabled={running} onclick={() => onrestore(preview)}><RotateCcw size={13} /> Restore</button>
            <button class="btn ghost" onclick={onexitpreview}><X size={13} /> Back to current</button>
        </div>
    {/if}
    <div class="body">
        <div class="pane" class:shown={tab === "model"}>
            <ModelView {edges} {projectId} {canvas} {theme} version={modelVersion} active={tab === "model"} root={preview ? `.panda/versions/${preview.id}/files/` : ""} />
        </div>
        {#if showParams}
            <div class="pane" class:shown={tab === "params"}>
                <ParamsPanel {projectId} {params} {computed} {requirements} {running} {notify} onchanged={(list) => (params = list)} />
            </div>
        {/if}
        {#if simulationOpened && !preview}
            <div class="pane" class:shown={tab === "simulation"}>
                {#key projectId}
                    <Simulation {projectId} {modelVersion} {theme} {askPanda} {running} active={tab === "simulation"} />
                {/key}
            </div>
        {/if}
        <div class="pane" class:shown={tab === "browser"}><BrowserPanel active={tab === "browser"} /></div>
        <div class="pane" class:shown={tab === "terminal"}>{#key projectId}<TerminalPanel {projectId} active={tab === "terminal"} />{/key}</div>
        <div class="pane" class:shown={tab === "files"}><FilesPanel {projectId} version={filesVersion} active={tab === "files"} /></div>
    </div>
</section>

<style>
    .panel {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
    }
    .bar {
        height: 56px;
        flex: none;
        display: flex;
        align-items: center;
        gap: 12px;
        padding: 0 12px;
        border-bottom: 1px solid var(--line);
    }
    .follow {
        margin-left: auto;
        font-size: 12px;
        color: var(--muted);
        animation: fade 0.3s;
    }
    .preview {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 8px 10px 8px 16px;
        background: var(--bg-2);
        border-bottom: 1px solid var(--line);
        font-size: 13px;
        animation: slide 0.35s var(--ease);
    }
    .preview span {
        flex: 1;
    }
    .preview strong {
        font-weight: 650;
    }
    .preview .btn {
        height: 30px;
        padding: 0 13px;
        font-size: 12.5px;
    }
    @keyframes slide {
        from {
            opacity: 0;
            transform: translateY(-8px);
        }
    }
    .body {
        flex: 1;
        position: relative;
        min-height: 0;
    }
    .pane {
        position: absolute;
        inset: 0;
        display: flex;
        flex-direction: column;
        visibility: hidden;
        pointer-events: none;
        opacity: 0;
        transition:
            opacity 0.22s var(--ease),
            visibility 0s 0.22s;
    }
    .pane.shown {
        visibility: visible;
        pointer-events: auto;
        opacity: 1;
        transition:
            opacity 0.22s var(--ease),
            visibility 0s;
    }
</style>
