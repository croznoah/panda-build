<script>
    import { untrack } from "svelte";
    import { RotateCcw, LoaderCircle, Check, CircleAlert, Search, ChevronDown, CircleCheck, CircleX, Bookmark, Trash2, FunctionSquare } from "@lucide/svelte";

    // params: [{ name, value, text, comment, decimals, group, unit, min, max, source, estimated, note }] from model.py.
    let { projectId, params = [], computed = [], requirements = [], running = false, notify, onchanged } = $props();

    let values = $state({});
    let baseline = $state({});
    let pending = {};
    let timer = null;
    let status = $state(null); // { kind: "busy" | "ok" | "error", text, output }
    let filter = $state("");
    let only = $state("all"); // all | estimated | changed
    let collapsed = $state({});
    let variants = $state([]);
    let variantName = $state("");
    let savingVariant = $state(false);

    // Show the file's values; keep what the user is dragging while a rebuild runs.
    $effect(() => {
        const next = {};
        for (const p of params) next[p.name] = untrack(() => (p.name in pending ? values[p.name] : p.value));
        values = next;
    });
    // The values the agent last left are what Reset goes back to.
    let baseFor = "";
    $effect(() => {
        const key = projectId + "|" + params.map((p) => p.name).join(",");
        if (running || key === baseFor) return;
        if (untrack(() => status?.kind === "busy")) return;
        baseFor = key;
        baseline = Object.fromEntries(params.map((p) => [p.name, p.value]));
    });
    let wasRunning = untrack(() => running);
    $effect(() => {
        if (wasRunning && !running) baseFor = "";
        wasRunning = running;
    });
    $effect(() => {
        const id = projectId;
        window.panda.variants.list(id).then((list) => id === projectId && (variants = list || []));
    });

    const label = (name) => name.replace(/_/g, " ");
    const isChanged = (p) => baseline[p.name] !== undefined && baseline[p.name] !== values[p.name];
    const changedCount = $derived(params.filter(isChanged).length);
    const estimatedCount = $derived(params.filter((p) => p.estimated).length);
    const shown = $derived.by(() => {
        const q = filter.trim().toLowerCase();
        return params.filter(
            (p) =>
                (!q || (p.name + " " + label(p.name) + " " + p.note + " " + p.comment + " " + p.group).toLowerCase().includes(q)) &&
                (only === "all" || (only === "estimated" ? p.estimated : isChanged(p))),
        );
    });
    // Parameters in the file's own sections (the comment headers in model.py), in file order.
    const groups = $derived.by(() => {
        const out = [];
        for (const p of shown) {
            const name = p.group || "General";
            let g = out.find((x) => x.name === name);
            if (!g) out.push((g = { name, items: [], derived: [] }));
            g.items.push(p);
        }
        if (only === "all" && !filter.trim())
            for (const d of computed) {
                const g = out.find((x) => x.name === (d.group || "General"));
                if (g) g.derived.push(d);
            }
        return out;
    });
    const passed = $derived(requirements.filter((r) => r.passed).length);

    // Slider range: the file's [min..max] annotation, else around the value the agent chose.
    function range(p) {
        const step = p.decimals > 0 ? Math.pow(10, -Math.min(p.decimals, 2)) : 1;
        if (p.min != null && p.max != null && p.max > p.min) return { min: p.min, max: p.max, step, fixed: true };
        const base = baseline[p.name] ?? p.value;
        if (base === 0) return { min: -10, max: 10, step };
        const lo = base > 0 ? 0 : base * 2.5;
        const hi = base > 0 ? base * 2.5 : 0;
        return { min: Number(lo.toFixed(4)), max: Number(Math.max(hi, base + step * 10).toFixed(4)), step };
    }

    function set(name, value, now = false) {
        const v = Number(value);
        if (!Number.isFinite(v)) return;
        values[name] = v;
        pending[name] = v;
        clearTimeout(timer);
        timer = setTimeout(flush, now ? 0 : 450);
    }

    function finish(r, changes) {
        if (r?.error) {
            status = { kind: "error", text: r.error, output: r.output };
            for (const p of params) if (!changes || p.name in changes) values[p.name] = p.value;
        } else {
            status = { kind: "ok", text: "Model updated" };
            onchanged?.(r.params);
            setTimeout(() => status?.kind === "ok" && (status = null), 2200);
        }
    }

    async function flush() {
        const changes = pending;
        pending = {};
        if (!Object.keys(changes).length) return;
        status = { kind: "busy", text: "Rebuilding the model…" };
        finish(await window.panda.params.set(projectId, { ...changes }), changes);
    }

    function reset() {
        for (const p of params) if (isChanged(p)) set(p.name, baseline[p.name]);
        clearTimeout(timer);
        timer = setTimeout(flush, 0);
    }

    async function saveVariant(event) {
        event.preventDefault();
        if (!variantName.trim() || savingVariant) return;
        savingVariant = true;
        const r = await window.panda.variants.save(projectId, variantName.trim());
        savingVariant = false;
        if (r?.error) return notify?.(r.error);
        variants = r.variants;
        notify?.(`Saved the current values as “${variantName.trim()}”.`);
        variantName = "";
    }

    async function applyVariant(name) {
        status = { kind: "busy", text: `Applying “${name}”…` };
        finish(await window.panda.variants.apply(projectId, name), null);
    }

    async function removeVariant(name) {
        variants = await window.panda.variants.remove(projectId, name);
    }

    const SOURCE_LABEL = { drawing: "drawing", spec: "spec", measured: "measured", estimated: "estimate", user: "you", standard: "standard", calculated: "calculated" };
    const fmtTarget = (r) => (r.op === "between" ? `${r.target[0]}–${r.target[1]}` : r.op === "is" ? "" : `${r.op} ${r.target}`);
</script>

<div class="params">
    <header>
        <div>
            <h2>Parameters</h2>
            <p>Edits rebuild the model automatically.</p>
        </div>
        <button class="btn ghost" disabled={!changedCount || running || status?.kind === "busy"} onclick={reset} title="Go back to the values Panda last set">
            <RotateCcw size={13} /> Reset all{changedCount ? ` (${changedCount})` : ""}
        </button>
    </header>

    {#if running}
        <div class="note">Panda is working on this design. Parameters unlock when it finishes.</div>
    {/if}
    {#if status}
        <div class="status {status.kind}" role="status">
            {#if status.kind === "busy"}<LoaderCircle size={14} class="spin" />{:else if status.kind === "ok"}<Check size={14} />{:else}<CircleAlert size={14} />{/if}
            <span>{status.text}</span>
        </div>
        {#if status.output}<pre class="output selectable">{status.output}</pre>{/if}
    {/if}

    <div class="summary">
        {#if requirements.length}
            <details class="reqs" open={passed !== requirements.length}>
                <summary class:allok={passed === requirements.length}>
                    {#if passed === requirements.length}<CircleCheck size={16} />{:else}<CircleAlert size={16} />{/if}
                    Requirements <b>{passed}/{requirements.length} passed</b><ChevronDown size={14} />
                </summary>
                <ul>
                    {#each requirements as r (r.name)}
                        <li class:fail={!r.passed}>
                            {#if r.passed}<CircleCheck size={14} />{:else}<CircleX size={14} />{/if}
                            <span class="rname">{r.name}</span>
                            <span class="rval selectable">{typeof r.value === "boolean" ? (r.value ? "yes" : "no") : r.value}{r.unit && typeof r.value !== "boolean" ? " " + r.unit : ""}</span>
                            <span class="rtarget">{fmtTarget(r)}{r.unit && r.op !== "is" ? " " + r.unit : ""}</span>
                        </li>
                    {/each}
                </ul>
            </details>
        {/if}

        <details class="variants">
            <summary><Bookmark size={16} />Variants <b>{variants.length} saved</b><ChevronDown size={14} /></summary>
            <div class="saved">
                {#each variants as v (v.name)}
                    <span class="variant">
                        <button class="vapply" disabled={running || status?.kind === "busy"} title="Apply these values and rebuild" onclick={() => applyVariant(v.name)}>{v.name}</button>
                        <button class="vdel" title="Delete variant" aria-label="Delete {v.name}" onclick={() => removeVariant(v.name)}><Trash2 size={12} /></button>
                    </span>
                {/each}
                <form onsubmit={saveVariant}>
                    <input placeholder={variants.length ? "Save current as…" : "Save current values as… (e.g. M4 version)"} bind:value={variantName} maxlength="40" disabled={running} />
                    {#if variantName.trim()}<button class="btn ghost" disabled={savingVariant}>Save</button>{/if}
                </form>
            </div>
        </details>
    </div>

    <div class="toolbar">
        <label class="search"><Search size={14} /><input type="search" aria-label="Search parameters" placeholder="Search parameters" bind:value={filter} /></label>
        <div class="chips" role="group" aria-label="Show">
            <button class:on={only === "all"} onclick={() => (only = "all")}>All <b>{params.length}</b></button>
            {#if estimatedCount}<button class:on={only === "estimated"} onclick={() => (only = "estimated")}>Estimates <b>{estimatedCount}</b></button>{/if}
            <button class:on={only === "changed"} disabled={!changedCount && only !== "changed"} onclick={() => (only = "changed")}>Changed <b>{changedCount}</b></button>
        </div>
    </div>

    {#if estimatedCount && only !== "changed"}
        <p class="estimate"><CircleAlert size={14} /> Verify estimated values on the part before relying on the fit.</p>
    {/if}

    {#each groups as g (g.name)}
        <section class="group">
            <button class="ghead" aria-expanded={!collapsed[g.name]} onclick={() => (collapsed[g.name] = !collapsed[g.name])}>
                <span class="chev" class:closed={collapsed[g.name]}><ChevronDown size={15} /></span>
                <span class="gname">{g.name}</span>
                <span class="gcount">{g.items.length}</span>
            </button>
            {#if !collapsed[g.name]}
                <div class="list">
                    {#each g.items as p (p.name)}
                        {@const r = range(p)}
                        {@const changed = isChanged(p)}
                        {@const min = Math.min(r.min, values[p.name] ?? r.min)}
                        {@const max = Math.max(r.max, values[p.name] ?? r.max)}
                        <div class="row" class:changed>
                            <div class="info">
                                <strong title={p.name}>{label(p.name)}</strong>
                                <div class="meta">
                                    {#if p.source || p.estimated}<span class:est={p.estimated}>{SOURCE_LABEL[p.source] || p.source || "estimate"}</span>{/if}
                                    {#if p.note}<span class="selectable" title={p.comment}>{p.note}</span>{/if}
                                </div>
                            </div>
                            <div class="value">
                                <input
                                    class="num"
                                    type="number"
                                    step={r.step}
                                    value={values[p.name]}
                                    disabled={running}
                                    aria-label={label(p.name) + (p.unit ? ` in ${p.unit}` : "")}
                                    onchange={(e) => set(p.name, e.currentTarget.value, true)}
                                    onkeydown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                                />
                                <span class="unit">{p.unit}</span>
                            </div>
                            <div class="track">
                                <input
                                    class="slider"
                                    type="range"
                                    {min}
                                    {max}
                                    style:--progress={((values[p.name] ?? min) - min) / (max - min)}
                                    step={r.step}
                                    value={values[p.name]}
                                    disabled={running}
                                    aria-label={label(p.name) + " slider"}
                                    oninput={(e) => (values[p.name] = Number(e.currentTarget.value))}
                                    onchange={(e) => set(p.name, e.currentTarget.value)}
                                />
                                <div class="limits" title={r.fixed ? "Range set in model.py" : "Slider range"}>
                                    {min}
                                    {#if changed}
                                        <button disabled={running} onclick={() => set(p.name, baseline[p.name], true)} title="Reset {label(p.name)}">
                                            <RotateCcw size={11} /> was {baseline[p.name]}
                                        </button>
                                    {/if}
                                    <span>{max}</span>
                                </div>
                            </div>
                        </div>
                    {/each}
                </div>
                {#if g.derived.length}
                    <div class="derived">
                        {#each g.derived as d (d.name)}
                            <span title={d.comment || d.expr}><FunctionSquare size={12} /> <b>{label(d.name)}</b> = <code>{d.expr}</code></span>
                        {/each}
                    </div>
                {/if}
            {/if}
        </section>
    {:else}
        <div class="empty">No matching parameters
            <button onclick={() => { filter = ""; only = "all"; }}>Clear filters</button>
        </div>
    {/each}
</div>

<style>
    .params {
        position: absolute;
        inset: 0;
        overflow: auto;
        container-type: inline-size;
        padding: 26px clamp(14px, 3vw, 36px) 40px;
        background: var(--bg-1);
        font-size: 13px;
    }
    .params > * {
        max-width: 860px;
        margin: 0 auto 14px;
    }
    header, summary, .toolbar, .search, .chips, .chips button, .estimate, .ghead, .meta,
    .value, .limits, .limits button, .derived span, li, form, .saved, .variant, .status {
        display: flex;
        align-items: center;
        gap: 8px;
    }
    header { justify-content: space-between; }
    h2 { margin: 0; font-size: 24px; letter-spacing: -0.7px; font-weight: 680; }
    header p { margin: 4px 0 6px; color: var(--text-2); }
    .summary { display: grid; grid-template-columns: repeat(auto-fit,minmax(min(100%,260px),1fr)); gap: 10px; align-items: start; }
    details, .group, .search {
        background: var(--surface);
        border: 1px solid var(--line);
        border-radius: 14px;
        box-shadow: var(--shadow-sm);
    }
    summary, .ghead {
        cursor: pointer;
        padding: 14px 16px;
        font-weight: 640;
        list-style: none;
    }
    summary b, .gcount, .chips b {
        font-size: 11.5px;
        font-weight: 580;
        color: var(--text-2);
    }
    summary b { margin-left: auto; }
    .reqs summary b, .reqs summary :global(svg:first-child), .fail, .error { color: var(--bad); }
    .reqs .allok b, .reqs .allok :global(svg:first-child), li:not(.fail) :global(svg), .ok { color: var(--ok); }
    details[open] summary :global(svg:last-child) { transform: rotate(180deg); }
    ul, .saved { padding: 0 16px 14px; margin: 0; }
    li, .saved, .toolbar, .meta, .derived { flex-wrap: wrap; }
    li { font-size: 12px; padding: 5px 0; }
    .rname { flex: 1; overflow-wrap: anywhere; }
    .rtarget, .unit, .meta, .limits, .derived, .search { color: var(--text-2); }
    form, .search { flex: 1 1 190px; min-width: 0; }
    form input, .variant { padding: 7px 10px; background: var(--bg-1); border-radius: 8px; }
    .vapply { overflow-wrap: anywhere; }
    .vdel:hover { color: var(--bad); }
    input { border: none; min-width: 0; width: 100%; font: inherit; background: transparent; }
    .search { height: 38px; padding: 0 12px; border-radius: 10px; border-color: var(--line-2); }
    .search:focus-within, .value:focus-within { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-bg); }
    .search input:focus, .num:focus { outline: none; }
    .chips { gap: 3px; flex-wrap: wrap; }
    .chips button { padding: 9px 12px; border-radius: 20px; color: var(--text-2); font-weight: 570; }
    .chips button:hover, .ghead:hover, .row:hover, summary:hover { background: var(--accent-bg); }
    .chips .on, .chips .on:hover { color: var(--on-accent); background: var(--accent); }
    .chips .on b { color: inherit; }
    .estimate { font-size: 12px; color: var(--text-2); }
    .estimate :global(svg), .est { color: var(--warn); }
    .group, details { overflow: hidden; }
    .ghead { width: 100%; font-size: 15px; padding: 16px 20px; }
    .chev { order: 1; margin-left: auto; display: flex; }
    .closed { transform: rotate(-90deg); }
    .gcount, .meta span:first-child:not(.selectable) { padding: 2px 7px; border-radius: 6px; background: var(--bg-2); }
    .meta span.est:first-child { background: var(--warn-bg); }
    .row {
        display: grid;
        grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) 110px;
        grid-template-areas: "info track value";
        gap: 12px 28px;
        align-items: center;
        border-top: 1px solid var(--line);
        padding: 17px 20px;
    }
    .changed { box-shadow: inset 3px 0 var(--accent); }
    .info { grid-area: info; overflow-wrap: anywhere; }
    strong { display: block; font-weight: 630; font-size: 14px; }
    strong::first-letter, .meta span::first-letter { text-transform: uppercase; }
    .meta { margin-top: 5px; font-size: 11.5px; }
    .value { grid-area: value; background: var(--bg-1); padding: 0 10px; height: 38px; border: 1px solid var(--line-2); border-radius: 9px; }
    .unit { font-size: 12px; }
    .num { text-align: right; font: 500 14px var(--mono); }
    .num::-webkit-inner-spin-button { display: none; }
    .track { grid-area: track; }
    .slider {
        display: block;
        margin: 0;
        padding: 0;
        appearance: none;
        cursor: pointer;
        --diameter: 26px;
        --inset: 3px;
        --fill: calc(var(--diameter) / 2 + (100% - var(--diameter)) * var(--progress));
        height: var(--diameter);
        border-radius: 999px;
        background:
            radial-gradient(circle at var(--fill) 50%, var(--accent) calc(var(--diameter) / 2 - 0.5px), transparent calc(var(--diameter) / 2)),
            linear-gradient(to right, var(--accent) var(--fill), var(--line-2) var(--fill));
    }
    .slider::-webkit-slider-runnable-track {
        margin: 0 var(--inset);
    }
    .slider::-webkit-slider-thumb {
        appearance: none;
        width: calc(var(--diameter) - 2 * var(--inset));
        height: calc(var(--diameter) - 2 * var(--inset));
        background: var(--surface);
        border-radius: 50%;
        box-shadow: var(--shadow-sm);
    }
    .slider:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
    .slider:hover::-webkit-slider-thumb { box-shadow: var(--shadow); }
    .limits { margin-top: 5px; justify-content: space-between; font: 10.5px var(--mono); }
    .limits button { font: 600 12px var(--sans); color: var(--text); }
    .derived { display: flex; gap: 12px; padding: 14px 20px; background: var(--bg-1); font-size: 12px; }
    .derived span, .output { overflow-wrap: anywhere; white-space: pre-wrap; }
    .empty { text-align: center; padding: 44px 0; }
    .empty button { text-decoration: underline; margin-left: 8px; }
    @container (max-width: 560px) {
        .row { grid-template-columns: 1fr 104px; grid-template-areas: "info value" "track track"; gap: 6px; padding: 12px 15px; }
        .chips button { padding: 8px; gap: 4px; }
        header { flex-wrap: wrap; }
    }
</style>
