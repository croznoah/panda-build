<script>
    import { Vector3 } from "three";
    import { onMount, untrack } from "svelte";
    import { Eye, EyeOff, Layers, LoaderCircle, X, MousePointer2, CircleAlert, Check, Box, History, ScanEye, SlidersHorizontal, Move3d, Ruler, Scissors, FlipVertical2, Grab, ChevronDown, ChevronRight, GitCompareArrows } from "@lucide/svelte";
    import { faceLinks, facePlane, planeKey, usableLinks, dragTarget as resolveDrag } from "./push-pull.js";
    import Menu from "./Menu.svelte";
    import { formatLength, lengthUnits, measureBetween, mm } from "./measure.js";
    import ParamsPanel from "./ParamsPanel.svelte";
    import AssemblyControls from "./AssemblyControls.svelte";
    import { jointPoses, explodePoses, combinePoses } from "./assembly.js";
    import { fade, fly, scale, slide } from "svelte/transition";
    import { cubicOut } from "svelte/easing";
    import { prefersReducedMotion, Tween } from "svelte/motion";
    import { Viewer, printMove, placement } from "./viewer.js";
    import { loadParts } from "./render-service.js";
    import { applyTheme, ghostColor } from "./theme-color.js";
    import { partLabel } from "./part-label.js";
    import ViewCube from "./ViewCube.svelte";
    import Segmented from "./Segmented.svelte";
    import ProjectImage from "./ProjectImage.svelte";
    import { ui, addPick, clearPicks } from "./ui.svelte.js";
    import { checkSummary, checkTip } from "../../check-summary.js";

    // root: where the parts come from ("" = the working files). ghostRoot: another set
    // drawn as a translucent ghost over them, for comparing versions. previewing: a
    // saved version is in view, so nothing can be picked.
    // progress: Panda's stage, plan, builds and latest check image for this design; live: it is working on it now.
    let { onhardware, previews = $bindable(), projectId, version, active, root = "", ghostRoot = null, previewing = false, canvas = { w: 220, d: 220, h: 250 }, edges = true, theme, progress = null, live = false, askPanda = null, filesVersion = 0, locked = false } = $props();

    // Each model Panda builds during a turn can be looked at again while it keeps working.
    const builds = $derived(!root && !previewing ? progress?.builds || [] : []);
    let viewing = $state(null); // the number of an earlier build in view, or null for the latest
    $effect(() => {
        if (viewing != null && !builds.some((b) => b.n === viewing)) viewing = null;
    });
    const latest = $derived(builds.at(-1));
    const shownBuild = $derived(builds.find((b) => b.n === viewing) || latest);
    const source = $derived(viewing != null ? `.panda/builds/${viewing}/` : root);
    // The latest build's checks are read again after every rebuild (a parameter edit
    // rebuilds without saving a build); an earlier build shows what it had when saved.
    let liveChecks = $state(null);
    $effect(() => {
        version;
        const id = projectId;
        if (!builds.length) return void (liveChecks = null);
        window.panda.files
            .read(id, "out/requirements.json")
            .then((f) => {
                if (id === projectId) liveChecks = checkSummary(f.kind === "text" ? JSON.parse(f.text || "[]") : []);
            })
            .catch(() => (liveChecks = null));
    });
    const shownChecks = $derived(viewing == null && liveChecks ? liveChecks : shownBuild?.checks);
    // The build card opens to show the whole build: its full caption, a picture of
    // each part it changed with those faces lit, the features it touched (from the
    // runtime's change report, src/main/progress.js detailsOf) and its checks.
    let buildOpen = $state(false);
    const buildRows = $derived.by(() => {
        const details = shownBuild?.details;
        if (!details?.length) return [];
        const previews = new Map(parts.map((p) => [p.name, p.preview]));
        return details.map((r) => ({ ...r, preview: previews.get(r.part) }));
    });
    const changedRows = $derived(buildRows.filter((r) => r.status !== "unchanged"));
    const sameRows = $derived(buildRows.filter((r) => r.status === "unchanged"));
    const featureText = (features) => {
        const said = features.map((f) => (f.created ? `new ${f.name}` : f.gone ? `removed ${f.name}` : f.name));
        const text = listText(said.slice(0, 4)) + (said.length > 4 ? ` and ${said.length - 4} more` : "");
        return text.charAt(0).toUpperCase() + text.slice(1);
    };
    // The changed parts' row scrolls sideways; let the mouse wheel do it too.
    const sideScroll = (e) => {
        const el = e.currentTarget;
        if (el.scrollWidth <= el.clientWidth || Math.abs(e.deltaX) > Math.abs(e.deltaY)) return;
        e.preventDefault();
        el.scrollLeft += e.deltaY;
    };
    const listText = (names) => (names.length <= 2 ? names.join(" and ") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`);
    // Pictures of the changed parts, drawn from the build in view: on the latest
    // build the changed faces are lit and the picture turns to show them. Drawn
    // once per build in view (a few ms a part), sharp on high-density screens.
    let thumbs = $state({});
    let thumbsFor = null;
    $effect(() => {
        const key = [parts, viewing, changeInfo];
        if (thumbsFor && key.some((k, i) => k !== thumbsFor[i])) (thumbs = {}), (thumbsFor = null);
        if (!buildOpen || !viewer || thumbsFor || !changedRows.length || !parts.length) return;
        const lit = new Map(viewing == null ? (changeInfo?.parts || []).map((c) => [c.part, c.highlight]) : []);
        const size = Math.min(768, Math.max(320, Math.round(280 * (window.devicePixelRatio || 1))));
        const made = {};
        for (const r of changedRows) {
            const url = viewer.pickThumb({ part: r.part, highlight: lit.get(r.part), color: CHANGE_COLOR, facing: true }, size);
            if (url) made[r.part] = url;
        }
        thumbs = made;
        thumbsFor = key;
    });
    let stripEl = $state();
    $effect(() => {
        builds.length;
        viewing;
        stripEl?.querySelector(".step.on")?.scrollIntoView({ block: "nearest", inline: "nearest", behavior: prefersReducedMotion.current ? "instant" : "smooth" });
    });
    let ghosts = [];
    let host;
    let viewer = $state.raw(null);
    let parts = $state([]);
    $effect(() => {
        previews = new Map(parts.map(p => [p.name, p.preview]));
    });
    let layout = $state("assembled");
    let hidden = $state(new Set());
    let loading = $state(false);
    let loaded = $state(false);
    let loadedFor = "";
    let seq = 0;
    let pickBusy = $state(false);
    let pickNote = $state("");

    // Picking: click a face or edge to point the agent at it.
    const canPick = $derived(!source && !previewing);
    const myPicks = $derived(ui.picks.projectId === projectId ? ui.picks.items : []);
    $effect(() => {
        const changed = showChanges && changeInfo ? changeInfo.parts.filter((c) => c.highlight).map((c) => ({ part: c.part, description: "change:" + c.part, highlight: c.highlight, color: CHANGE_COLOR })) : [];
        const show = layout === "assembled" && canPick ? [...changed, ...myPicks, ...(hoverFeature ? [hoverFeature] : [])] : [];
        viewer?.setHighlights(show);
    });

    // What the latest build changed (runtime/lib/pick.py reads out/changes.json):
    // the Changes tool lights up those faces and lists them by feature, so the
    // user can see a turn touched only what they asked for.
    const CHANGE_COLOR = "#f59e0b";
    let showChanges = $state(false);
    let changeInfo = $state(null);
    const changedParts = $derived(changeInfo?.parts?.filter((c) => c.status !== "unchanged") || []);
    $effect(() => {
        version;
        const id = projectId;
        changeInfo = null;
        if (!id || !canPick) return;
        window.panda
            .pick(id, { changes: true })
            .then((r) => id === projectId && r && !r.error && (changeInfo = r))
            .catch(() => {});
    });
    $effect(() => {
        if (!changedParts.length) showChanges = false;
    });

    // Each part's features (parts built as a panda.chain): unfold a part to list
    // them, hover one to light up the faces it made, click to point Panda at it.
    let featureMap = $state({});
    let openParts = $state(new Set());
    let hoverFeature = $state(null);
    const featureReplies = new Map();
    $effect(() => {
        version;
        const id = projectId;
        if (!id || !window.panda.features) return;
        window.panda.features(id).then((m) => id === projectId && (featureMap = m || {}));
    });
    function featureReply(part, name) {
        const key = `${projectId}|${version}|${part}|${name}`;
        if (!featureReplies.has(key)) featureReplies.set(key, window.panda.pick(projectId, { part, feature: name }).catch(() => null));
        return featureReplies.get(key);
    }
    let hoverSeq = 0;
    async function featureHover(part, name) {
        if (layout !== "assembled" || !canPick || !viewer) return;
        const mine = ++hoverSeq;
        const r = await featureReply(part, name);
        if (mine !== hoverSeq || !r || r.error) return;
        hoverFeature = { part, description: "hover:" + r.description, highlight: r.highlight, color: viewer.pickColor(part) };
    }
    function featureLeave() {
        hoverSeq++;
        hoverFeature = null;
    }
    async function featurePick(part, name) {
        if (!canPick || !viewer) return;
        if (layout !== "assembled") layout = "assembled";
        const id = projectId;
        const r = await featureReply(part, name);
        if (id !== projectId || !r || r.error) {
            if (r?.error) pickNote = "Could not find that feature's faces. Rebuild the model and try again.";
            return;
        }
        const color = viewer.pickColor(part, myPicks.filter((p) => p.part === part).length);
        const thumb = viewer.pickThumb({ part, highlight: r.highlight, color });
        hoverFeature = null;
        addPick(id, { part, kind: "feature", label: r.label, partLabel: partLabel(parts.find((p) => p.name === part) || { name: part, info: {} }), description: r.description, highlight: r.highlight, thumb, color }, true);
    }
    function toggleFeatures(name) {
        openParts = openParts.has(name) ? new Set([...openParts].filter((n) => n !== name)) : new Set([...openParts, name]);
    }
    const featureTitle = (f, file) =>
        [f.doc, `${file}${f.lines ? `:${f.lines[0]}-${f.lines[1]}` : ""}`, f.params?.length ? `Uses ${f.params.join(", ")}` : "", f.cached ? "" : "Rebuilt in the last run", "Click to point Panda at it"].filter(Boolean).join("\n");
    $effect(() => {
        const on = ui.picking && active && canPick && layout === "assembled";
        viewer?.setPicking(on, onPick);
    });
    // A rebuilt model makes old picks point at geometry that may be gone.
    let pickedVersion = untrack(() => version);
    $effect(() => {
        if (version === pickedVersion) return;
        pickedVersion = version;
        if (untrack(() => myPicks.length)) clearPicks();
    });
    $effect(() => {
        if (!ui.picking) return;
        const key = (e) => e.key === "Escape" && !ui.menu && !ui.lightbox && (ui.picking = false);
        addEventListener("keydown", key);
        return () => removeEventListener("keydown", key);
    });

    // Selecting starts from the composer; switch to the assembled view and
    // start the picker so the first click answers quickly.
    $effect(() => {
        if (!ui.picking || !active || !canPick) return;
        untrack(() => {
            pickNote = "";
            layout = "assembled";
            window.panda.pick(projectId, { warm: true, parts: parts.map((p) => p.name) });
        });
    });
    $effect(() => {
        if (!parts.length && ui.picking && loaded) ui.picking = false;
    });

    async function onPick({ part, point, tol, shift }) {
        if (pickBusy) return;
        pickBusy = true;
        pickNote = "";
        const id = projectId;
        const r = await window.panda.pick(id, { part, point, tol });
        pickBusy = false;
        if (id !== projectId) return;
        if (r?.error) {
            pickNote = /no STEP export/.test(r.error) ? "This part has no STEP export to pick from." : "Could not identify that spot. Try again.";
            return;
        }
        // Each further pick on the same part gets the next contrasting colour.
        const color = viewer.pickColor(part, shift ? myPicks.filter((p) => p.part === part).length : 0);
        const thumb = viewer.pickThumb({ part, highlight: r.highlight, color });
        addPick(id, { part, point, kind: r.kind, label: r.label, partLabel: partLabel(parts.find((p) => p.name === part) || { name: part, info: {} }), description: r.description, highlight: r.highlight, thumb, color }, shift);
    }

    onMount(() => {
        viewer = new Viewer(host, { dark: ui.dark, canvas: { ...canvas } });
        return () => viewer.dispose();
    });

    $effect(() => {
        viewer?.setTheme(ui.dark);
    });
    $effect(() => {
        const c = { w: canvas.w, d: canvas.d, h: canvas.h };
        if (viewer && (c.w !== viewer.canvas.w || c.d !== viewer.canvas.d || c.h !== viewer.canvas.h)) {
            viewer.setCanvas(c);
            if (!parts.length) viewer.frameAll();
        }
    });

    async function load() {
        if (!viewer || !projectId) return;
        const mine = ++seq;
        performance.mark("panda:load-start");
        loadAssembly(mine);
        loading = true;
        const [shownProject, shownLayout] = loadedFor.split("|");
        const newDesign = shownProject !== projectId;
        const next = await loadParts(projectId, layout, null, source, layout === "print" ? { ...canvas } : undefined, untrack(() => theme));
        const ghostFrom = layout === "assembled" ? ghostRoot : null;
        const nextGhosts = ghostFrom == null ? [] : (await loadParts(projectId, "assembled", null, ghostFrom, undefined, untrack(() => theme)))
            .filter((p) => !p.reference)
            .map((p) => ({ ...p, name: "ghost:" + p.name, ghost: true, color: ghostColor(untrack(() => theme)) }));
        if (mine !== seq) {
            for (const p of nextGhosts) (p.geometry.dispose(), p.edges?.dispose());
            return;
        }
        const oldGhosts = ghosts;
        ghosts = nextGhosts;
        // Switching layout on the same design animates each part between its
        // two places; a different design starts fresh.
        const switching = !newDesign && shownLayout !== layout;
        if (newDesign) {
            hidden = new Set();
            partsExpanded = null;
            shutGroups = new Set();
        }
        const from = switching && !prefersReducedMotion.current ? layoutMoves(parts, next, layout) : null;
        loadedFor = projectId + "|" + layout;
        const old = parts;
        for (const p of next) p.preview = viewer.partPreview(p);
        parts = next;
        // A rebuild, an earlier build or a saved version keeps the camera where it is.
        if (newDesign || switching) viewer.autoFrame = true;
        viewer.show([...parts, ...ghosts], { hidden, edges, from });
        // For scripts/bench-app.mjs: how long a design takes to appear.
        performance.measure("panda:model-shown", "panda:load-start");
        if (!previewing) ui.shown = { projectId, parts: parts.length };
        // The outgoing meshes stay on screen while they animate away.
        setTimeout(() => [...old, ...oldGhosts].forEach((p) => (p.geometry?.dispose?.(), p.edges?.dispose?.())), from ? 900 : 0);
        loading = false;
        loaded = true;
    }

    // Where each new part's mesh should start so it appears to move from its
    // place in the old layout. Parts with no known move are left to cross-fade.
    function layoutMoves(oldParts, newParts, to) {
        const from = new Map();
        const before = new Map(oldParts.map((p) => [p.name, p]));
        for (const n of newParts) {
            const o = before.get(n.name);
            if (!o || o.reference || n.reference) continue;
            if (to === "print") {
                // Print mesh = move × assembled mesh, so it starts at move⁻¹.
                const move = printMove(o.geometry, n.geometry, n.info);
                if (move) from.set(n.name, move.invert());
            } else {
                // Assembled mesh starts where the print layout had placed it.
                const move = printMove(n.geometry, o.geometry, n.info);
                if (move) from.set(n.name, placement(o).multiply(move));
            }
        }
        return from;
    }

    $effect(() => {
        version;
        projectId;
        layout;
        source;
        ghostRoot;
        if (viewer) load();
    });
    $effect(() => {
        if (active) requestAnimationFrame(() => viewer?.fit());
    });
    // Recolour in place when the theme changes, without reloading or reframing.
    let shownTheme = untrack(() => theme);
    $effect(() => {
        if (theme === shownTheme) return;
        shownTheme = theme;
        if (!viewer || !parts.length) return;
        applyTheme(parts, theme);
        for (const g of ghosts) g.color = ghostColor(theme);
        for (const p of parts) p.preview = viewer.partPreview(p);
        parts = [...parts];
        viewer.show([...parts, ...ghosts], { hidden, edges });
    });

    $effect(() => {
        const showEdges = edges;
        untrack(() => {
            if (parts.length) viewer.show([...parts, ...ghosts], { hidden, edges: showEdges });
        });
    });

    function toggle(name) {
        toggleAll([name]);
    }
    // Hide every one of names if any shows, else show them all.
    function toggleAll(names) {
        const next = new Set(hidden);
        const hide = names.some((n) => !next.has(n));
        for (const n of names) hide ? next.add(n) : next.delete(n);
        hidden = next;
        viewer.setHidden(hidden);
    }

    // The parts list: copies of a part fold into its row, and named groups
    // (panda.export(group=)) into sections that open and close.
    let workspaceWidth = $state(900);
    let partsExpanded = $state(null);
    const showParams = $derived(paramsOpen && canParams && parts.length > 0 && !selecting);
    const partsOpen = $derived(partsExpanded ?? (!showParams && !motionOpen && !measuring && !pushing && !section && workspaceWidth >= 720));
    let shutGroups = $state(new Set());
    const partRows = $derived.by(() => {
        const names = new Set(parts.map((p) => p.name));
        return parts
            .filter((p) => !p.info?.instance_of || !names.has(p.info.instance_of))
            .map((p) => ({ p, names: [p.name, ...parts.filter((q) => q.info?.instance_of === p.name).map((q) => q.name)] }));
    });
    const partSections = $derived.by(() => {
        const out = [];
        for (const row of partRows) {
            const g = row.p.info?.group || "";
            let sec = out.find((x) => x.name === g);
            if (!sec) out.push((sec = { name: g, rows: [] }));
            sec.rows.push(row);
        }
        return out;
    });
    const grouped = $derived(partSections.some((x) => x.name));

    // ---- parameters panel and motion ----------------------------------
    let paramsOpen = $state(localStorage.getItem("paramsOpen") === "1");
    let paramScope = $state(null);
    let motionOpen = $state(false);
    let assembly = $state.raw(null);
    let located = $state.raw(null);
    let pins = $state.raw([]);
    export function locateHardware(row) {
        layout = "assembled";
        const names = row.parts.filter(n => parts.some(p => p.name === n));
        hidden = new Set([...hidden].filter(n => !names.includes(n)));
        viewer.setHidden(hidden);
        // Points move with the first declared part, even when it is not in the model.
        located = { ...row, parts: names, owner: row.parts[0] };
        requestAnimationFrame(() => viewer?.frameAll());
    }
    $effect(() => {
        version;
        source;
        projectId;
        located = null;
    });
    $effect(() => {
        if (!active || layout !== "assembled") located = null;
    });
    let jointValues = $state({});
    let explode = $state(0);
    $effect(() => localStorage.setItem("paramsOpen", paramsOpen ? "1" : "0"));
    const canParams = $derived(!source && !previewing);
    const joints = $derived(layout === "assembled" ? assembly?.joints || [] : []);
    const canMove = $derived(layout === "assembled" && !previewing && (joints.length > 0 || printed > 1));
    $effect(() => {
        if (!canMove) motionOpen = false;
    });
    async function loadAssembly(mine) {
        let next = null;
        try {
            const file = await window.panda.files.read(projectId, source + "out/assembly.json");
            next = file?.kind === "text" && file.text ? JSON.parse(file.text) : null;
        } catch {}
        if (mine !== seq) return;
        // Joints that no longer exist forget their values.
        const names = new Set((next?.joints || []).map((j) => j.name));
        jointValues = Object.fromEntries(Object.entries(jointValues).filter(([k]) => names.has(k)));
        assembly = next;
        onhardware(next?.hardware, !source && !previewing);
    }
    // Only another design resets these, not a reload of this design's details.
    let resetFor;
    $effect(() => {
        if (projectId === resetFor) return;
        resetFor = projectId;
        assembly = null;
        untrack(() => {
            jointValues = {};
            explode = 0;
            motionOpen = false;
            paramScope = null;
        });
    });
    // Ease a saved exploded view in and out without adding lag to slider input.
    const motionWeight = new Tween(0, { easing: cubicOut });
    $effect(() => {
        motionWeight.set(motionOpen ? 1 : 0, {
            duration: prefersReducedMotion.current || !untrack(() => explode) ? 0 : 220,
        });
    });
    // Part boxes in assembled place, for the exploded view.
    const boxes = $derived(
        parts.filter((p) => !p.reference).map((p) => {
            p.geometry.computeBoundingBox?.();
            return { name: p.name, box: p.geometry.boundingBox.clone().applyMatrix4(placement(p)) };
        }),
    );
    $effect(() => {
        if (!viewer) return;
        const on = layout === "assembled" && (motionOpen || explode > 0 || Object.keys(jointValues).length);
        const poses = on ? combinePoses(jointPoses(joints, jointValues), explodePoses(boxes, motionWeight.current * explode)) : null;
        viewer.setPoses(poses);
    });
    $effect(() => {
        if (located) viewer?.setFocus(new Set(located.parts));
        else if (!paramsOpen || !canParams) viewer?.setFocus(null);
    });
    $effect(() => {
        if (!active) return;
        const key = (e) => {
            if (e.ctrlKey || e.metaKey || e.altKey || ui.menu || ui.lightbox || ui.settings) return;
            if (e.target.closest?.("input:not([type=range]), textarea, [contenteditable=true], select")) return;
            if (e.key.toLowerCase() === "p" && canParams && parts.length) {
                e.preventDefault();
                paramsOpen = !paramsOpen;
            } else if (e.key === "Escape" && !ui.picking) {
                if (located) located = null;
                else if (motionOpen) motionOpen = false;
                else if (section) section = null;
                else if (showParams) paramsOpen = false;
            }
        };
        addEventListener("keydown", key);
        return () => removeEventListener("keydown", key);
    });

    // ---- measure and section ---------------------------------------------
    let measuring = $state(false);
    let unit = $state.raw(lengthUnits[0]);
    let unitMenu = $state.raw(null);
    function toggleUnits(e) {
        const anchor = e.currentTarget;
        const rect = anchor.getBoundingClientRect();
        unitMenu = unitMenu ? null : { anchor, x: Math.max(8, Math.min(innerWidth - 208, rect.left - 70)), y: rect.bottom + 10 };
    }
    let marks = $state([]); // up to two measured points
    let target = $state.raw(null);
    let projected = $state.raw([]);
    let section = $state(null); // { axis, at, flip } while cutting
    let sectionSpan = $state({ min: 0, max: 100 });
    $effect(() => {
        if (ui.picking) {
            measuring = false;
            pushing = false;
        }
    });

    // ---- push/pull: drag a face to change the parameter that drives it --------
    let pushing = $state(false);
    let drag = $state(null);
    let paramInfo = $state.raw(null);
    // Positive and negative search results are valid only for this source revision.
    let links = { basis: null, planes: new Map() };
    let search = null;
    let refresh = $state(0);
    const canPush = $derived(canParams && layout === "assembled" && !locked);
    const hasLengths = $derived(paramInfo?.params?.some((p) => p.editable && p.unit === "mm"));
    const pushHint = $derived(!paramInfo ? "Reading dimensions…" : paramInfo.error ||
        (hasLengths ? "Drag a highlighted face or click another to find its dimension." : "No editable lengths. Ask Panda to add dimensions."));
    const dragTarget = $derived(drag?.status === "ready" ? resolveDrag(drag, paramInfo) : null);
    $effect(() => {
        if (!canPush) pushing = false;
    });
    $effect(() => {
        if (pushing) motionOpen = measuring = false;
    });
    $effect(() => {
        if (measuring) motionOpen = pushing = false;
    });

    function cancelSearch() {
        if (search) window.panda.params.cancelProbe(search.projectId);
        search = null;
    }
    function cancelDrag() {
        cancelSearch();
        viewer?.cancelDrag?.();
        drag = null;
    }
    $effect(() => {
        const id = projectId;
        version;
        refresh;
        paramInfo = null;
        if (!pushing || !active) {
            drag = null;
            return;
        }
        let disposed = false;
        // Only read literals and cached results here. Never run a sweep on grab.
        window.panda.params.read(id, "drag").then((info) => {
            if (disposed) return;
            if (links.basis !== info.basis || links.id !== id) links = { id, basis: info.basis, planes: new Map() };
            if (info.sweep?.face_links) links.faces = info.sweep.face_links;
            paramInfo = { ...info, faceLinks: links.faces };
        }).catch((e) => {
            if (!disposed) paramInfo = { error: e.message };
        });
        return () => {
            disposed = true;
            cancelSearch();
            viewer?.cancelDrag?.();
            if (!["rebuilding", "done", "error", "warn"].includes(drag?.status)) drag = null;
        };
    });
    $effect(() => {
        if (pushing && active) return window.panda.on.sweep((event) => {
            if (event.projectId === projectId && !event.running && !drag) refresh++;
        });
    });
    $effect(() => {
        viewer?.setDragging(pushing && active, {
            lookup: lookupFace, grab: onGrab, release: onRelease, cancel: cancelDrag,
            move: (mm, fine) => {
                if (drag?.status === "ready") drag = { ...drag, mm, fine };
            },
        });
    });
    $effect(() => {
        if (dragTarget) viewer?.previewDrag(dragTarget.mm);
    });

    function lookupFace(hit) {
        const part = parts.find((p) => p.name === hit.part && !p.reference);
        if (!part || !hasLengths || drag?.status === "rebuilding" || loading) return null;
        const plane = facePlane(hit, part.geometry.boundingBox);
        const candidates = links.planes.get(plane.key) ?? faceLinks(part, plane, paramInfo);
        return { ...hit, key: plane.key, source: part.info.source, candidates };
    }
    function onGrab(face) {
        if (!face || drag?.status === "rebuilding") return;
        cancelSearch();
        if (face.candidates.length) {
            drag = { ...face, status: "ready", pick: 0, mm: 0, fine: false };
        } else if (links.planes.has(face.key)) {
            drag = { status: "none", message: "No editable length moved this face. Try another face." };
        } else {
            drag = { ...face, status: "unlinked", message: "No link yet. Searching runs test builds for up to 20 seconds." };
        }
    }

    // Discovery is opt-in. A result only arms the next drag, never a past release.
    async function findDimension() {
        if (drag?.status !== "unlinked" || search) return;
        const { part, source, local, normal, key } = drag;
        const job = { projectId };
        search = job;
        drag = { status: "probing", message: "Testing dimensions one at a time…" };
        const result = await window.panda.params.probe(projectId, {
            part, source, point: [...local], normal: [...normal], basis: paramInfo.basis,
        }).catch((e) => ({ error: e.message }));
        if (search !== job) return;
        search = null;
        if (result.error) {
            drag = { status: "error", message: result.error };
            return;
        }
        const candidates = usableLinks(result.candidates, paramInfo);
        links.planes.set(key, candidates);
        const p = paramInfo.params.find((q) => q.name === candidates[0]?.name);
        drag = { status: "none", message: p ? `Found ${p.label}. Drag the highlighted face to adjust it.` : "No editable length moved this face. Try another face." };
    }

    const fmtV = (p, v) => p.integer ? String(Math.round(v)) : String(+v.toFixed(4));
    async function onRelease() {
        if (drag?.status !== "ready") return;
        const t = dragTarget;
        if (!t || !drag.mm || t.value === t.p.value) {
            drag = { status: "none", message: t?.limited ? `${t.p.label} is at its limit. Drag the other way.`
                : !drag.mm ? "Drag outward or inward to change this dimension." : "Below one step. Hold Shift for finer adjustments." };
            return;
        }
        const nextKey = planeKey(drag, t.mm);
        const candidate = { name: t.p.name, rate: drag.candidates[drag.pick].rate };
        const message = `${t.p.label} ${fmtV(t.p, t.p.value)} → ${fmtV(t.p, t.value)} mm`;
        drag = { status: "rebuilding", message };
        const pending = drag;
        const r = await window.panda.params.set(projectId, [{ name: t.p.name, value: t.value }], paramInfo.basis)
            .catch((e) => ({ error: e.message }));
        if (drag !== pending) return;
        // Keep the selected link only where the new mesh actually has the
        // predicted plane. Other sweep links must still match both bounds.
        if (r.ok && r.basis) links = { id: projectId, basis: r.basis, planes: new Map([[nextKey, [candidate]]]), faces: links.faces };
        const bad = r.requirements?.filter((q) => !q.passed) || [];
        drag = {
            status: r.ok ? (bad.length ? "warn" : "done") : "error",
            message: r.ok ? `${message} · ${bad.length ? bad[0].text : "rebuilt"}` : r.error || "Couldn’t rebuild the model.",
        };
        refresh++;
    }
    $effect(() => {
        if (!pushing || !active) return;
        const key = (e) => {
            if (e.key === "Tab" && drag?.status === "ready" && drag.candidates.length > 1) {
                e.preventDefault();
                drag = { ...drag, pick: (drag.pick + 1) % drag.candidates.length };
            } else if (e.key === "Escape") {
                e.stopImmediatePropagation();
                if (drag && drag.status !== "rebuilding") cancelDrag();
                else pushing = false;
            }
        };
        addEventListener("keydown", key, true);
        return () => removeEventListener("keydown", key, true);
    });
    $effect(() => {
        viewer?.setMeasuring(measuring && active, onMeasure, (hit) => (target = hit));
        if (!measuring) marks = [];
        if (!measuring || !active) unitMenu = null;
    });
    $effect(() => {
        projectId;
        layout;
        untrack(() => {
            marks = [];
            target = null;
            section = null;
        });
    });
    $effect(() => {
        viewer?.setSection(section ? { ...section } : null);
    });
    const end = $derived(marks[1] ?? target);
    const measured = $derived(marks[0] && end ? measureBetween(marks[0], end) : null);
    const lengthText = $derived(measured && formatLength(measured.distance, unit));
    // A screen-space overlay keeps strokes and snap targets legible at any zoom.
    $effect(() => {
        if (!viewer || (!measuring && !located) || !active) return;
        const view = viewer;
        view.onFrame = () => {
            if (located) {
                const pose = view.poses?.get(located.owner);
                const next = located.points.map(p => view.toScreen(pose ? new Vector3(...p).applyMatrix4(pose).toArray() : p));
                if (next.length !== pins.length || next.some((p,i) => p?.x !== pins[i]?.x || p?.y !== pins[i]?.y)) pins = next;
            }
            const points = target ? [...marks, target] : marks;
            if (!points.length && !projected.length) return;
            const next = points.map((m) => view.toScreen(m.point));
            if (next.length !== projected.length || next.some((p, i) => p?.x !== projected[i]?.x || p?.y !== projected[i]?.y)) {
                projected = next;
            }
        };
        return () => {
            view.onFrame = null;
            pins = [];
            projected = [];
        };
    });
    function onMeasure(hit) {
        if (hit) marks = marks.length === 2 ? [hit] : [...marks, hit];
    }
    function toggleMotion() {
        if (!motionOpen) {
            pushing = measuring = false;
            section = null;
        }
        motionOpen = !motionOpen;
    }
    function openSection() {
        if (section) {
            section = null;
            return;
        }
        motionOpen = false;
        setAxis("z");
    }
    function setAxis(axis) {
        const box = viewer?.contentBox();
        if (!box || box.isEmpty()) return;
        const k = { x: "x", y: "y", z: "z" }[axis];
        sectionSpan = { min: +box.min[k].toFixed(2), max: +box.max[k].toFixed(2) };
        section = { axis, at: +((box.min[k] + box.max[k]) / 2).toFixed(2), flip: section?.flip || false };
    }
    $effect(() => {
        if (!active) return;
        const key = (e) => {
            if (e.ctrlKey || e.metaKey || e.altKey || ui.menu || ui.lightbox || ui.settings || ui.picking) return;
            if (e.target.closest?.("input:not([type=range]), textarea, [contenteditable=true], select")) return;
            if (e.key.toLowerCase() === "d" && canPush && parts.length) {
                e.preventDefault();
                pushing = !pushing;
            } else if (e.key.toLowerCase() === "m" && parts.length) {
                e.preventDefault();
                measuring = !measuring;
            } else if (e.key === "Escape" && measuring) {
                e.stopImmediatePropagation();
                if (marks.length) marks = [];
                else measuring = false;
            }
        };
        addEventListener("keydown", key, true);
        return () => removeEventListener("keydown", key, true);
    });


    // Selecting takes over the view: the layout switch and parts list step aside.
    const selecting = $derived(ui.picking && canPick);
    const pickState = $derived(pickBusy ? "busy" : pickNote ? "note" : "idle");
    // While a click is being identified only the icon changes, so the bar stays still between picks.
    const pickMessage = $derived(pickNote || "Click a face or edge");
    let messageWidth = $state(0);
    const ms = (t) => (prefersReducedMotion.current ? 0 : t);

    const fmt = (v) => (v >= 100 ? v.toFixed(0) : v.toFixed(1));

    // While Panda works, parts it has planned but not built yet stand on the canvas as boxes.
    const planned = $derived(
        live && !source && !previewing && layout === "assembled" ? (progress?.plan?.parts || []).filter((p) => !parts.some((q) => q.name === p.name)) : [],
    );
    $effect(() => {
        viewer?.setPlanned(planned.map((p) => ({ name: p.name, label: p.label, size: [...p.size], center: [...p.center], reference: p.reference })));
    });
    $effect(() => {
        projectId;
        viewing = null;
    });
    // The latest picture Panda checked its model with, until the user closes it.
    let dismissed = $state(0);
    const look = $derived(live && !previewing && progress?.look?.at > dismissed ? progress.look : null);
    const checksText = (c) => (c ? ` · ${c.passed}/${c.total} checks` : "");
    const printed = $derived(parts.filter((p) => !p.reference).length);
    const refs = $derived(parts.length - printed);
</script>

<div class="model">
    {#if showParams}
        <ParamsPanel {projectId} {version} {filesVersion} {parts} {locked} {askPanda} bind:scope={paramScope} onfocus={(names) => viewer?.setFocus(names)} onclose={() => (paramsOpen = false)} />
    {/if}

    <div class="workspace" class:side={showParams} bind:clientWidth={workspaceWidth}>
        <div class="canvas" class:ready={loaded} bind:this={host}></div>

        {#if located}
            {#each pins as pin}
                {#if pin}<i class="mount" style:left={pin.x + "px"} style:top={pin.y + "px"}></i>{/if}
            {/each}
            <button class="location btn" onclick={() => located = null} title="Clear hardware highlight">{located.name} <X size={14}/></button>
        {/if}

        {#if !parts.length && !planned.length && loaded && !loading}
            <div class="hint">
                {root ? "This version has no exported model" : previewing ? "The current design has no exported model" : `Blank canvas · ${canvas.w} × ${canvas.d} × ${canvas.h} mm`}
            </div>
        {/if}

        {#if parts.length || planned.length}
            <div class="toolbar">
                {#if parts.length}
                    <div class="float" class:away={selecting} inert={selecting}><Segmented size="sm" bind:value={layout} options={[{ id: "assembled", label: "Assembled" }, { id: "print", label: "Print layout" }]} /></div>
                {:else}<span></span>{/if}
                {#if parts.length}
                    <div class="tools float" class:away={selecting} inert={selecting}>
                        <button class="tool" class:on={measuring} onclick={() => (measuring = !measuring)} aria-pressed={measuring} title="Measure (M)"><Ruler size={15} /></button>
                        {#if canPush}
                            <button class="tool" class:on={pushing} onclick={() => (pushing = !pushing)} aria-pressed={pushing} title="Push/pull faces to change dimensions (D)"><Grab size={15} /></button>
                        {/if}
                        {#if changedParts.length && canPick}
                            <button class="tool" class:on={showChanges} onclick={() => (showChanges = !showChanges)} aria-pressed={showChanges} title={`What the last build changed ${changeInfo.label}`}>
                                <GitCompareArrows size={15} /><span class="tool-count">{changedParts.length}</span>
                            </button>
                        {/if}
                        <button class="tool" class:on={!!section} onclick={openSection} aria-pressed={!!section} title={section ? "Remove section" : "Section view"}><Scissors size={15} /></button>
                        {#if canMove || canParams}<span class="divider" aria-hidden="true"></span>{/if}
                        {#if canMove}
                            <button class="tool" class:on={motionOpen} onclick={toggleMotion} aria-pressed={motionOpen} title={joints.length ? "Move joints and explode" : "Exploded view"}>
                                <Move3d size={15} />
                            </button>
                        {/if}
                        {#if canParams}
                            <button class="tool" class:on={paramsOpen} onclick={() => (paramsOpen = !paramsOpen)} aria-pressed={paramsOpen} title="Parameters (P)"><SlidersHorizontal size={15} /></button>
                        {/if}
                    </div>
                {/if}
                <span class="grow"></span>
                <ViewCube {viewer} />
            </div>
        {/if}

        <div class="instructions">
            {#if section && !selecting}
                <div class="section-card" transition:fly={{ y: -5, duration: ms(180), easing: cubicOut }}>
                    <Segmented size="sm" value={section.axis} onchange={(v) => setAxis(v)} options={[{ id: "x", label: "X" }, { id: "y", label: "Y" }, { id: "z", label: "Z" }]} />
                    <input type="range" min={sectionSpan.min} max={sectionSpan.max} step={Math.max(0.05, (sectionSpan.max - sectionSpan.min) / 400)} value={section.at} oninput={(e) => (section = { ...section, at: Number(e.currentTarget.value) })} aria-label="Section position" />
                    <span class="section-at">{mm(section.at)} mm</span>
                    <button class="tool" onclick={() => (section = { ...section, flip: !section.flip })} aria-pressed={section.flip} title="Keep the other side" aria-label="Flip section"><FlipVertical2 size={14} /></button>
                    <button class="tool" onclick={() => (section = null)} title="Remove section" aria-label="Remove section"><X size={14} /></button>
                </div>
            {/if}

            {#if showChanges && changedParts.length && !measuring && !pushing && !selecting}
                <div class="measure-wrap" transition:slide={{ duration: ms(200), easing: cubicOut }}>
                    <div class="changes-card" role="status" aria-live="polite">
                        <div class="changes-head">
                            <GitCompareArrows size={14} />
                            <span><b>Changed</b> <span class="muted">{changeInfo.label}</span></span>
                            <button class="done" onclick={() => (showChanges = false)} title="Hide changes">Done</button>
                        </div>
                        {#each changeInfo.parts as c (c.part)}
                            <div class="change-row" class:same={c.status === "unchanged"}>
                                <span class="change-dot" style:background={c.status === "unchanged" ? "var(--line-2)" : CHANGE_COLOR}></span>
                                <b>{partLabel(parts.find((p) => p.name === c.part) || { name: c.part, info: {} })}</b>
                                <span class="muted">{c.summary.replace(/_/g, " ")}</span>
                            </div>
                        {/each}
                    </div>
                </div>
            {/if}

            {#if (measuring || pushing) && !selecting}
                <div class="measure-wrap" transition:slide={{ duration: ms(200), easing: cubicOut }}>
                    {#if measuring}
                        <div class="measure-bar ruler">
                            <span class="ruler-icon"><Ruler size={17} /></span>
                            <span class="readout" role="status" aria-live={target ? "off" : "polite"}>
                                {#if measured}
                                    <strong>{lengthText}</strong>
                                {:else}
                                    {marks.length ? "Select end" : "Select start"}
                                {/if}
                            </span>
                            <button class="unit" aria-label="Length unit, {unit.label}" aria-haspopup="menu" aria-expanded={!!unitMenu} onclick={toggleUnits}>
                                {unit.symbol} <ChevronDown size={13} />
                            </button>
                            <button class="done" onclick={() => (measuring = false)} title="Stop measuring (Esc)">Done</button>
                        </div>
                    {:else}
                        <div class="measure-bar" class:warn={drag?.status === "error" || drag?.status === "warn" || dragTarget?.risky || dragTarget?.limited} role="status" aria-live="polite">
                            {#if drag?.status === "probing" || drag?.status === "rebuilding"}<LoaderCircle size={14} class="spin" />{:else}<Grab size={14} />{/if}
                            {#if !drag}
                                <span>{pushHint}</span>
                            {:else if drag.status === "ready" && dragTarget}
                                <span><strong>{dragTarget.p.label} {fmtV(dragTarget.p, dragTarget.p.value)} → {fmtV(dragTarget.p, dragTarget.value)}{dragTarget.p.unit ? " " + dragTarget.p.unit : ""}</strong></span>
                                <span class="muted">{dragTarget.limited ? "Range limit" : `Face ${dragTarget.mm >= 0 ? "+" : ""}${mm(dragTarget.mm)} mm`}{drag.fine ? "" : " · Shift for fine steps"}</span>
                                {#if dragTarget.risky}<span>· outside the range that builds</span>{/if}
                                {#if drag.candidates.length > 1}<span class="muted">· Tab: {drag.candidates.map((c, i) => (i === drag.pick ? "" : paramInfo?.params.find((p) => p.name === c.name)?.label)).filter(Boolean).join(", ")}</span>{/if}
                            {:else}
                                <span>{drag.message}</span>
                            {/if}
                            {#if drag?.status === "unlinked"}
                                <button class="find" onclick={findDimension}>Find dimension</button>
                            {/if}
                            {#if drag?.status === "probing"}
                                <button class="done" onclick={cancelDrag} title="Cancel search (Esc)">Cancel</button>
                            {:else}
                                <button class="done" onclick={() => (pushing = false)} title="Stop (Esc)">Done</button>
                            {/if}
                        </div>
                    {/if}
                </div>
            {/if}
        </div>
        {#if measuring && !selecting}
            {@const a = projected[0]}
            {@const b = projected[1]}
            {@const hover = target && projected[marks.length]}
            <svg class="dimensions" width="100%" height="100%" aria-hidden="true">
                {#if measured && a && b}
                    <g class:preview={marks.length === 1}>
                        <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="white" stroke-width="4" />
                        <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke-width="2" />
                    </g>
                {/if}
                {#each marks as _, i}
                    {@const p = projected[i]}
                    {#if p}<circle cx={p.x} cy={p.y} r="5" stroke="white" stroke-width="2" />{/if}
                {/each}
                {#if hover}
                    <g transform="translate({hover.x} {hover.y})">
                        <circle r={target.snapped ? 13 : 10} stroke="none" fill-opacity="0.2" />
                        <circle r={target.snapped ? 9 : 7} fill="none" stroke="white" stroke-width="3.5" />
                        <circle r={target.snapped ? 9 : 7} fill="none" stroke-width={target.snapped ? 2.5 : 1.5} />
                        <circle r={target.snapped ? 4 : 2.5} stroke="none" />
                    </g>
                {/if}
            </svg>
            {#if measured && a && b}
                <span class="measure-label" class:vertical={Math.abs(a.y - b.y) > Math.abs(a.x - b.x)} style:left="{(a.x + b.x) / 2}px" style:top="{(a.y + b.y) / 2}px">{lengthText} {unit.symbol}</span>
            {/if}
            {#if hover && target.snapped}
                <span class="measure-label target" style:left="{hover.x}px" style:top="{hover.y}px">Corner</span>
            {/if}
        {/if}
        {#if motionOpen && canMove && !selecting}
            <AssemblyControls {joints} {parts} bind:values={jointValues} bind:explode onclose={() => (motionOpen = false)} />
        {/if}

        {#if look}
            {#key look.at}
                <div class="look" in:fly={{ x: 16, duration: ms(260), easing: cubicOut }}>
                    <div class="look-head">
                        <ScanEye size={13} />
                        <span title={look.caption}>{look.caption || "Checked the model"}</span>
                        <button onclick={() => (dismissed = look.at)} title="Hide" aria-label="Hide Panda's check image"><X size={12} /></button>
                    </div>
                    <ProjectImage {projectId} rel={look.image} alt={look.caption} class="look-img" />
                </div>
            {/key}
        {/if}

        {#if builds.length && shownBuild && !selecting}
            {@const change = workspaceWidth >= 540 || !shownChecks ? shownBuild.change : ""}
            <div class="builds" class:stack={partsOpen && workspaceWidth < 720} transition:fly={{ y: 12, duration: ms(260), easing: cubicOut }}>
                {#if viewing != null}
                    <button class="earlier" transition:slide={{ duration: ms(180), easing: cubicOut }} onclick={() => (viewing = null)}><History size={13} /> Back to latest</button>
                {/if}
                {#key shownBuild.n}
                    <button class="build-text" onclick={() => (buildOpen = !buildOpen)} aria-expanded={buildOpen} title={buildOpen ? "Show less" : "Show the whole build"}>
                        <span class="build-title"><strong>Build {shownBuild.n}</strong>{shownBuild.caption ? ` · ${shownBuild.caption}` : ""}</span>
                        {#if !buildOpen}
                            <span class="build-change" transition:slide={{ duration: ms(200), easing: cubicOut }}>
                                {change}{change && shownChecks ? " · " : ""}
                                {#if shownChecks}{@const bad = shownChecks.passed < shownChecks.total}<span class="check-count" class:warning={bad} class:ok={!bad} title={checkTip(shownChecks)}>{#if bad}<CircleAlert size={11} strokeWidth={2.4} />{:else}<Check size={11} strokeWidth={2.6} />{/if}{shownChecks.passed}/{shownChecks.total} checks</span>{/if}
                            </span>
                        {/if}
                        <span class="build-chev" aria-hidden="true"><ChevronRight size={13} strokeWidth={2.4} /></span>
                    </button>
                {/key}
                <div class="steps" role="group" aria-label="Build history" bind:this={stripEl}>
                    {#each builds as b (b.n)}
                        <button
                            class="step"
                            aria-label={`Build ${b.n}${checksText(b.checks)}`}
                            class:on={b === shownBuild}
                            class:past={b.n < shownBuild.n}
                            onclick={() => (viewing = b === latest ? null : b.n)}
                            title={`Build ${b.n}${b.caption ? ": " + b.caption : ""}\n${b.change}${checksText(b.checks)}`}
                            aria-pressed={b === shownBuild}
                            in:scale={{ start: 0.6, duration: ms(220) }}></button>
                    {/each}
                    {#if live}<span class="step next" title="Panda is working on the next build"></span>{/if}
                </div>
                {#if buildOpen}
                    <div class="build-detail" transition:slide={{ duration: ms(320), easing: cubicOut }}>
                        {#key shownBuild.n}
                            <div class="bd-inner" in:fade={{ duration: ms(160) }}>
                                {#if changedRows.length}
                                    <div class="bd-parts" class:more={changedRows.length > 2} onwheel={sideScroll}>
                                        {#each changedRows as r, i (r.part)}
                                            <div class="bd-part" in:fly={{ y: 12, delay: ms(60 + i * 80), duration: ms(320), easing: cubicOut }}>
                                                <div class="bd-pic">
                                                    {#if thumbs[r.part] || r.preview}<img src={thumbs[r.part] || r.preview} alt="" draggable="false" />{/if}
                                                </div>
                                                <span class="bd-name">{r.label}{#if r.status === "added"}<span class="bd-tag">new part</span>{:else if r.status === "removed"}<span class="bd-tag gone">removed</span>{/if}</span>
                                                {#if r.features.length}<span class="bd-what">{featureText(r.features)}</span>{/if}
                                            </div>
                                        {/each}
                                    </div>
                                {/if}
                                {#if sameRows.length}
                                    <p class="bd-same" in:fade={{ delay: ms(120 + changedRows.length * 70), duration: ms(240) }}>{listText(sameRows.map((r) => r.label))} unchanged</p>
                                {/if}
                                {#if shownChecks || (viewing == null && changedParts.length && canPick)}
                                    <div class="bd-foot" in:fade={{ delay: ms(160), duration: ms(240) }}>
                                        {#if shownChecks}
                                            {@const bad = shownChecks.total - shownChecks.passed}
                                            {@const C = 2 * Math.PI * 11}
                                            <svg class="ring" class:warning={bad} viewBox="0 0 30 30" aria-hidden="true">
                                                <circle class="track" cx="15" cy="15" r="11" />
                                                <circle class="arc" cx="15" cy="15" r="11" style:--len={(C * shownChecks.passed) / shownChecks.total} style:--c={C} />
                                            </svg>
                                            <span class="bd-checks">
                                                <span>{bad ? `${shownChecks.passed} of ${shownChecks.total} checks pass` : `All ${shownChecks.total} checks pass`}</span>
                                                {#if shownChecks.failing?.length}<span class="bd-fail">{listText(shownChecks.failing.slice(0, 3).map((c) => c.name))}</span>{/if}
                                            </span>
                                        {/if}
                                        {#if viewing == null && changedParts.length && canPick}
                                            <button class="bd-show" class:on={showChanges} onclick={() => (showChanges = !showChanges)} aria-pressed={showChanges}><GitCompareArrows size={13} />{showChanges ? "Hide on model" : "Show on model"}</button>
                                        {/if}
                                    </div>
                                {/if}
                            </div>
                        {/key}
                    </div>
                {/if}
            </div>
        {/if}

        {#if parts.length || planned.length}

            {#if selecting}
                <div class="pick-wrap" transition:fly={{ y: -14, duration: ms(260), easing: cubicOut }}>
                    <div class="pick-bar" role="status" aria-live="polite">
                        <span class="pick-icon" class:busy={pickState === "busy"} class:note={pickState === "note"} title={pickState === "busy" ? "Identifying…" : undefined}>
                            {#key pickState}
                                <span class="glyph" transition:scale={{ start: 0.5, duration: ms(200), easing: cubicOut }}>
                                    {#if pickState === "busy"}<LoaderCircle size={14} strokeWidth={2.2} class="spin" />
                                    {:else if pickState === "note"}<CircleAlert size={14} strokeWidth={2.2} />
                                    {:else}<MousePointer2 size={13} strokeWidth={2.3} />{/if}
                                </span>
                            {/key}
                        </span>
                        <span class="pick-text" style:width={messageWidth ? messageWidth + "px" : null}>
                            {#key pickMessage}
                                <span class="message" in:fly={{ y: 10, duration: ms(220), delay: ms(110), easing: cubicOut }} out:fly={{ y: -10, duration: ms(130) }}>{pickMessage}</span>
                            {/key}
                            <span class="message measure" aria-hidden="true" bind:offsetWidth={messageWidth}>{pickMessage}</span>
                        </span>
                        {#if pickState !== "note"}
                            <span class="pick-more" transition:slide={{ axis: "x", duration: ms(240), easing: cubicOut }}>
                                <span><kbd>Shift</kbd> adds more</span>
                            </span>
                        {/if}
                        {#if myPicks.length}
                            <span class="pick-count" transition:slide={{ axis: "x", duration: ms(240), easing: cubicOut }}>
                                <span class="chip">
                                    {#key myPicks.length}<span class="n" in:fly={{ y: 5, duration: ms(180) }}>{myPicks.length}</span>{/key}
                                    selected
                                    <button onclick={clearPicks} title="Clear selection" aria-label="Clear selection"><X size={11} strokeWidth={2.4} /></button>
                                </span>
                            </span>
                        {/if}
                        <button class="done" onclick={() => (ui.picking = false)} title="Stop selecting (Esc)">Done</button>
                    </div>
                </div>
            {/if}

            <div class="parts" class:folded={!partsOpen} class:away={selecting} inert={selecting}>
                <button class="parts-head" aria-expanded={partsOpen} onclick={() => (partsExpanded = !partsOpen)}><Layers size={13} />
                    {#if parts.length}{printed} part{printed === 1 ? "" : "s"}{refs ? ` · ${refs} reference` : ""}{planned.length ? ` · ${planned.length} still planned` : ""}
                    {:else}{planned.length} planned part{planned.length === 1 ? "" : "s"}{/if}
                    <span class="chev" class:open={partsOpen}><ChevronRight size={14} /></span>
                </button>
                {#if parts.some((p) => p.overflow)}
                    <div class="overflow" role="status">Layout exceeds the build volume</div>
                {/if}
                <div class="parts-list" class:withf={Object.values(featureMap).some((m) => m.features?.length)} inert={!partsOpen}>
                    {#each partSections as sec (sec.name)}
                        {@const all = sec.rows.flatMap((r) => r.names)}
                        {@const shut = grouped && sec.name && shutGroups.has(sec.name)}
                        {#if grouped && sec.name}
                            <div class="pgroup" class:off={all.every((n) => hidden.has(n))}>
                                <button class="pgroup-name" onclick={() => (shutGroups = shutGroups.has(sec.name) ? new Set([...shutGroups].filter((g) => g !== sec.name)) : new Set([...shutGroups, sec.name]))} aria-expanded={!shut}>
                                    <span class="chev" class:open={!shut}><ChevronRight size={12} /></span>{sec.name}<span class="pcount">{all.length}</span>
                                </button>
                                <button class="pgroup-eye" onclick={() => toggleAll(all)} onpointerenter={() => viewer?.setFocus(new Set(all))} onpointerleave={() => viewer?.setFocus(null)} title={all.every((n) => hidden.has(n)) ? "Show group" : "Hide group"} aria-label={`Show or hide ${sec.name}`}>
                                    {#if all.every((n) => hidden.has(n))}<EyeOff size={13} />{:else}<Eye size={13} />{/if}
                                </button>
                            </div>
                        {/if}
                        {#if !shut}
                            <div transition:slide={{ duration: ms(200), easing: cubicOut }}>
                                {#each sec.rows as { p, names } (p.name)}
                                    {@const off = names.every((n) => hidden.has(n))}
                                    {@const feats = featureMap[p.name]?.features}
                                    <div class="prow">
                                    <button class="part" class:nested={grouped && sec.name} class:off onclick={() => toggleAll(names)} aria-pressed={!off} title={off ? "Show part" : "Hide part"}>
                                        <img class="preview" src={p.preview} alt="" draggable="false" />
                                        <span class="ptext">
                                            <span class="pname" title={names.join(", ")}>{names.length > 1 ? partLabel(p).replace(/[\s_-]*\d+$/, "") : partLabel(p)}{#if names.length > 1}<span class="reftag">×{names.length}</span>{/if}{#if p.reference}<span class="reftag">reference</span>{/if}</span>
                                            <span class="dims">{p.info.size.map(fmt).join(" × ")} mm</span>
                                        </span>
                                        {#if off}<EyeOff size={13} />{:else}<Eye size={13} />{/if}
                                    </button>
                                    {#if feats?.length}
                                        <button class="fchev" class:open={openParts.has(p.name)} onclick={() => toggleFeatures(p.name)} aria-expanded={openParts.has(p.name)} title={openParts.has(p.name) ? "Hide features" : `Show its ${feats.length} features`} aria-label={`Features of ${partLabel(p)}`}><ChevronRight size={13} /></button>
                                    {/if}
                                    </div>
                                    {#if feats?.length && openParts.has(p.name)}
                                        {@const partial = feats.some((f) => f.cached) && feats.some((f) => !f.cached)}
                                        <ul class="features" class:nested={grouped && sec.name} transition:slide={{ duration: ms(180), easing: cubicOut }}>
                                            {#each feats as f, i (f.name)}
                                                <li>
                                                    <button class="feature" onpointerenter={() => featureHover(p.name, f.name)} onpointerleave={featureLeave} onfocus={() => featureHover(p.name, f.name)} onblur={featureLeave} onclick={() => featurePick(p.name, f.name)} title={featureTitle(f, featureMap[p.name].file)} disabled={!canPick}>
                                                        <span class="fstep">{i + 1}</span>
                                                        <span class="fname">{f.name.replace(/_/g, " ")}</span>
                                                        {#if partial && !f.cached}<span class="fbadge">rebuilt</span>{/if}
                                                        {#if f.faces === 0}<span class="fbadge warn" title="This feature left no faces on the part: it may have done nothing">no faces</span>{/if}
                                                    </button>
                                                </li>
                                            {/each}
                                        </ul>
                                    {/if}
                                {/each}
                            </div>
                        {/if}
                    {/each}
                    {#each planned as p (p.name)}
                        <div class="part planned" title="Planned: Panda has not built this part yet">
                            <span class="preview ghostbox"><Box size={18} strokeWidth={1.6} /></span>
                            <span class="ptext">
                                <span class="pname">{p.label || partLabel({ name: p.name, reference: p.reference, info: {} })}<span class="reftag">{p.reference ? "reference" : "planned"}</span></span>
                                <span class="dims">≈ {p.size.map(fmt).join(" × ")} mm</span>
                            </span>
                        </div>
                    {/each}
                </div>
            </div>
        {/if}
    </div>
</div>

{#if unitMenu}
    <Menu {...unitMenu} onclose={() => (unitMenu = null)}
        items={lengthUnits.map((option) => ({
            label: `${option.label} (${option.symbol})`,
            role: "menuitemradio",
            checked: option === unit,
            onclick: () => (unit = option),
        }))} />
{/if}

<style>
    .mount { position:absolute; transform:translate(-50%,-50%); width:14px; height:14px; border-radius:50%; background:#ff722d; border:2px solid white; box-shadow:0 0 0 5px #ff722d55,0 2px 5px #0004; pointer-events:none; }
    .location { position:absolute; left:50%; transform:translateX(-50%); top:65px; background:var(--raised); box-shadow:var(--shadow); z-index:2; }
    .model {
        position: relative;
        flex: 1;
        min-height: 0;
        background: var(--viewer-bg);
        --panel-width: min(330px, 48%);
    }
    .workspace {
        position: absolute;
        inset: 0;
        container: model / inline-size;
        transition: right 240ms var(--ease);
    }
    .workspace.side {
        right: calc(var(--panel-width) + 14px);
    }
    .workspace.side .look {
        display: none;
    }
    .canvas {
        position: absolute;
        inset: 0;
        opacity: 0;
        transition: opacity 0.5s var(--ease);
    }
    .canvas.ready {
        opacity: 1;
    }
    .canvas :global(canvas) {
        width: 100%;
        height: 100%;
        display: block;
        outline: none;
    }
    .hint {
        position: absolute;
        left: 50%;
        bottom: 22px;
        transform: translateX(-50%);
        height: 32px;
        padding: 0 16px;
        display: flex;
        align-items: center;
        border-radius: 999px;
        background: var(--raised);
        backdrop-filter: blur(12px);
        border: 1px solid var(--line);
        color: var(--muted);
        font-size: 12.5px;
        white-space: nowrap;
        pointer-events: none;
        animation: rise 0.5s var(--ease);
    }
    .toolbar {
        position: absolute;
        left: 14px;
        right: 14px;
        top: 14px;
        display: flex;
        gap: 8px;
        align-items: flex-start;
        justify-content: space-between;
        pointer-events: none;
        animation: rise 0.4s var(--ease);
    }
    .toolbar > * {
        pointer-events: auto;
    }
    .grow {
        flex: 1;
    }
    .instructions {
        position: absolute;
        inset: 60px 14px auto;
        display: flex;
        flex-direction: column-reverse;
        align-items: center;
        gap: 8px;
        pointer-events: none;
        z-index: 2;
    }
    .section-card {
        pointer-events: auto;
        max-width: 100%;
        display: flex;
        align-items: center;
        gap: 8px;
        padding: 4px 6px 4px 4px;
        border-radius: 999px;
        background: var(--raised);
        backdrop-filter: blur(14px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow);
        z-index: 3;
    }
    .section-card :global(.segmented.sm button) {
        width: 26px;
        justify-content: center;
        padding: 0;
    }
    .section-card input[type="range"] {
        width: 150px;
        min-width: 32px;
        accent-color: var(--accent);
    }
    .section-at {
        white-space: nowrap;
        font-family: var(--mono);
        font-size: 11.5px;
        color: var(--muted);
    }
    .measure-wrap {
        max-width: 100%;
    }
    .measure-wrap:has(.ruler) { width: min(288px, 100%); }
    .measure-bar {
        animation: fade 160ms var(--ease);
        transition: color 150ms;
        pointer-events: auto;
        display: flex;
        align-items: center;
        flex-wrap: wrap;
        gap: 8px;
        max-width: 680px;
        min-height: 40px;
        padding: 6px 6px 6px 14px;
        border-radius: 14px;
        background: var(--raised);
        backdrop-filter: blur(14px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow);
        font-size: 12.5px;
        color: var(--text);
    }
    .measure-bar.warn {
        color: var(--warn);
    }
    .measure-bar strong {
        font-family: var(--mono);
        font-weight: 650;
    }
    .measure-bar .muted {
        color: var(--muted);
    }
    .measure-bar .done {
        margin-left: auto;
    }
    .measure-bar.ruler {
        flex-wrap: nowrap;
        gap: 8px;
        padding: 8px;
        border-radius: 16px;
    }
    .ruler-icon {
        display: grid;
        place-items: center;
        flex: none;
        width: 34px;
        height: 34px;
        border-radius: 10px;
        background: #f0802e1a;
        color: #ef7925;
    }
    .readout {
        font-size: 13px;
        font-weight: 550;
        white-space: nowrap;
    }
    .readout strong {
        font: 700 23px/1.1 var(--sans);
        font-variant-numeric: tabular-nums;
        letter-spacing: -0.035em;
    }
    .unit {
        display: flex;
        align-items: center;
        justify-content: center;
        gap: 4px;
        min-width: 44px;
        height: 30px;
        padding: 0 5px;
        border-radius: 9px;
        font-size: 14px;
        font-weight: 600;
        color: var(--text-2);
    }
    .unit:hover, .unit[aria-expanded="true"] { background: var(--accent-bg); }
    .unit :global(svg) { color: var(--muted); }
    @container model (max-width: 310px) {
        .ruler-icon { display: none; }
        .readout strong { font-size: 19px; }
    }
    .ruler .done {
        border-radius: 10px;
        background: var(--accent-bg);
        color: var(--text);
    }
    .ruler .done:hover { background: var(--line-2); }
    .dimensions {
        position: absolute;
        inset: 0;
        pointer-events: none;
        fill: #f0802e;
        stroke: #f0802e;
        filter: drop-shadow(0 1px 2px #0005);
    }
    .dimensions .preview { stroke-dasharray: 6 4; }
    .measure-label.vertical {
        transform: translate(16px, -50%);
    }
    .measure-label.target {
        transform: translate(-50%, 18px);
        background: var(--raised);
        color: var(--text);
        font: 600 12px var(--sans);
    }
    .measure-label {
        transform: translate(-50%, calc(-100% - 16px));
        box-shadow: var(--shadow-sm);
        animation: fade 140ms var(--ease);
        position: absolute;
        padding: 4px 9px;
        border-radius: 7px;
        background: var(--accent);
        color: var(--on-accent);
        font-family: var(--mono);
        font-size: 11.5px;
        font-weight: 650;
        pointer-events: none;
        z-index: 1;
        white-space: nowrap;
    }
    .tools {
        display: flex;
        gap: 3px;
        padding: 3px;
        border-radius: 999px;
        background: var(--raised);
        backdrop-filter: blur(12px);
        box-shadow: var(--shadow-sm);
    }
    .tool {
        position: relative;
        display: grid;
        place-items: center;
        width: 28px;
        height: 28px;
        flex: none;
        border-radius: 50%;
        color: var(--text-2);
    }
    .tool, .done, .pgroup-eye, .parts-head, .look-head button {
        transition: color 150ms, background-color 150ms, scale 160ms var(--ease);
    }
    .tool:active, .done:active, .pgroup-eye:active { scale: .9; }
    .section-card .tool :global(svg) { transition: rotate 220ms var(--ease); }
    .section-card .tool[aria-pressed="true"] :global(svg) { rotate: 180deg; }
    .tool:hover {
        color: var(--text);
        background: var(--bg-2);
    }
    .tool.on {
        background: var(--accent);
        color: var(--on-accent);
    }
    .divider {
        align-self: center;
        margin: 0 2px;
        width: 1px;
        height: 16px;
        background: var(--line-2);
    }
    .float :global(.segmented) {
        background: var(--raised);
        backdrop-filter: blur(12px);
        box-shadow: var(--shadow-sm);
    }
    /* Controls that step aside while selecting, and come back after. */
    .float {
        transition: opacity 0.26s var(--ease), transform 0.32s var(--ease), visibility 0s linear 0s;
    }
    .float.away, .parts.away {
        opacity: 0;
        visibility: hidden;
        pointer-events: none;
        transition: opacity 0.2s var(--ease), transform 0.28s var(--ease), visibility 0s linear 0.28s;
    }
    .float.away { transform: translateY(-8px); }
    .parts.away { transform: translateY(12px); }
    .pick-wrap {
        position: absolute;
        left: 0;
        right: 0;
        top: 14px;
        display: flex;
        justify-content: center;
        pointer-events: none;
    }
    .pick-bar {
        pointer-events: auto;
        display: flex;
        align-items: center;
        height: 38px;
        padding: 0 4px 0 5px;
        border-radius: 999px;
        background: var(--raised);
        backdrop-filter: blur(12px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow-sm);
        color: var(--text);
        font-size: 13px;
        white-space: nowrap;
    }
    .pick-icon {
        position: relative;
        display: grid;
        flex: none;
        width: 28px;
        height: 28px;
        border-radius: 50%;
        background: var(--accent);
        color: var(--on-accent);
        transition: background 0.24s var(--ease), color 0.24s var(--ease);
    }
    .pick-icon.busy { background: var(--bg-3); color: var(--text); }
    .pick-icon.note { background: var(--warn-bg); color: var(--warn); }
    .pick-icon .glyph {
        grid-area: 1 / 1;
        display: grid;
        place-items: center;
    }
    /* Old and new messages share one cell while they cross; the cell's width follows the new one. */
    .pick-text {
        position: relative;
        display: grid;
        margin-left: 9px;
        overflow: hidden;
        transition: width 0.28s var(--ease);
    }
    .message {
        grid-area: 1 / 1;
        font-weight: 560;
        line-height: 38px;
    }
    .measure {
        position: absolute;
        visibility: hidden;
    }
    .pick-more, .pick-count {
        display: flex;
        overflow: hidden;
    }
    .pick-more > span {
        margin-left: 10px;
        padding-left: 10px;
        border-left: 1px solid var(--line-2);
        color: var(--muted);
        font-size: 12.5px;
        line-height: 16px;
    }
    kbd {
        display: inline-block;
        margin-right: 3px;
        padding: 0 5px;
        border: 1px solid var(--line-2);
        border-bottom-width: 2px;
        border-radius: 5px;
        font-family: inherit;
        font-size: 11px;
        font-weight: 600;
        line-height: 15px;
        color: var(--text-2);
        background: var(--bg-1);
    }
    .chip {
        display: flex;
        align-items: center;
        gap: 4px;
        height: 26px;
        margin-left: 10px;
        padding: 0 3px 0 10px;
        border-radius: 999px;
        background: color-mix(in srgb, var(--text) 7%, transparent);
        color: var(--text-2);
        font-size: 12.5px;
        font-weight: 560;
    }
    .chip .n {
        display: inline-block;
        min-width: 1ch;
        color: var(--text);
        font-variant-numeric: tabular-nums;
    }
    .chip button {
        display: grid;
        place-items: center;
        width: 20px;
        height: 20px;
        border-radius: 50%;
        color: var(--muted);
        transition: background 0.15s, color 0.15s;
    }
    .chip button:hover { background: color-mix(in srgb, var(--text) 10%, transparent); color: var(--text); }
    .done {
        flex: none;
        height: 30px;
        margin-left: 8px;
        padding: 0 14px;
        border-radius: 999px;
        background: var(--accent);
        color: var(--on-accent);
        font-size: 12.5px;
        font-weight: 600;
    }
    .find {
        padding: 6px 10px;
        border-radius: 999px;
        font-weight: 600;
        background: var(--accent-bg);
    }
    .find:hover { background: var(--line-2); }
    .done:hover { background: var(--accent-hover); }
    .parts {
        position: absolute;
        left: 14px;
        bottom: 14px;
        max-width: calc(100% - 28px);
        width: 264px;
        background: var(--raised);
        backdrop-filter: blur(12px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow);
        border-radius: 18px;
        padding: 8px;
        max-height: 50%;
        display: flex;
        flex-direction: column;
        overflow: clip;
        interpolate-size: allow-keywords;
        transition: width 240ms var(--ease), padding 200ms var(--ease), border-radius 200ms var(--ease),
            opacity 200ms, transform 240ms var(--ease), visibility 0s;
        animation: rise 240ms var(--ease);
    }
    /* The header alone determines the closed width, even while rows are fading. */
    .parts-list {
        min-height: 0;
        contain: inline-size;
        height: auto;
        overflow: auto;
        scrollbar-width: thin;
        transition: height 240ms var(--ease), opacity 160ms ease-out;
    }
    .folded .parts-list {
        height: 0;
        opacity: 0;
        overflow: hidden;
        transition: height 220ms var(--ease), opacity 100ms ease-out;
    }
    .parts.folded {
        width: fit-content;
        border-radius: 24px;
        padding: 3px;
    }
    .parts-head {
        width: 100%;
        min-height: 30px;
        flex: none;
        border-radius: 10px;
        display: flex;
        align-items: center;
        gap: 6px;
        font-weight: 600;
        padding: 0 8px;
        font-size: 12.5px;
        color: var(--text);
    }
    .folded .parts-head {
        border-radius: 999px;
    }
    .parts-head:hover {
        background: var(--accent-bg);
    }
    .parts-head .chev {
        transition: transform 220ms var(--ease);
        display: grid;
        margin-left: auto;
        color: var(--muted);
    }
    .parts-head .chev.open {
        transform: rotate(90deg);
    }
    .overflow {
        color: var(--warn);
        background: var(--warn-bg);
        padding: 5px 8px;
        border-radius: 8px;
        font-size: 12px;
    }
    .part {
        display: flex;
        align-items: center;
        gap: 12px;
        width: 100%;
        padding: 6px 12px 6px 6px;
        border-radius: 14px;
        color: var(--muted);
        text-align: left;
        transition:
            background 0.15s,
            opacity 0.2s;
    }
    .part:hover {
        background: var(--accent-bg);
    }
    .part.off {
        opacity: 0.45;
    }
    .part.nested {
        padding-left: 14px;
    }
    .prow {
        position: relative;
    }
    .tool-count {
        position: absolute;
        top: 1px;
        right: 1px;
        min-width: 13px;
        height: 13px;
        padding: 0 3px;
        border-radius: 999px;
        font: 600 9px/13px var(--mono);
        text-align: center;
        color: #fff;
        background: #f59e0b;
    }
    .changes-card {
        animation: fade 160ms var(--ease);
        pointer-events: auto;
        display: flex;
        flex-direction: column;
        gap: 4px;
        max-width: 680px;
        padding: 6px 6px 10px 14px;
        border-radius: 14px;
        background: var(--raised);
        backdrop-filter: blur(14px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow);
        font-size: 12.5px;
    }
    .changes-head {
        display: flex;
        align-items: center;
        gap: 8px;
        min-height: 28px;
    }
    .changes-head > span {
        flex: 1;
    }
    .change-row {
        display: flex;
        align-items: baseline;
        gap: 8px;
        padding-right: 8px;
    }
    .change-row.same {
        opacity: 0.6;
    }
    .change-dot {
        flex: none;
        width: 7px;
        height: 7px;
        border-radius: 50%;
        translate: 0 -1px;
    }
    /* Parts with features get a chevron in its own column; every row keeps room
       for it so the eyes line up. */
    .withf .part {
        padding-right: 40px;
    }
    .fchev {
        position: absolute;
        right: 9px;
        top: 50%;
        translate: 0 -50%;
        display: grid;
        place-items: center;
        width: 22px;
        height: 22px;
        border-radius: 7px;
        color: var(--muted);
        transition: background 0.15s, color 0.15s;
    }
    .fchev:hover {
        background: var(--bg-2);
        color: var(--text);
    }
    .fchev :global(svg) {
        transition: transform 200ms var(--ease);
    }
    .fchev.open :global(svg) {
        transform: rotate(90deg);
    }
    .features {
        list-style: none;
        margin: 0 0 4px;
        padding: 0 0 0 52px;
        position: relative;
    }
    .features.nested {
        padding-left: 60px;
    }
    .features::before {
        content: "";
        position: absolute;
        left: 40px;
        top: 2px;
        bottom: 6px;
        width: 1px;
        background: var(--line-2);
    }
    .features.nested::before {
        left: 48px;
    }
    .feature {
        display: flex;
        align-items: center;
        gap: 8px;
        width: 100%;
        min-height: 26px;
        padding: 3px 10px 3px 6px;
        border-radius: 9px;
        text-align: left;
        font-size: 12px;
        color: var(--text-2);
        transition: background 0.15s, color 0.15s;
    }
    .feature:hover:not(:disabled),
    .feature:focus-visible {
        background: var(--accent-bg);
        color: var(--text);
    }
    .feature:disabled {
        cursor: default;
    }
    .fstep {
        flex: none;
        min-width: 14px;
        font: 500 10.5px var(--mono);
        color: var(--muted);
        text-align: right;
    }
    .fname {
        flex: 1;
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        font-weight: 550;
    }
    .fbadge {
        flex: none;
        padding: 1px 6px;
        border-radius: 999px;
        font-size: 10.5px;
        font-weight: 600;
        color: var(--accent);
        background: var(--accent-bg);
    }
    .fbadge.warn {
        color: var(--warn);
        background: var(--warn-bg);
    }
    .pgroup {
        transition: opacity 160ms;
        display: flex;
        align-items: center;
        gap: 4px;
        padding: 0 12px 0 4px;
        margin-top: 2px;
        color: var(--muted);
    }
    .pgroup.off {
        opacity: 0.5;
    }
    .pgroup-name {
        flex: 1;
        display: flex;
        align-items: center;
        gap: 4px;
        min-height: 28px;
        font-size: 12px;
        font-weight: 600;
        color: var(--text);
        text-align: left;
    }
    .pgroup .chev {
        display: inline-grid;
        transition: transform 0.18s var(--ease);
    }
    .pgroup .chev.open {
        transform: rotate(90deg);
    }
    .pcount {
        margin-left: 4px;
        font-weight: 500;
        color: var(--muted);
    }
    .pgroup-eye {
        display: grid;
        place-items: center;
        width: 24px;
        height: 24px;
        border-radius: 8px;
        color: var(--muted);
    }
    .pgroup-eye:hover {
        background: var(--accent-bg);
    }
    .preview {
        width: 34px;
        height: 32px;
        object-fit: contain;
        flex: none;
        filter: drop-shadow(0 2px 1px rgb(0 0 0 / 0.10));
    }
    .ptext {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
        gap: 1px;
    }
    .pname {
        display: flex;
        align-items: center;
        gap: 7px;
        color: var(--text);
        font-size: 13px;
        font-weight: 600;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .reftag {
        font-size: 10.5px;
        font-weight: 500;
        padding: 1px 7px;
        border-radius: 999px;
        background: var(--bg-2);
        color: var(--muted);
    }
    .dims {
        font-family: var(--mono);
        font-size: 11px;
        white-space: nowrap;
    }
    .part.planned:hover {
        background: none;
    }
    .ghostbox {
        display: grid;
        place-items: center;
        border: 1.5px dashed var(--line-2);
        border-radius: 10px;
        color: var(--muted);
        filter: none;
    }
    /* Floating cards on the canvas share one look. */
    .builds, .look {
        position: absolute;
        background: var(--raised);
        backdrop-filter: blur(12px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow);
    }
    .builds {
        right: 14px;
        bottom: 14px;
        width: min(380px, calc(100% - 300px));
        transition:
            bottom 240ms var(--ease),
            width 280ms var(--ease),
            box-shadow 280ms var(--ease);
        border-radius: 16px;
        padding: 9px 12px;
        display: grid;
        grid-template-columns: minmax(0, 1fr) 36%;
        align-items: center;
        gap: 8px;
    }
    .builds.stack {
        bottom: calc(50% + 24px);
    }
    .builds:has(.build-detail) {
        width: min(460px, calc(100% - 300px));
        box-shadow: var(--shadow-lg);
    }
    .build-text {
        animation: state-in 180ms var(--ease);
        position: relative;
        display: flex;
        flex-direction: column;
        gap: 2px;
        min-width: 0;
        padding: 2px 18px 2px 4px;
        margin: -2px 0 -2px -4px;
        border-radius: 9px;
        text-align: left;
        transition: background 0.15s;
    }
    .build-text:hover {
        background: var(--accent-bg);
    }
    .build-chev {
        position: absolute;
        right: 3px;
        top: 50%;
        translate: 0 -50%;
        display: grid;
        color: var(--muted);
        transition: transform 260ms var(--ease), color 0.15s;
    }
    .build-text:hover .build-chev {
        color: var(--text);
    }
    .build-text[aria-expanded="true"] .build-chev {
        transform: rotate(-90deg);
    }
    .builds:has(.build-detail) .build-title {
        white-space: normal;
        line-height: 1.4;
    }
    .build-detail {
        grid-column: 1 / -1;
        min-width: 0;
    }
    .bd-inner {
        display: flex;
        flex-direction: column;
        gap: 10px;
        padding: 12px 0 4px;
        border-top: 1px solid var(--line);
    }
    .builds:has(.build-detail) {
        grid-template-columns: minmax(0, 1fr);
        gap: 6px;
        padding: 12px 14px;
    }
    .bd-parts {
        display: flex;
        gap: 10px;
        overflow-x: auto;
        scroll-snap-type: x mandatory;
        scrollbar-width: none;
    }
    .bd-parts.more {
        mask-image: linear-gradient(to right, #000 calc(100% - 28px), transparent);
    }
    .bd-part {
        flex: 0 0 140px;
        display: flex;
        flex-direction: column;
        gap: 2px;
        min-width: 0;
        scroll-snap-align: start;
    }
    .bd-pic {
        height: 100px;
        margin-bottom: 6px;
        border-radius: 12px;
        background: var(--viewer-bg);
        border: 1px solid var(--line);
        overflow: hidden;
    }
    .bd-pic img {
        width: 100%;
        height: 100%;
        object-fit: contain;
        padding: 8px;
        box-sizing: border-box;
        animation: pic-in 500ms var(--ease) both;
    }
    @keyframes pic-in {
        from {
            opacity: 0;
            transform: scale(1.12);
        }
    }
    .bd-name {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 13px;
        font-weight: 650;
        color: var(--text);
    }
    .bd-tag {
        padding: 1px 7px;
        border-radius: 999px;
        font-size: 10.5px;
        font-weight: 600;
        color: #fff;
        background: var(--ok);
    }
    .bd-tag.gone {
        background: var(--bad);
    }
    .bd-what {
        font-size: 12px;
        color: var(--text-2);
    }
    .bd-same {
        margin: 0;
        font-size: 12px;
        color: var(--muted);
    }
    .bd-foot {
        display: flex;
        align-items: center;
        gap: 10px;
        padding-top: 10px;
        border-top: 1px solid var(--line);
    }
    .ring {
        flex: none;
        width: 26px;
        height: 26px;
        transform: rotate(-90deg);
    }
    .ring circle {
        fill: none;
        stroke-width: 4;
    }
    .ring .track {
        stroke: var(--bg-3);
    }
    .ring .arc {
        stroke: var(--ok);
        stroke-linecap: round;
        stroke-dasharray: var(--len) var(--c);
        animation: ring-in 700ms var(--ease) 200ms both;
    }
    .ring.warning .arc {
        stroke: var(--warn);
    }
    @keyframes ring-in {
        from {
            stroke-dasharray: 0 var(--c);
        }
    }
    .bd-checks {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
        gap: 1px;
        font-size: 12.5px;
        font-weight: 600;
        color: var(--text);
    }
    .bd-fail {
        font-size: 11.5px;
        font-weight: 500;
        color: var(--warn);
    }
    .bd-show {
        flex: none;
        margin-left: auto;
        display: inline-flex;
        align-items: center;
        gap: 6px;
        padding: 6px 11px;
        border-radius: 999px;
        font-size: 12px;
        font-weight: 600;
        color: var(--text);
        border: 1px solid var(--line-2);
        transition: background 0.15s, color 0.15s, border-color 0.15s;
    }
    .bd-show:hover {
        background: var(--accent-bg);
    }
    .bd-show.on {
        color: var(--on-accent);
        background: var(--accent);
        border-color: var(--accent);
    }
    @media (prefers-reduced-motion: reduce) {
        .bd-pic img,
        .ring .arc {
            animation: none;
        }
    }
    .build-title, .build-change {
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .build-title {
        font-size: 12.5px;
        color: var(--text);
    }
    .build-change {
        font-size: 11.5px;
        color: var(--muted);
    }
    .check-count {
        display: inline-flex;
        align-items: center;
        gap: 3px;
        vertical-align: -1px;
        font-variant-numeric: tabular-nums;
        cursor: default;
    }
    .build-change .warning {
        color: var(--warn);
    }
    .build-change .ok {
        color: var(--ok);
    }
    .steps {
        display: flex;
        overflow-x: auto;
        scrollbar-width: none;
    }
    .step {
        flex: 1 0 20px;
        display: grid;
        align-items: center;
        height: 28px;
        padding: 0 2px;
        outline-offset: -2px;
        border-radius: 6px;
    }
    .step::before {
        content: "";
        height: 5px;
        border-radius: 999px;
        background: var(--bg-3);
        transition: background 0.18s, transform 0.18s var(--ease);
    }
    .step.past::before {
        background: var(--muted);
    }
    .step.on::before, button.step:hover::before {
        background: var(--accent);
        transform: scaleY(1.4);
    }
    .step.next::before {
        background: var(--muted);
        animation: pulse 1.4s infinite;
    }
    .earlier {
        grid-column: 1 / -1;
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 12px;
        font-weight: 600;
        color: var(--text);
    }
    .earlier:hover { text-decoration: underline; }
    .look {
        right: 14px;
        top: 132px;
        width: 230px;
        border-radius: 16px;
        padding: 8px;
        display: flex;
        flex-direction: column;
        gap: 7px;
    }
    .look-head {
        display: flex;
        align-items: center;
        gap: 6px;
        font-size: 11.5px;
        color: var(--muted);
        padding: 0 2px 0 4px;
    }
    .look-head span {
        flex: 1;
        min-width: 0;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .look-head button {
        display: grid;
        place-items: center;
        width: 22px;
        height: 22px;
        border-radius: 50%;
        color: var(--muted);
    }
    .look-head button:hover {
        background: var(--bg-2);
        color: var(--text);
    }
    .look :global(.look-img) {
        width: 100%;
        aspect-ratio: 4 / 3;
    }
    @container model (max-width: 719px) {
        .builds { width: min(365px, calc(100% - 160px)); }
        .parts.folded { max-width: 122px; }
        .look { display: none; }
    }
    @container model (max-width: 570px) {
        .toolbar { flex-wrap: wrap; }
        .toolbar :global(.widget) { position: absolute; right: 0; top: 0; scale: .72; transform-origin: top right; }
        .tools { order: 1; }
        .toolbar .grow { flex-basis: 100%; height: 0; }
        .instructions { top: 108px; }
        .section-card { gap: 4px; }
        .section-card input[type="range"] { width: 80px; }
    }
    @container model (max-width: 310px) {
        .section-card { flex-wrap: wrap; justify-content: center; padding: 6px 18px; }
    }
    @container model (max-width: 520px) {
        .builds { width: calc(100% - 28px); bottom: 62px; }
        .builds.stack { bottom: calc(50% + 24px); }
        .toolbar :global(.widget) { scale: .54; }
    }
</style>
