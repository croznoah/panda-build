<script>
    import { hardwareRows } from "../../hardware.js";
    import ScrewIcon from "./ScrewIcon.svelte";
    import { Box, Globe, SquareTerminal, Folder, Eye, RotateCcw, Activity } from "@lucide/svelte";
    import { onMount, untrack } from "svelte";
    import { slide } from "svelte/transition";
    import { cubicOut } from "svelte/easing";
    import { prefersReducedMotion } from "svelte/motion";
    import Simulation from "./Simulation.svelte";
    import ModelView from "./ModelView.svelte";
    import BrowserPanel from "./BrowserPanel.svelte";
    import TerminalPanel from "./TerminalPanel.svelte";
    import FilesPanel from "./FilesPanel.svelte";
    import Tabs from "./Tabs.svelte";
    import Segmented from "./Segmented.svelte";
    import { ghostColor } from "./theme-color.js";
    import { ui } from "./ui.svelte.js";

    let { askPanda, projectId, canvas, theme, edges, tab = $bindable(), modelVersion, filesVersion, running, preview, compare = $bindable("version"), onrestore, progress = null, live = false, notify } = $props();
    let width = $state(900);
    let previews = $state.raw(new Map());
    let simulationOpened = $state(false);
    $effect(() => {
        if (tab === "simulation") {
            if (preview) tab = "model";
            else simulationOpened = true;
        }
    });
    let activity = $state({});
    // The panel stays where the user put it; a tab Panda is using shows a dot instead.
    onMount(() => {
        const offs = [
            window.panda.on.simulation((event) => {
                if (event.projectId === projectId && tab !== "simulation") activity.simulation = true;
            }),
            window.panda.on.terminal((event) => {
                if (event.projectId === projectId && tab !== "terminal") activity.terminal = true;
            }),
            window.panda.on.browser(() => {
                if (running && tab !== "browser") activity.browser = true;
            }),
        ];
        return () => offs.forEach((off) => off());
    });
    let lastFiles = untrack(() => filesVersion);
    $effect(() => {
        if (filesVersion !== lastFiles && running && tab !== "files") activity.files = true;
        lastFiles = filesVersion;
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

    let model;
    let rows = $state.raw([]);
    let lastHardware;
    // Reset only when another design opens. The projectId getter also fires when
    // the design's details are reloaded, as at the end of every turn, and resetting
    // then would drop the change dot and briefly hide the tab.
    let hardwareFor;
    $effect(() => {
        if (projectId === hardwareFor) return;
        hardwareFor = projectId;
        rows = [];
        lastHardware = undefined;
        activity.hardware = false;
    });
    function onhardware(entries, current) {
        rows = hardwareRows(entries);
        // Opening a design establishes a baseline. Browsing history and
        // rebuilding unchanged hardware should never trigger a notification.
        if (!current) return;
        const signature = JSON.stringify([...rows].sort((a, b) => a.key.localeCompare(b.key)));
        if (!rows.length) activity.hardware = false;
        else if (lastHardware !== undefined && lastHardware !== signature && tab !== "hardware") activity.hardware = true;
        lastHardware = signature;
    }
    $effect(() => {
        if (tab === "hardware" && !rows.length) tab = "model";
    });
    function locate(row) {
        tab = "model";
        model.locateHardware(row);
    }

    const tabs = $derived([
        { id: "model", label: "Model", icon: Box, badge: activity.model && tab !== "model" },
        ...(rows.length ? [{ id: "hardware", label: "Hardware", icon: ScrewIcon, badge: activity.hardware && tab !== "hardware" }] : []),
        ...(!preview ? [{ id: "simulation", label: "Simulation", icon: Activity, badge: activity.simulation && tab !== "simulation" }] : []),
        { id: "browser", label: "Browser", icon: Globe, badge: activity.browser && tab !== "browser" },
        { id: "terminal", label: "Terminal", icon: SquareTerminal, badge: activity.terminal && tab !== "terminal" },
        { id: "files", label: "Files", icon: Folder, badge: activity.files && tab !== "files" },
    ]);
    const clock = new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    const versionRoot = $derived(preview ? `.panda/versions/${preview.id}/files/` : "");
    // The preview bar opens and closes by its height, so the model below eases down and back up
    // instead of jumping; its contents fade with it.
    function reveal(node) {
        if (prefersReducedMotion.current) return { duration: 0 };
        const base = slide(node, { duration: 300, easing: cubicOut });
        return { ...base, css: (t, u) => `${base.css(t, u)};opacity:${Math.min(1, t * 1.6)};` };
    }
    // A/B: the saved version, the current design, or both with the current one as a ghost.
    const modelRoot = $derived(preview && compare !== "current" ? versionRoot : "");
    const ghostRoot = $derived(preview && compare === "overlay" ? "" : null);
    const compareOptions = [
        { id: "version", label: "This version", title: "Show the saved version (A)" },
        { id: "current", label: "Current", title: "Show the current design (B)" },
        { id: "overlay", label: "Overlay", title: "The saved version, with the current design as a ghost over it" },
    ];
    // A and B flip with the arrow keys or Tab while previewing.
    onMount(() => {
        const key = (e) => {
            if (!preview || tab !== "model" || ui.menu || ui.settings || e.target.closest?.("input, textarea, [contenteditable], [role=tablist], .xterm")) return;
            if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
            e.preventDefault();
            const i = compareOptions.findIndex((o) => o.id === compare);
            compare = compareOptions[(i + (e.key === "ArrowRight" ? 1 : compareOptions.length - 1)) % compareOptions.length].id;
        };
        addEventListener("keydown", key);
        return () => removeEventListener("keydown", key);
    });
</script>

<section class="panel">
    <div class="bar" bind:clientWidth={width}>
        <Tabs compact={width < tabs.length * 122} options={tabs} bind:value={tab} />
    </div>
    {#if preview}
        <div class="preview" transition:reveal>
            <Eye size={15} />
            <span class="what">{compare === "current" ? "Showing the current design, comparing with" : "Previewing the version from"} <strong>{clock.format(preview.createdAt)}</strong>
                {#if compare === "overlay"}<span class="legend" style:--ghost={ghostColor(theme)}><i></i> Current design</span>{/if}</span>
            <Segmented size="sm" bind:value={compare} options={compareOptions} />
            <button class="btn primary" disabled={running} onclick={() => onrestore(preview)}><RotateCcw size={13} /> Restore</button>
        </div>
    {/if}
    <div class="body">
        <div class="pane" class:shown={tab === "model"}>
            <ModelView bind:this={model} {onhardware} bind:previews {edges} {projectId} {canvas} {theme} {progress} {live} {askPanda} {filesVersion} locked={!!running} version={modelVersion} active={tab === "model"} root={modelRoot} {ghostRoot} previewing={!!preview} />
        </div>
        {#if tab === "hardware" && rows.length}
            <div class="pane shown">
                {#key projectId}
                    {#await import("./Hardware.svelte") then module}
                        <module.default {rows} {locate} {notify}/>
                    {/await}
                {/key}
            </div>
        {/if}
        {#if simulationOpened && !preview}
            <div class="pane" class:shown={tab === "simulation"}>
                {#key projectId}
                    <Simulation {previews} {projectId} {modelVersion} {theme} {askPanda} {running} {notify} active={tab === "simulation"} />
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
    .preview {
        display: flex;
        align-items: center;
        gap: 10px;
        padding: 8px 10px 8px 16px;
        background: var(--bg-2);
        border-bottom: 1px solid var(--line);
        font-size: 13px;
    }
    .preview .what {
        flex: 1;
        min-width: 0;
    }
    .legend {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        margin-left: 8px;
        color: var(--muted);
        font-size: 12px;
    }
    .legend i {
        width: 10px;
        height: 10px;
        border-radius: 3px;
        background: color-mix(in srgb, var(--ghost) 40%, transparent);
        border: 1px solid var(--ghost);
    }
    .preview strong {
        font-weight: 650;
    }
    .preview .btn {
        height: 30px;
        padding: 0 13px;
        font-size: 12.5px;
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
