<script>
    import { onMount } from "svelte";
    import { flip } from "svelte/animate";
    import { cubicOut } from "svelte/easing";
    import { prefersReducedMotion } from "svelte/motion";
    import WorkingDots from "./WorkingDots.svelte";
    import {
        CircleHelp, Settings, Plus, Search, Star, PanelTop, LayoutGrid, List, MoreHorizontal, Pencil, Copy, FolderOpen, Trash2,
        Box, ExternalLink, X, ArrowUpRight, ChevronDown, Clock3, CalendarPlus, ArrowDownAZ, Upload,
    } from "@lucide/svelte";
    import Logo from "./Logo.svelte";
    import ObjectGlyph from "./ObjectGlyph.svelte";
    import Segmented from "./Segmented.svelte";
    import Menu from "./Menu.svelte";
    import RenameDialog from "./RenameDialog.svelte";
    import { ui } from "./ui.svelte.js";
    import { themeOf } from "./theme-color.js";
    import planter from "../assets/templates/planter.png";
    import stand from "../assets/templates/stand.png";
    import gear from "../assets/templates/gear.png";
    import tray from "../assets/templates/tray.png";
    import WindowControls from "./WindowControls.svelte";
    import RuntimeSetup from "./RuntimeSetup.svelte";

    let { projects, openIds, running, info, heroId, ontutorial, onopen, oncreate, onimport, onnew, onchanged, notify } = $props();
    // An installed build sets up Python and the CAD packages from here on first launch.
    const needsRuntime = $derived(!!info?.runtime?.installable && (info.runtime.installing || !info.runtime.installed || !info.runtime.current));
    let query = $state("");
    let view = $state(localStorage.getItem("driveView") || "grid");
    let sort = $state(localStorage.getItem("driveSort") || "recent");
    let menu = $state(null);
    let renaming = $state(null); // the design being renamed in the dialog
    let creating = $state("");
    let importInput = $state();

    // Import: other tools' 3D files become a new design right away, with no chat turn.
    const IMPORT_EXT = /\.(step|stp|iges|igs|brep|brp|fcstd|stl|3mf|obj|ply|glb|gltf|off)$/i;
    const IMPORT_ACCEPT = ".step,.stp,.iges,.igs,.brep,.brp,.fcstd,.stl,.3mf,.obj,.ply,.glb,.gltf,.off";
    const IMPORT_TYPES = "STEP, IGES, BREP, FreeCAD, STL, 3MF, OBJ, PLY, glTF or OFF";
    const MAX_IMPORT = 50 * 1024 * 1024;

    // Starter designs: each card hands Panda a prompt for a new design.
    const templates = [
        { id: "planter", name: "Fluted planter", img: planter, tint: "#fce8da", hue: 0, theme: "#e8823a",
          prompt: "Design a fluted cylindrical planter, about 80 mm in diameter and 70 mm tall, with 40 rounded vertical flutes around the outside, a 2.5 mm wall, a 3 mm floor and a 9 mm drainage hole." },
        { id: "stand", name: "Phone stand", img: stand, tint: "#e2ebfa", hue: 195, theme: "#4f7fe0",
          prompt: "Design a phone stand, 68 mm wide, with a reclined back about 90 mm tall, a front lip and a 15 mm slot that holds a phone in a case. Round all edges." },
        { id: "gear", name: "Spur gear", img: gear, tint: "#e4f1e9", hue: 128, theme: "#33a36b",
          prompt: "Design a spur gear with 20 teeth, about 84 mm across, 12 mm thick, with a raised hub, a 12 mm bore and six lightening holes." },
        { id: "tray", name: "Desk organizer", img: tray, tint: "#eee7fa", hue: 240, theme: "#8b62d9",
          prompt: "Design a desk organizer tray, 140 × 86 × 30 mm with rounded corners: one long compartment on the left and two smaller compartments stacked on the right." },
    ];

    const views = [
        { id: "grid", title: "Grid view", icon: LayoutGrid },
        { id: "list", title: "List view", icon: List },
    ];
    const sorts = [
        { id: "recent", label: "Last modified", icon: Clock3 },
        { id: "created", label: "Date created", icon: CalendarPlus },
        { id: "name", label: "Name", icon: ArrowDownAZ },
    ];
    const sortLabel = $derived(sorts.find((s) => s.id === sort)?.label ?? "Last modified");

    const searching = $derived(!!query.trim());
    const shown = $derived.by(() => {
        const q = query.trim().toLowerCase();
        const list = projects.filter((p) => !q || p.title.toLowerCase().includes(q));
        if (sort === "name") return [...list].sort((a, b) => a.title.localeCompare(b.title));
        if (sort === "created") return [...list].sort((a, b) => (b.created || 0) - (a.created || 0));
        return [...list].sort((a, b) => b.updated - a.updated);
    });
    // Starred designs get their own section above My designs; a search shows one list of everything.
    const starred = $derived(searching ? [] : shown.filter((p) => p.starred));
    const others = $derived(searching ? shown : shown.filter((p) => !p.starred));

    // Starring moves a card between the sections: it flies from its old spot to its new
    // one while the cards it leaves and joins slide into place (flip). Motion runs only
    // right after a star is toggled, so loading, searching and leaving the page stay instant.
    let moving = $state(false);
    let moveTimer;
    let settled = $state(false); // the cards' entrance animation has finished
    onMount(() => {
        const t = setTimeout(() => (settled = true), 900);
        return () => (clearTimeout(t), clearTimeout(moveTimer));
    });
    const MOVE_MS = 520;
    const motion = () => moving && !prefersReducedMotion.current;
    const departed = new Map(); // design id -> where its card was
    const flipIf = (node, rects, params) => flip(node, rects, { ...params, duration: motion() ? MOVE_MS : 0, easing: cubicOut });
    // The card leaving a section hides at once: the arriving copy is the one that moves.
    function sendIf(node, { key }) {
        if (!motion()) return { duration: 0 };
        departed.set(key, node.getBoundingClientRect());
        return { duration: 1, css: () => "opacity: 0" };
    }
    function receiveIf(node, { key }) {
        if (!motion()) return { duration: 0 };
        // Deferred, so the leaving card has been measured and the new layout is in place.
        return () => {
            const from = departed.get(key);
            departed.delete(key);
            if (!from) return { duration: 0 };
            const to = node.getBoundingClientRect();
            const dx = from.left - to.left, dy = from.top - to.top;
            const sx = from.width / to.width, sy = from.height / to.height;
            return {
                duration: MOVE_MS,
                easing: cubicOut,
                css: (t, u) => `position: relative; z-index: 5; transform-origin: 0 0; transform: translate(${u * dx}px, ${u * dy}px) scale(${t + u * sx}, ${t + u * sy});`,
            };
        };
    }

    // The Starred section opens and closes by its height, without clipping the card flying in or out.
    function grow(node) {
        if (!motion()) return { duration: 0 };
        const h = node.offsetHeight;
        const mb = parseFloat(getComputedStyle(node).marginBottom) || 0;
        // --open fades the heading, so it never sits on top of My designs while the height changes.
        return { duration: MOVE_MS, easing: cubicOut, css: (t) => `height:${t * h}px;margin-bottom:${t * mb}px;--open:${(t * t).toFixed(3)};` };
    }

    $effect(() => localStorage.setItem("driveView", view));
    $effect(() => localStorage.setItem("driveSort", sort));

    function ago(t) {
        const s = (Date.now() - t) / 1000;
        if (s < 60) return "just now";
        const unit = (n, word) => `${n} ${word}${n === 1 ? "" : "s"} ago`;
        if (s < 3600) return unit(Math.floor(s / 60), "minute");
        if (s < 86400) return unit(Math.floor(s / 3600), "hour");
        if (s < 86400 * 7) return unit(Math.floor(s / 86400), "day");
        return new Date(t).toLocaleDateString(undefined, { month: "short", day: "numeric", year: new Date(t).getFullYear() === new Date().getFullYear() ? undefined : "numeric" });
    }

    async function useTemplate(t) {
        if (creating) return;
        creating = t.id;
        try {
            await oncreate(t.prompt, [], t.theme);
        } catch (e) {
            notify(e.message);
        } finally {
            creating = "";
        }
    }

    async function importFiles(list) {
        const picked = Array.from(list || []);
        importInput.value = "";
        if (!picked.length || creating) return;
        const usable = picked.filter((f) => IMPORT_EXT.test(f.name) && f.size <= MAX_IMPORT).slice(0, 6);
        if (!usable.length) return notify(`Pick a ${IMPORT_TYPES} file under 50 MB.`);
        const left = picked.length - usable.length;
        if (left) notify(`Skipped ${left} file${left === 1 ? "" : "s"} (not a 3D model, over 50 MB or past 6).`);
        creating = "import";
        try {
            await onimport(await Promise.all(usable.map(async (f) => ({ name: f.name, bytes: await f.arrayBuffer() }))));
        } catch (e) {
            notify(e.message);
        } finally {
            creating = "";
        }
    }

    async function star(p) {
        moving = true;
        clearTimeout(moveTimer);
        moveTimer = setTimeout(() => (moving = false), MOVE_MS + 150);
        p.starred = !p.starred;
        await window.panda.projects.star(p.id, p.starred);
    }

    async function rename(p, title) {
        await window.panda.projects.rename(p.id, title);
        p.title = title;
        await onchanged();
    }

    function openSort(e) {
        if (menu?.anchor === e.currentTarget) {
            menu = null;
            return;
        }
        const r = e.currentTarget.getBoundingClientRect();
        menu = {
            x: r.right,
            anchor: e.currentTarget,
            y: r.bottom + 8,
            items: [
                ...sorts.map((s) => ({ label: s.label, icon: s.icon, role: "menuitemradio", checked: sort === s.id, onclick: () => (sort = s.id) })),
            ],
        };
    }

    function openMenu(e, p) {
        e.stopPropagation();
        const r = e.currentTarget.getBoundingClientRect();
        menu = {
            x: r.right,
            y: r.bottom + 6,
            items: [
                { label: "Open", icon: ExternalLink, onclick: () => onopen(p.id) },
                { label: "Rename", icon: Pencil, onclick: () => (renaming = p) },
                { label: p.starred ? "Remove star" : "Add star", icon: Star, onclick: () => star(p) },
                {
                    label: "Make a copy",
                    icon: Copy,
                    onclick: async () => {
                        const c = await window.panda.projects.copy(p.id);
                        await onchanged();
                        notify(`Created “${c.title}”.`);
                    },
                },
                { label: "Show in folder", icon: FolderOpen, onclick: () => window.panda.projects.reveal(p.id) },
                "-",
                {
                    label: "Move to Trash",
                    icon: Trash2,
                    danger: true,
                    onclick: async () => {
                        ui.menu = true;
                        const removed = await window.panda.projects.remove(p.id);
                        ui.menu = false;
                        if (removed) onchanged(p.id);
                    },
                },
            ],
        };
    }
</script>

{#snippet statuses(id)}
    {#if openIds.has(id) || running[id]}
        <span class="statuses">
            {#if openIds.has(id)}<span class="chip"><PanelTop size={13} /> Open</span>{/if}
            {#if running[id]}<span class="chip"><WorkingDots size={10} /> Working</span>{/if}
        </span>
    {/if}
{/snippet}

{#snippet designs(list)}
    {#if view === "grid"}
        <div class="grid">
            {#each list as p, i (p.id)}
                <div class="cell" animate:flipIf in:receiveIf|global={{ key: p.id }} out:sendIf|global={{ key: p.id }}>
                    <div
                        class="card"
                        class:rise={!settled}
                        role="button"
                        tabindex="0"
                        style="animation-delay:{Math.min(i, 12) * 35}ms"
                        style:--theme={themeOf(p)}
                        onclick={() => onopen(p.id)}
                        onkeydown={(e) => e.key === "Enter" && onopen(p.id)}
                        oncontextmenu={(e) => (e.preventDefault(), openMenu(e, p))}
                    >
                        <div class="thumb" style={heroId === p.id ? "view-transition-name: design-hero" : ""}>
                            {#if p.thumb}<img src={p.thumb} alt="" />{:else}<ObjectGlyph size={150} />{/if}
                            {@render statuses(p.id)}
                            <button class="star" class:on={p.starred} title={p.starred ? "Remove star" : "Add star"} onclick={(e) => (e.stopPropagation(), star(p))}>
                                <Star size={16} fill={p.starred ? "currentColor" : "none"} />
                            </button>
                        </div>
                        <div class="info">
                            <div class="text">
                                <strong title={p.title}>{p.title}</strong>
                                <small>Edited {ago(p.updated)}</small>
                            </div>
                            <button class="ghost more" title="More" onclick={(e) => openMenu(e, p)}><MoreHorizontal size={17} /></button>
                        </div>
                    </div>
                </div>
            {/each}
        </div>
    {:else}
        <div class="list">
            {#each list as p, i (p.id)}
                <div
                    class="row"
                    class:rise={!settled}
                    role="button"
                    tabindex="0"
                    style="animation-delay:{Math.min(i, 16) * 20}ms"
                    onclick={() => onopen(p.id)}
                    onkeydown={(e) => e.key === "Enter" && onopen(p.id)}
                    oncontextmenu={(e) => (e.preventDefault(), openMenu(e, p))}
                    animate:flipIf
                    in:receiveIf|global={{ key: p.id }}
                    out:sendIf|global={{ key: p.id }}
                >
                    <span class="mini" style:--theme={themeOf(p)} style={heroId === p.id ? "view-transition-name: design-hero" : ""}>
                        {#if p.thumb}<img src={p.thumb} alt="" />{:else}<ObjectGlyph size={30} />{/if}
                    </span>
                    <span class="text">
                        <strong>{p.title}</strong>
                        <small>Edited {ago(p.updated)}</small>
                    </span>
                    {@render statuses(p.id)}
                    <button class="ghost star-inline" class:on={p.starred} title={p.starred ? "Remove star" : "Add star"} onclick={(e) => (e.stopPropagation(), star(p))}>
                        <Star size={16} fill={p.starred ? "currentColor" : "none"} />
                    </button>
                    <button class="ghost" title="More" onclick={(e) => openMenu(e, p)}><MoreHorizontal size={17} /></button>
                </div>
            {/each}
        </div>
    {/if}
{/snippet}

<div class="drive">
    <header class="window-drag">
        <div class="brand"><Logo size={36} radius={56} /> Panda Build</div>
        <label class="search">
            <Search size={19} />
            <input type="search" bind:value={query} placeholder="Search projects" aria-label="Search projects" spellcheck="false" />
            {#if query}<button class="clear" title="Clear" onclick={() => (query = "")}><X size={15} /></button>{/if}
        </label>
        <div class="actions">
            <button class="ghost" title="Replay tutorial" aria-label="Replay tutorial" disabled={!info} onclick={ontutorial}><CircleHelp size={18} /></button>
            <button class="ghost" title="Settings (Ctrl+,)" aria-label="Settings" onclick={() => (ui.settings = true)}><Settings size={18} /></button>
            <WindowControls />
        </div>
    </header>

    <!-- Only the page scrolls, so the header (and its window controls) spans the full window. -->
    <div class="scroll">
    <main>
        {#if needsRuntime}<RuntimeSetup runtime={info.runtime} />{/if}
        {#if info && (!info.hasKey || (!info.sandbox && !needsRuntime))}
            <div class="notice">
                {#if !info.hasKey}<button onclick={() => (ui.settings = true)}>{info.openRouter ? "Add an OpenRouter API key" : "Add a gateway token"}</button> to start building with Panda.{/if}
                {#if !info.sandbox && !needsRuntime}{info.sandboxInfo?.problem || "The CAD runtime is missing."}{/if}
            </div>
        {/if}

        {#if !query.trim()}
            <h2>Start a design</h2>
            <div class="gallery">
                <!-- Two half-height cards share the first slot: start blank, or from a file. -->
                <div class="split">
                    <button class="blank" disabled={!!creating} onclick={onnew}>
                        <span class="words"><b>New design</b><small>Start from scratch</small></span>
                        <span class="plus"><Plus size={24} /></span>
                    </button>
                    <button class="blank" disabled={!!creating} title="Open a {IMPORT_TYPES} file as a new design" onclick={() => importInput.click()}>
                        <span class="words"><b>{creating === "import" ? "Importing…" : "Import file"}</b><small>STEP, STL, 3MF and more</small></span>
                        <span class="plus import"><Upload size={21} /></span>
                    </button>
                </div>
                <input bind:this={importInput} type="file" multiple accept={IMPORT_ACCEPT} hidden onchange={(e) => importFiles(e.currentTarget.files)} />
                {#each templates as t}
                    <button class="tpl" style:--tint={t.tint} disabled={!!creating} onclick={() => useTemplate(t)}>
                        <img src={t.img} alt="" style:--hue={t.hue + "deg"} />
                        <span class="label">{creating === t.id ? "Creating…" : t.name}<ArrowUpRight size={16} /></span>
                    </button>
                {/each}
            </div>
        {/if}

        {#if starred.length}
            <section class="starred" transition:grow|global>
                <div class="toolbar"><h1>Starred</h1></div>
                {@render designs(starred)}
            </section>
        {/if}

        <div class="toolbar">
            <h1>{searching ? "Search results" : "My designs"}</h1>
            <button class="btn sort" aria-haspopup="menu" aria-expanded={!!menu?.anchor} onclick={openSort}>
                {sortLabel}<ChevronDown size={15} />
            </button>
            <Segmented size="sm" options={views} bind:value={view} />
        </div>

        {#if !others.length}
            <div class="empty">
                <Box size={35} strokeWidth={1.4} />
                {#if searching}
                    <b>No matching projects</b>
                    <button class="link" onclick={() => (query = "")}>Clear search</button>
                {:else if starred.length}
                    <b>Everything is starred</b>
                    <span>Unstarred designs show up here.</span>
                {:else}
                    <b>No projects yet</b>
                    <span>Start from scratch, import a file or pick a template above.</span>
                {/if}
            </div>
        {:else}
            {@render designs(others)}
        {/if}
    </main>
    </div>
</div>

{#if renaming}
    <RenameDialog title={renaming.title} onsave={(title) => rename(renaming, title)} onclose={() => (renaming = null)} />
{/if}

{#if menu}
    <Menu {...menu} align="right" onclose={() => (menu = null)} />
{/if}

<style>
    /* Palette follows the Panda Design hub. */
    .drive {
        --h-bg: #ffffff;
        --h-soft: #f5f6f8;
        --h-line: #e4e6eb;
        --h-ink: #1c2027;
        --h-muted: #656c78;
        --h-shadow: 0 4px 18px #2026360f, 0 1px 3px #2026360a;
        height: 100%;
        display: flex;
        flex-direction: column;
        background: var(--h-bg);
        color: var(--h-ink);
        font-weight: 500;
        font-size: 15px;
    }
    :global([data-theme="dark"]) .drive {
        --h-bg: #1a1c20;
        --h-soft: #25282d;
        --h-line: #2e3137;
        --h-ink: #f8f9fb;
        --h-muted: #abb1bb;
        --h-shadow: 0 8px 26px #0000004d;
    }
    button:where(:not(.btn)) {
        display: inline-flex;
        align-items: center;
        justify-content: center;
        gap: 9px;
        font: inherit;
        color: inherit;
        border: 0;
        background: none;
        cursor: pointer;
    }
    button:focus-visible,
    .card:focus-visible,
    .row:focus-visible {
        outline: 2px solid var(--accent);
        outline-offset: 2px;
    }

    /* Header */
    .scroll {
        flex: 1;
        min-height: 0;
        overflow-y: auto;
    }
    header {
        flex: none;
        position: relative;
        z-index: 5;
        display: grid;
        grid-template-columns: 1fr minmax(220px, 520px) 1fr;
        align-items: center;
        gap: 26px;
        height: 80px;
        /* The window controls sit 14px from the window's edge, as in the editor;
           the brand keeps its 4% inset (.brand) so the search stays centred. */
        padding: 0 14px;
        background: var(--h-bg);
        border-bottom: 1px solid var(--h-line);
    }
    /* Clear the macOS traffic lights. */
    :global(.mac-lights) .brand {
        margin-left: max(calc(4vw - 14px), calc(var(--lights) - 14px));
    }
    .brand {
        margin-left: calc(4vw - 14px);
        display: flex;
        align-items: center;
        gap: 10px;
        font-size: 21px;
        font-weight: 500;
        letter-spacing: -0.04em;
        color: var(--h-muted);
    }
    .search {
        display: flex;
        align-items: center;
        gap: 10px;
        height: 46px;
        padding: 0 10px 0 18px;
        border-radius: 999px;
        background: var(--h-soft);
        color: var(--h-muted);
        transition: box-shadow 0.18s var(--ease);
    }
    .search:focus-within {
        box-shadow: 0 0 0 2px var(--accent);
    }
    .search input {
        flex: 1;
        min-width: 0;
        border: 0;
        outline: none;
        background: none;
        color: var(--h-ink);
        font: inherit;
        user-select: text;
    }
    .search input::placeholder {
        color: var(--h-muted);
    }
    .search input::-webkit-search-cancel-button {
        display: none;
    }
    .clear {
        width: 28px;
        height: 28px;
        border-radius: 999px;
        color: var(--h-muted);
    }
    .actions {
        justify-self: end;
        display: flex;
        align-items: center;
        gap: 4px;
    }
    .ghost {
        width: 36px;
        height: 36px;
        border-radius: 999px;
        color: var(--h-muted);
        transition: background 0.16s, color 0.16s;
    }
    .ghost:hover,
    .clear:hover {
        background: var(--h-soft);
        color: var(--h-ink);
    }

    /* Body */
    main {
        width: min(1208px, 91%);
        margin: 44px auto 0;
        padding-bottom: 64px;
    }
    h1,
    h2 {
        margin: 0;
        letter-spacing: -0.03em;
        color: var(--h-ink);
    }
    h2 {
        font-size: 21px;
        font-weight: 700;
    }
    h1 {
        font-size: 26px;
        font-weight: 700;
    }
    .notice {
        margin: 0 0 28px;
        padding: 12px 18px;
        border-radius: 16px;
        background: var(--warn-bg);
        color: var(--warn);
        font-size: 13px;
    }
    .notice button {
        display: inline;
        font-weight: 650;
        text-decoration: underline;
        text-underline-offset: 3px;
    }

    /* Template gallery */
    .gallery {
        display: grid;
        grid-template-columns: repeat(5, minmax(0, 1fr));
        gap: 19px;
        margin: 20px 0 50px;
    }
    .gallery button {
        flex-direction: column;
        gap: 5px;
        aspect-ratio: 1.1;
        padding: 12px 15px 14px;
        border-radius: 17px;
        transition: box-shadow 0.2s var(--ease);
    }
    .gallery button:hover:not(:disabled) {
        box-shadow: var(--h-shadow);
    }
    .gallery button:disabled {
        cursor: default;
        opacity: 0.7;
    }
    .blank {
        gap: 13px !important;
        background: var(--h-soft);
        border: 1px dashed color-mix(in srgb, var(--h-muted) 40%, transparent) !important;
        color: var(--h-ink);
        font-weight: 600;
    }
    .plus {
        display: grid;
        place-items: center;
        width: 54px;
        height: 54px;
        border-radius: 50%;
        background: var(--accent);
        color: var(--on-accent);
        box-shadow: var(--shadow-sm);
        transition: transform 0.22s var(--ease);
    }
    /* The icon zooms on hover like the template and design thumbnails; a small icon needs a little more to show it. */
    .blank:hover:not(:disabled) .plus {
        transform: scale(1.1);
    }
    .plus.import {
        background: var(--h-ink);
        color: var(--h-soft);
    }
    /* New design and Import share the first slot as two half-height cards: words left, icon right. */
    .split {
        display: grid;
        grid-template-rows: 1fr 1fr;
        gap: 12px;
        min-width: 0;
    }
    .gallery .split .blank {
        aspect-ratio: auto;
        flex-direction: row;
        align-items: center;
        justify-content: space-between;
        gap: 10px !important;
        min-height: 0;
        padding: 0 14px 0 18px;
        text-align: left;
    }
    .words {
        display: grid;
        gap: 2px;
        min-width: 0;
    }
    .words b {
        font-size: 15px;
        font-weight: 650;
    }
    .words small {
        font-size: 12px;
        font-weight: 500;
        line-height: 1.3;
        color: var(--h-muted);
    }
    .split .plus {
        flex: none;
        width: 42px;
        height: 42px;
    }
    .tpl {
        background: color-mix(in srgb, var(--tint) 86%, white);
        color: #24252a;
        font-weight: 600;
    }
    .tpl img {
        flex: 1;
        min-height: 0;
        width: 100%;
        object-fit: contain;
        filter: hue-rotate(var(--hue)) drop-shadow(0 9px 7px #231f3824);
        transition: transform 0.22s var(--ease);
    }
    .tpl:hover img {
        transform: scale(1.05);
    }
    .label {
        display: flex;
        align-items: center;
        justify-content: space-between;
        width: 100%;
        padding: 0 2px;
    }

    /* Starred: its own section above My designs */
    .starred {
        /* Above My designs, so a card flying up passes over the cards below. */
        position: relative;
        z-index: 1;
        margin-bottom: 44px;
    }
    .starred .toolbar {
        min-height: 34px;
        opacity: var(--open, 1);
    }

    /* Toolbar */
    .toolbar {
        display: flex;
        align-items: center;
        gap: 10px;
        margin-bottom: 22px;
    }
    .toolbar h1 {
        margin-right: auto;
    }
    .sort {
        padding: 0 12px 0 14px;
        box-shadow: var(--shadow-sm);
        font-size: 12.5px;
    }
    .sort :global(svg) {
        color: var(--muted);
        transition: transform 0.2s var(--ease);
    }
    .sort[aria-expanded="true"] {
        background: var(--bg-2);
    }
    .sort[aria-expanded="true"] :global(svg) {
        transform: rotate(180deg);
    }

    /* Empty state */
    .empty {
        display: grid;
        justify-items: center;
        text-align: center;
        gap: 6px;
        padding: 60px 18px;
        border-radius: 18px;
        background: var(--h-soft);
        color: var(--h-muted);
        animation: fade 0.4s var(--ease);
    }
    .empty b {
        margin-top: 8px;
        font-size: 18px;
        color: var(--h-ink);
    }
    .link {
        color: var(--accent);
        font-weight: 600;
    }

    /* Grid: design cards share the template cards' look, tinted with each design's theme. */
    .grid {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
        gap: 19px;
    }
    .card {
        --tint: color-mix(in srgb, var(--theme) 16%, white);
        display: flex;
        flex-direction: column;
        padding: 12px 15px 12px;
        border-radius: 17px;
        background: var(--tint);
        color: #24252a;
        height: 100%;
        cursor: pointer;
        outline: none;
        transition: box-shadow 0.2s var(--ease);
    }
    /* The entrance animation plays once; cards moving between sections animate on their own. */
    .card.rise,
    .row.rise {
        animation: rise 0.45s var(--ease) both;
    }
    .card:hover {
        box-shadow: var(--h-shadow);
    }
    .thumb {
        /* Themed placeholder glyph for designs with no model yet. */
        --surface: color-mix(in srgb, var(--theme) 6%, white);
        --bg-3: color-mix(in srgb, var(--theme) 32%, white);
        --muted: color-mix(in srgb, var(--theme) 80%, #24252a);
        position: relative;
        display: grid;
        place-items: center;
        height: 190px;
        padding: 16px 12px 8px;
    }
    /* Thumbnails are cropped to the model, so contain fills the space. */
    .thumb img {
        width: 100%;
        height: 100%;
        min-height: 0;
        object-fit: contain;
        filter: drop-shadow(0 9px 7px #231f3824);
        transition: transform 0.22s var(--ease);
    }
    .card:hover .thumb img {
        transform: scale(1.04);
    }
    .star {
        position: absolute;
        top: -4px;
        right: -7px;
        width: 32px;
        height: 32px;
        border-radius: 999px;
        color: #24252a99;
        opacity: 0;
        transition: opacity 0.18s, color 0.18s, background 0.18s;
    }
    .card:hover .star,
    .star.on {
        opacity: 1;
    }
    .star:hover {
        color: #24252a;
        background: #24252a0f;
    }
    .star.on {
        color: color-mix(in srgb, var(--theme) 75%, #24252a);
    }
    .star-inline.on {
        color: var(--accent);
    }
    .statuses {
        display: inline-flex;
        flex: none;
        gap: 6px;
    }
    .thumb .statuses {
        position: absolute;
        left: -3px;
        top: -2px;
    }
    .chip {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        height: 24px;
        padding: 0 10px;
        border-radius: 999px;
        background: #24252a;
        color: #fff;
        font-size: 11.5px;
        font-weight: 600;
    }
    .row .chip {
        background: var(--accent);
        color: var(--on-accent);
    }
    .info {
        display: flex;
        align-items: center;
        gap: 6px;
        padding: 6px 0 0 2px;
    }
    .text {
        flex: 1;
        min-width: 0;
        display: flex;
        flex-direction: column;
    }
    .text strong {
        font-weight: 600;
        white-space: nowrap;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .text small {
        font-size: 12.5px;
        color: var(--h-muted);
    }
    .card .text small {
        color: #24252a99;
    }
    .card .more {
        margin-right: -7px;
        color: #24252a99;
    }
    .card .more:hover {
        color: #24252a;
        background: #24252a0f;
    }

    /* List */
    .list {
        display: flex;
        flex-direction: column;
        gap: 6px;
    }
    .row {
        display: flex;
        align-items: center;
        gap: 14px;
        padding: 6px 8px 6px 6px;
        border: 1px solid var(--h-line);
        border-radius: 16px;
        cursor: pointer;
        outline: none;
        transition: box-shadow 0.2s var(--ease), border-color 0.2s var(--ease);
    }
    .row:hover {
        box-shadow: var(--h-shadow);
        border-color: var(--h-muted);
    }
    .mini {
        display: grid;
        place-items: center;
        flex: none;
        width: 58px;
        height: 54px;
        border-radius: 11px;
        background: color-mix(in srgb, var(--theme) 16%, white);
        overflow: hidden;
        --surface: color-mix(in srgb, var(--theme) 6%, white);
        --bg-3: color-mix(in srgb, var(--theme) 32%, white);
        --muted: color-mix(in srgb, var(--theme) 80%, #24252a);
    }
    .mini img {
        width: 100%;
        height: 100%;
        padding: 6px;
        object-fit: contain;
    }

    @media (max-width: 940px) {
        header {
            grid-template-columns: auto 1fr auto;
        }
        .gallery {
            display: flex;
            overflow-x: auto;
            gap: 12px;
            padding: 5px 0 12px;
            margin-bottom: 28px;
        }
        .gallery button {
            flex: none;
            width: 172px;
            font-size: 14px;
        }
        .split {
            flex: none;
            width: 172px;
            gap: 10px;
        }
        .gallery .split .blank {
            padding: 0 10px 0 14px;
        }
        .words b {
            font-size: 14px;
        }
        .split .plus {
            width: 36px;
            height: 36px;
        }
    }
</style>
