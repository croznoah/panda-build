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
                (!q || (p.name + " " + p.comment + " " + p.group).toLowerCase().includes(q)) &&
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
            <p>Change a value and the model rebuilds. Panda sees your changes with your next message.</p>
        </div>
        <button class="btn ghost" disabled={!changedCount || running || status?.kind === "busy"} onclick={reset} title="Go back to the values Panda last set">
            <RotateCcw size={13} /> Reset{changedCount ? ` (${changedCount})` : ""}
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

    {#if requirements.length}
        <section class="card reqs" aria-label="Requirements">
            <h3>
                Requirements
                <span class="tally" class:allok={passed === requirements.length}>{passed} of {requirements.length} pass</span>
            </h3>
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
        </section>
    {/if}

    {#if estimatedCount}
        <div class="estnote">
            <CircleAlert size={14} />
            <span><strong>{estimatedCount} value{estimatedCount === 1 ? " is an estimate" : "s are estimates"}.</strong> Measure {estimatedCount === 1 ? "it" : "them"} on the real part before you rely on the fit.</span>
            <button class="link" onclick={() => (only = only === "estimated" ? "all" : "estimated")}>{only === "estimated" ? "Show all" : "Show them"}</button>
        </div>
    {/if}

    <div class="toolbar">
        <label class="search"><Search size={14} /><input placeholder="Filter parameters" bind:value={filter} /></label>
        <div class="chips" role="group" aria-label="Show">
            <button class:on={only === "all"} onclick={() => (only = "all")}>All {params.length}</button>
            {#if estimatedCount}<button class:on={only === "estimated"} onclick={() => (only = "estimated")}>Estimated {estimatedCount}</button>{/if}
            <button class:on={only === "changed"} disabled={!changedCount && only !== "changed"} onclick={() => (only = "changed")}>Changed {changedCount}</button>
        </div>
    </div>

    <section class="variants" aria-label="Variants">
        <Bookmark size={14} />
        <span class="vlabel">Variants</span>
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
    </section>

    {#each groups as g (g.name)}
        <section class="group">
            {#if groups.length > 1 || g.name !== "General"}
                <button class="ghead" aria-expanded={!collapsed[g.name]} onclick={() => (collapsed[g.name] = !collapsed[g.name])}>
                    <span class="chev" class:closed={collapsed[g.name]}><ChevronDown size={15} /></span>
                    <span class="gname">{g.name}</span>
                    <span class="gcount">{g.items.length}</span>
                </button>
            {/if}
            {#if !collapsed[g.name]}
                <div class="list">
                    {#each g.items as p (p.name)}
                        {@const r = range(p)}
                        {@const changed = isChanged(p)}
                        <div class="row" class:changed class:est={p.estimated}>
                            <div class="head">
                                <span class="name" title={p.name}>{label(p.name)}</span>
                                <span class="value">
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
                                </span>
                            </div>
                            <input
                                class="slider"
                                type="range"
                                min={Math.min(r.min, values[p.name] ?? r.min)}
                                max={Math.max(r.max, values[p.name] ?? r.max)}
                                step={r.step}
                                value={values[p.name]}
                                disabled={running}
                                aria-label={label(p.name) + " slider"}
                                oninput={(e) => (values[p.name] = Number(e.currentTarget.value))}
                                onchange={(e) => set(p.name, e.currentTarget.value)}
                            />
                            <div class="meta">
                                {#if p.source}<span class="src {p.source}">{SOURCE_LABEL[p.source] || p.source}</span>{/if}
                                {#if p.note}<span class="comment selectable" title={p.comment}>{p.note}</span>{/if}
                                {#if changed}<span class="was">was {baseline[p.name]}</span>{/if}
                                {#if r.fixed}<span class="limits" title="Range set in model.py">{r.min}–{r.max}</span>{/if}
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
    {/each}
</div>

<style>
    .params {
        position: absolute;
        inset: 0;
        overflow: auto;
        padding: 22px 24px 40px;
        background: var(--bg-1);
    }
    header {
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        gap: 16px;
        max-width: 760px;
        margin: 0 auto 14px;
    }
    h2 {
        margin: 0 0 4px;
        font-size: 17px;
        font-weight: 620;
    }
    header p {
        margin: 0;
        color: var(--muted);
        font-size: 13px;
    }
    .note, .status, .toolbar, .list, .output, .card, .estnote, .variants, .group {
        max-width: 760px;
        margin-left: auto;
        margin-right: auto;
    }
    .note {
        margin-bottom: 12px;
        padding: 9px 12px;
        border-radius: 10px;
        background: var(--bg-2);
        color: var(--text-2);
        font-size: 13px;
    }
    .status {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-bottom: 12px;
        font-size: 13px;
        color: var(--text-2);
    }
    .status.ok { color: var(--ok); }
    .status.error { color: var(--bad); }
    .output {
        margin-bottom: 12px;
        padding: 10px 12px;
        border-radius: 10px;
        background: var(--bg-2);
        font-size: 11.5px;
        white-space: pre-wrap;
        max-height: 180px;
        overflow: auto;
    }
    .search {
        display: flex;
        align-items: center;
        gap: 8px;
        height: 36px;
        padding: 0 12px;
        margin-bottom: 12px;
        border: 1px solid var(--line);
        border-radius: 10px;
        background: var(--surface);
        color: var(--muted);
    }
    .search input {
        flex: 1;
        border: 0;
        outline: none;
        background: transparent;
        font-size: 13px;
    }
    .list {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
        gap: 10px;
    }
    .row {
        padding: 12px 14px;
        border: 1px solid var(--line);
        border-radius: 14px;
        background: var(--surface);
        transition: border-color 0.2s;
    }
    .row.changed {
        border-color: var(--accent);
    }
    .head {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 10px;
    }
    .name {
        font-size: 12.5px;
        font-weight: 600;
        letter-spacing: 0.02em;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }
    .num {
        width: 96px;
        height: 30px;
        padding: 0 8px;
        border: 1px solid var(--line-2);
        border-radius: 8px;
        background: var(--bg-1);
        font: inherit;
        font-size: 13px;
        font-variant-numeric: tabular-nums;
        text-align: right;
    }
    .slider {
        width: 100%;
        margin: 10px 0 2px;
        accent-color: var(--accent);
    }
    .meta {
        display: flex;
        justify-content: space-between;
        gap: 10px;
        margin-top: 4px;
        font-size: 11.5px;
        color: var(--muted);
    }
    .comment {
        overflow: hidden;
        text-overflow: ellipsis;
        display: -webkit-box;
        -webkit-line-clamp: 2;
        -webkit-box-orient: vertical;
    }
    .was {
        flex: none;
        color: var(--text-2);
    }
    .toolbar {
        display: flex;
        gap: 10px;
        align-items: center;
        margin-bottom: 10px;
    }
    .toolbar .search { flex: 1; margin-bottom: 0; }
    .chips {
        display: flex;
        gap: 4px;
        padding: 3px;
        border-radius: 10px;
        background: var(--bg-2);
    }
    .chips button {
        height: 28px;
        padding: 0 10px;
        font: inherit;
        font-size: 12px;
        color: var(--text-2);
        background: none;
        border: 0;
        border-radius: 7px;
        cursor: pointer;
        white-space: nowrap;
    }
    .chips button.on { color: var(--text); background: var(--surface); box-shadow: 0 1px 2px rgb(0 0 0 / 0.08); }
    .chips button:disabled { opacity: 0.5; cursor: default; }
    .card {
        margin-bottom: 12px;
        padding: 12px 14px;
        border: 1px solid var(--line);
        border-radius: 14px;
        background: var(--surface);
    }
    .card h3 {
        display: flex;
        align-items: center;
        justify-content: space-between;
        margin: 0 0 8px;
        font-size: 13px;
        font-weight: 620;
    }
    .tally { font-weight: 500; color: var(--bad); font-size: 12px; }
    .tally.allok { color: var(--ok); }
    .reqs ul { margin: 0; padding: 0; list-style: none; display: grid; gap: 5px; }
    .reqs li {
        display: grid;
        grid-template-columns: 16px 1fr auto auto;
        align-items: center;
        gap: 8px;
        font-size: 12.5px;
        color: var(--ok);
    }
    .reqs li.fail { color: var(--bad); }
    .rname { color: var(--text); }
    .rval { color: var(--text); font-variant-numeric: tabular-nums; }
    .rtarget { color: var(--muted); font-variant-numeric: tabular-nums; min-width: 70px; text-align: right; }
    .estnote {
        display: flex;
        align-items: center;
        gap: 8px;
        margin-bottom: 12px;
        padding: 9px 12px;
        font-size: 12.5px;
        color: var(--text);
        border-radius: 10px;
        background: color-mix(in srgb, #f5a524 16%, var(--bg-1));
        border: 1px solid color-mix(in srgb, #f5a524 40%, transparent);
    }
    .estnote :global(svg) { color: #c27c0e; flex: none; }
    .estnote span { flex: 1; }
    .link {
        padding: 0;
        font: inherit;
        font-size: 12.5px;
        color: var(--accent);
        background: none;
        border: 0;
        cursor: pointer;
        white-space: nowrap;
    }
    .variants {
        display: flex;
        flex-wrap: wrap;
        align-items: center;
        gap: 6px;
        margin-bottom: 16px;
        font-size: 12.5px;
        color: var(--text-2);
    }
    .vlabel { margin-right: 4px; }
    .variant {
        display: inline-flex;
        align-items: center;
        border: 1px solid var(--line-2);
        border-radius: 8px;
        overflow: hidden;
    }
    .variant button {
        height: 26px;
        font: inherit;
        font-size: 12px;
        color: var(--text);
        background: var(--surface);
        border: 0;
        cursor: pointer;
    }
    .vapply { padding: 0 9px; }
    .vdel { display: grid; place-items: center; width: 24px; color: var(--muted) !important; border-left: 1px solid var(--line) !important; }
    .variant button:hover:not(:disabled) { background: var(--bg-2); }
    .variants form { display: flex; gap: 6px; flex: 1; min-width: 200px; }
    .variants input {
        flex: 1;
        height: 28px;
        padding: 0 10px;
        font: inherit;
        font-size: 12.5px;
        border: 1px dashed var(--line-2);
        border-radius: 8px;
        background: transparent;
    }
    .group { margin-bottom: 14px; }
    .ghead {
        display: flex;
        align-items: center;
        gap: 6px;
        width: 100%;
        margin-bottom: 8px;
        padding: 4px 0;
        font: inherit;
        color: var(--text);
        background: none;
        border: 0;
        cursor: pointer;
        text-align: left;
    }
    .chev { display: grid; color: var(--muted); transition: transform 0.15s; }
    .chev.closed { transform: rotate(-90deg); }
    .gname { font-size: 13px; font-weight: 620; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .gcount { font-size: 11.5px; color: var(--muted); }
    .value { display: inline-flex; align-items: center; gap: 5px; }
    .unit { min-width: 18px; font-size: 12px; color: var(--muted); }
    .row.est { border-style: dashed; }
    .src {
        flex: none;
        padding: 1px 6px;
        font-size: 10.5px;
        font-weight: 560;
        border-radius: 5px;
        color: var(--text-2);
        background: var(--bg-2);
    }
    .src.estimated { color: #8a5a00; background: color-mix(in srgb, #f5a524 22%, var(--bg-1)); }
    .src.drawing, .src.spec, .src.standard { color: var(--ok); background: color-mix(in srgb, currentColor 12%, var(--bg-1)); }
    .limits { flex: none; color: var(--muted); font-variant-numeric: tabular-nums; }
    .meta { align-items: flex-start; }
    .meta .comment { flex: 1; }
    .derived {
        display: flex;
        flex-wrap: wrap;
        gap: 6px 14px;
        margin-top: 8px;
        padding: 0 2px;
        font-size: 11.5px;
        color: var(--muted);
    }
    .derived span { display: inline-flex; align-items: center; gap: 4px; }
    .derived b { font-weight: 560; color: var(--text-2); }
    .derived code { font-family: var(--mono, monospace); font-size: 11px; }
</style>
