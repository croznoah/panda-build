<script>
    import { untrack } from "svelte";
    import { RotateCcw, LoaderCircle, Check, CircleAlert, Search } from "@lucide/svelte";

    // params: [{ name, value, text, comment, decimals }] from model.py.
    let { projectId, params = [], running = false, onchanged } = $props();

    let values = $state({});
    let baseline = $state({});
    let pending = {};
    let timer = null;
    let status = $state(null); // { kind: "busy" | "ok" | "error", text, output }
    let filter = $state("");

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

    const label = (name) => name.replace(/_/g, " ");
    const changedCount = $derived(params.filter((p) => baseline[p.name] !== undefined && baseline[p.name] !== values[p.name]).length);
    const shown = $derived(filter.trim() ? params.filter((p) => (p.name + " " + p.comment).toLowerCase().includes(filter.trim().toLowerCase())) : params);

    // Slider range around the value the agent chose, so dragging stays sensible.
    function range(p) {
        const base = baseline[p.name] ?? p.value;
        const step = p.decimals > 0 ? Math.pow(10, -Math.min(p.decimals, 2)) : 1;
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

    async function flush() {
        const changes = pending;
        pending = {};
        if (!Object.keys(changes).length) return;
        status = { kind: "busy", text: "Rebuilding the model…" };
        const r = await window.panda.params.set(projectId, { ...changes });
        if (r?.error) {
            status = { kind: "error", text: r.error, output: r.output };
            for (const p of params) if (p.name in changes) values[p.name] = p.value;
        } else {
            status = { kind: "ok", text: "Model updated" };
            onchanged?.(r.params);
            setTimeout(() => status?.kind === "ok" && (status = null), 2200);
        }
    }

    function reset() {
        for (const p of params) if (baseline[p.name] !== undefined && baseline[p.name] !== values[p.name]) set(p.name, baseline[p.name]);
        clearTimeout(timer);
        timer = setTimeout(flush, 0);
    }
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

    {#if params.length > 10}
        <label class="search"><Search size={14} /><input placeholder="Filter parameters" bind:value={filter} /></label>
    {/if}

    <div class="list">
        {#each shown as p (p.name)}
            {@const r = range(p)}
            {@const changed = baseline[p.name] !== undefined && baseline[p.name] !== values[p.name]}
            <div class="row" class:changed>
                <div class="head">
                    <span class="name" title={p.name}>{label(p.name)}</span>
                    <input
                        class="num"
                        type="number"
                        step={r.step}
                        value={values[p.name]}
                        disabled={running}
                        aria-label={label(p.name)}
                        onchange={(e) => set(p.name, e.currentTarget.value, true)}
                        onkeydown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                    />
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
                {#if p.comment || changed}
                    <div class="meta">
                        {#if p.comment}<span class="comment selectable">{p.comment}</span>{/if}
                        {#if changed}<span class="was">was {baseline[p.name]}</span>{/if}
                    </div>
                {/if}
            </div>
        {/each}
    </div>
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
    .note, .status, .search, .list, .output {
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
</style>
