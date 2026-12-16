<script>
    // The design's parameters, on the canvas. Built to stay calm with hundreds of
    // values: sections fold (the first stays open), calculated values hide until
    // asked for, search flattens everything, and a part filter narrows it to the
    // values that shape one part. Hovering a value fades the parts it does not
    // touch. Drag a name to scrub a value; type a number or a sum (56+4).
    import { SlidersHorizontal, Search, X, ChevronRight, Undo2, LoaderCircle, CircleCheck, CircleAlert, RotateCcw, Sparkles, Lock, TriangleAlert, ShieldCheck } from "@lucide/svelte";
    import { fly, slide } from "svelte/transition";
    import { cubicOut } from "svelte/easing";
    import { prefersReducedMotion } from "svelte/motion";
    import { onMount, untrack } from "svelte";
    import { partLabel } from "./part-label.js";

    // parts: the loaded parts ({ name, info: { source, label }, reference }).
    // scope: the selected part name, or null for the whole assembly.
    let { projectId, version, filesVersion, parts = [], locked = false, scope = $bindable(null), onfocus, onclose, askPanda } = $props();

    let info = $state(null);
    let loadError = $state("");
    let query = $state("");
    let open = $state(new Set());
    let derivedShown = $state(new Set());
    let drafts = $state({}); // name -> text being typed or scrubbed
    let busy = $state(null); // { names, parts } while a rebuild runs
    let result = $state(null); // the last rebuild's outcome
    let undo = $state([]); // [{ name, from, to }]
    let edited = $state({}); // name -> value when the panel first saw it, for edited dots and resets
    let seq = 0;
    let sweeping = $state(null); // { done, total } while the range check runs
    let narrowing = $state(false);

    async function load() {
        const mine = ++seq;
        const r = await window.panda.params.read(projectId, info ? "refresh" : undefined);
        if (mine !== seq) return;
        loadError = r?.error || "";
        if (r?.error) return;
        info = r;
        sweeping = r.sweeping || null;
        // The first section starts open; the rest wait to be asked for.
        if (!open.size) {
            const first = groupsOf(r.params)[0];
            if (first) open = new Set([first.name]);
        }
    }
    $effect(() => {
        version;
        filesVersion;
        projectId;
        untrack(load);
    });
    $effect(() => {
        projectId;
        untrack(() => {
            info = null;
            open = new Set();
            undo = [];
            edited = {};
            result = null;
            query = "";
            scope = null;
        });
    });
    onMount(() => {
        const key = (e) => {
            if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z" && !e.shiftKey && undo.length && !e.target.closest?.("input:not(.search)")) {
                e.preventDefault();
                undoLast();
            }
        };
        addEventListener("keydown", key);
        const off = window.panda.on.sweep((e) => {
            if (e.projectId !== projectId) return;
            if (e.running) sweeping = { done: e.done, total: e.total };
            else {
                sweeping = null;
                load();
            }
        });
        return () => {
            removeEventListener("keydown", key);
            off();
            onfocus?.(null);
        };
    });

    // ---- what to show ----------------------------------------------------
    const params = $derived(info?.params || []);
    const byName = $derived(new Map(params.map((p) => [p.name, p])));
    // parts/<file>.py -> the exported parts built from it.
    const exportsOf = $derived.by(() => {
        const map = new Map();
        for (const p of parts) {
            const src = p.info?.source;
            if (src) map.set(src, [...(map.get(src) || []), p.name]);
        }
        return map;
    });
    // Parameter -> the exported parts it shapes (empty when it is not known).
    const shapes = $derived.by(() => {
        const map = new Map();
        for (const [file, names] of Object.entries(info?.parts || {})) {
            const targets = exportsOf.get(file) || [];
            for (const n of names) map.set(n, [...(map.get(n) || []), ...targets]);
        }
        return map;
    });
    const filterParts = $derived(parts.filter((p) => !p.reference && p.info?.source && info?.parts?.[p.info.source]?.length));
    const scopePart = $derived(filterParts.find((p) => p.name === scope) || null);
    const inScope = (p) => !scopePart || (info?.parts?.[scopePart.info.source] || []).includes(p.name);

    function groupsOf(list) {
        const groups = [];
        for (const p of list) {
            const name = p.group || "Parameters";
            let g = groups.find((x) => x.name === name);
            if (!g) groups.push((g = { name, params: [] }));
            g.params.push(p);
        }
        return groups;
    }
    const words = $derived(query.trim().toLowerCase().split(/\s+/).filter(Boolean));
    const matches = (p) => words.every((w) => `${p.label} ${p.name} ${p.description} ${p.group || ""}`.toLowerCase().includes(w));
    const visible = $derived(params.filter((p) => inScope(p) && (!words.length || matches(p))));
    const groups = $derived(groupsOf(visible));
    const editableCount = $derived(params.filter((p) => p.editable).length);

    // ---- values ------------------------------------------------------------
    const round = (v, p) => (p.integer ? Math.round(v) : +Number(v).toFixed(4));
    function show(v, p) {
        if (p.integer) return String(Math.round(v));
        const a = Math.abs(v);
        const digits = a >= 1000 ? 0 : a >= 100 ? 1 : a >= 1 ? 2 : 3;
        return String(+Number(v).toFixed(digits));
    }
    // A step that suits the number: 0.1 mm for 56 mm, 1 for 340, 0.01 for 0.6.
    function stepOf(p) {
        if (p.integer) return 1;
        if (p.min != null && p.max != null) return niceStep((p.max - p.min) / 100);
        const a = Math.abs(p.value) || 1;
        return a >= 100 ? 1 : a >= 10 ? 0.1 : a >= 1 ? 0.05 : 0.01;
    }
    function niceStep(x) {
        const e = 10 ** Math.floor(Math.log10(x || 1));
        return [1, 2, 5, 10].map((k) => k * e).find((s) => s >= x) || e;
    }
    const clamp = (v, p) => Math.min(p.max ?? Infinity, Math.max(p.min ?? -Infinity, v));
    // "56", "56+4", "=2*28", "(80-4)/2": plain arithmetic, parsed here (the page allows no eval).
    function evaluate(text) {
        const src = String(text).trim().replace(/^=/, "").replace(/,/g, ".");
        const tokens = src.match(/\d*\.?\d+(?:e[-+]?\d+)?|[-+*/()]|\S/gi) || [];
        let i = 0;
        const peek = () => tokens[i];
        const factor = () => {
            const t = tokens[i++];
            if (t === "-") return -factor();
            if (t === "+") return factor();
            if (t === "(") {
                const v = sum();
                if (tokens[i++] !== ")") return NaN;
                return v;
            }
            return /^\d*\.?\d+(e[-+]?\d+)?$/i.test(t || "") ? Number(t) : NaN;
        };
        const product = () => {
            let v = factor();
            while (peek() === "*" || peek() === "/") v = tokens[i++] === "*" ? v * factor() : v / factor();
            return v;
        };
        const sum = () => {
            let v = product();
            while (peek() === "+" || peek() === "-") v = tokens[i++] === "+" ? v + product() : v - product();
            return v;
        };
        if (!tokens.length) return NaN;
        const v = sum();
        return i === tokens.length && Number.isFinite(v) ? v : NaN;
    }
    const current = (p) => (drafts[p.name] != null && !Number.isNaN(Number(drafts[p.name])) ? Number(drafts[p.name]) : p.value);

    async function commit(list, { record = true } = {}) {
        list = list.filter((e) => {
            const p = byName.get(e.name);
            return p?.editable && Number.isFinite(e.value) && round(e.value, p) !== round(p.value, p);
        });
        if (!list.length || locked) return;
        for (const e of list) {
            const p = byName.get(e.name);
            if (!(e.name in edited)) edited = { ...edited, [e.name]: p.value };
            if (record) undo = [...undo.slice(-49), { name: e.name, from: p.value, to: e.value }];
            // Show the new value at once; the file is the truth once it reloads.
            p.value = round(e.value, p);
        }
        const targets = [...new Set(list.flatMap((e) => shapes.get(e.name) || []))];
        busy = { names: list.map((e) => e.name), parts: targets };
        result = null;
        const r = await window.panda.params.set(projectId, list.map((e) => ({ name: e.name, value: round(e.value, byName.get(e.name)) })));
        busy = null;
        if (r?.queued) return;
        result = r;
        for (const e of list) delete drafts[e.name];
        load();
    }

    function undoLast() {
        const last = undo.at(-1);
        if (!last) return;
        undo = undo.slice(0, -1);
        commit([{ name: last.name, value: last.from }], { record: false });
    }

    function reset(p) {
        if (p.name in edited) commit([{ name: p.name, value: edited[p.name] }]);
    }

    function onkey(e, p) {
        if (e.key === "Enter") {
            e.preventDefault();
            e.currentTarget.blur();
        } else if (e.key === "Escape") {
            e.stopPropagation();
            delete drafts[p.name];
            e.currentTarget.blur();
        } else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
            e.preventDefault();
            const k = (e.shiftKey ? 10 : e.altKey ? 0.1 : 1) * stepOf(p) * (e.key === "ArrowUp" ? 1 : -1);
            const base = evaluate(drafts[p.name] ?? p.value);
            drafts[p.name] = show(clamp((Number.isNaN(base) ? p.value : base) + k, p), p);
        }
    }
    function onblur(p) {
        const text = drafts[p.name];
        if (text == null) return;
        const v = evaluate(text);
        if (Number.isNaN(v)) {
            delete drafts[p.name];
            return;
        }
        commit([{ name: p.name, value: clamp(v, p) }]);
    }

    // Drag a parameter's name sideways to scrub its value; release to rebuild.
    let scrub = null;
    function scrubStart(e, p) {
        if (!p.editable || locked || e.button !== 0) return;
        e.preventDefault();
        e.currentTarget.setPointerCapture(e.pointerId);
        scrub = { p, x: e.clientX, start: p.value, moved: false };
    }
    function scrubMove(e) {
        if (!scrub) return;
        const dx = e.clientX - scrub.x;
        if (!scrub.moved && Math.abs(dx) < 3) return;
        scrub.moved = true;
        const p = scrub.p;
        const per = (e.shiftKey ? 10 : e.altKey ? 0.1 : 1) * stepOf(p) / (p.integer ? 8 : 4);
        const v = clamp(scrub.start + Math.round((dx * per) / stepOf(p)) * stepOf(p), p);
        drafts[p.name] = show(v, p);
    }
    function scrubEnd() {
        if (!scrub) return;
        const { p, moved } = scrub;
        scrub = null;
        if (moved && drafts[p.name] != null) commit([{ name: p.name, value: Number(drafts[p.name]) }]);
        else document.getElementById(`param-${p.name}`)?.focus();
    }

    function hover(p) {
        const names = p ? shapes.get(p.name) : null;
        onfocus?.(names?.length ? new Set(names) : null);
    }

    function toggle(name) {
        const next = new Set(open);
        next.has(name) ? next.delete(name) : next.add(name);
        open = next;
    }
    function toggleDerived(name) {
        const next = new Set(derivedShown);
        next.has(name) ? next.delete(name) : next.add(name);
        derivedShown = next;
    }
    const editedIn = (g) => g.params.filter((p) => p.name in edited && round(p.value, p) !== round(edited[p.name], p)).length;
    const fraction = (p) => (p.min != null && p.max != null && p.max > p.min ? (clamp(current(p), p) - p.min) / (p.max - p.min) : null);
    const ms = (t) => (prefersReducedMotion.current ? 0 : t);

    const failing = $derived(result?.requirements?.filter((r) => !r.passed) || []);

    // ---- range check -------------------------------------------------------
    // What building the design at each range's ends found (runtime/lib/sweep.py).
    const checked = (p) => info?.sweep?.params?.[p.name] || null;
    const broken = $derived(params.filter((p) => p.editable && checked(p)?.safe));
    const rangesChecked = $derived(params.filter((p) => p.editable && checked(p)).length);
    // Where a value stops working: the first failing end beyond it, with why.
    function limitFor(p, v) {
        const r = checked(p);
        if (!r?.safe) return null;
        const [lo, hi] = r.safe;
        if (v > hi + 1e-9 && r.max.ok === false) return { side: "above", at: hi, reason: r.max.reason };
        if (v < lo - 1e-9 && r.min.ok === false) return { side: "below", at: lo, reason: r.min.reason };
        return null;
    }
    const rangeTip = (p) => {
        const r = checked(p);
        if (!r) return "";
        if (!r.safe) return r.narrowed ? "Range narrowed to what builds" : `Builds and passes its checks from ${show(p.min, p)} to ${show(p.max, p)}`;
        return [r.min, r.max].filter((e) => e.ok === false).map((e) => `Fails at ${show(e.value, p)}: ${e.reason}`).join("\n") + `\nWorks from ${show(r.safe[0], p)} to ${show(r.safe[1], p)}`;
    };
    // The parts of the track the range check found broken, as [from%, to%].
    function badZones(p) {
        const r = checked(p);
        if (!r?.safe || p.min == null || p.max == null || p.max <= p.min) return [];
        const pct = (v) => ((v - p.min) / (p.max - p.min)) * 100;
        const zones = [];
        if (r.min.ok === false) zones.push([0, pct(r.safe[0])]);
        if (r.max.ok === false) zones.push([pct(r.safe[1]), 100]);
        return zones;
    }
    async function narrow() {
        narrowing = true;
        const r = await window.panda.params.narrow(projectId);
        narrowing = false;
        if (r?.error) result = { ok: false, error: r.error };
        load();
    }
    function fixRanges() {
        const lines = broken.map((p) => {
            const r = checked(p);
            return `${p.label} (${p.name}) works ${show(r.safe[0], p)} to ${show(r.safe[1], p)}${p.unit ? " " + p.unit : ""}; ${[r.min, r.max].filter((e) => e.ok === false).map((e) => `at ${show(e.value, p)}: ${e.reason}`).join("; ")}`;
        });
        askPanda?.(`The range check found parameters that don't hold across their stated ranges:\n${lines.map((l) => "- " + l).join("\n")}\nFix the design so these ranges work, or narrow a range where the limit is real.`);
    }
    const nameList = (list) => list.map((n) => byName.get(n)?.label || n).join(", ");
    const partNames = (list) => list.map((n) => partLabel(parts.find((p) => p.name === n) || { name: n, info: {} })).join(", ");
</script>

<div class="params" transition:fly={{ x: 14, duration: ms(220), easing: cubicOut }} role="dialog" aria-label="Parameters">
    <header>
        <SlidersHorizontal size={14} />
        <h3>Parameters</h3>
        {#if editableCount}<span class="count">{editableCount}</span>{/if}
        <span class="grow"></span>
        <button class="icon" onclick={undoLast} disabled={!undo.length || locked || !!busy} title="Undo last change (Ctrl+Z)" aria-label="Undo last change"><Undo2 size={14} /></button>
        <button class="icon" onclick={onclose} title="Close (P)" aria-label="Close parameters"><X size={14} /></button>
    </header>

    {#if locked}
        <div class="locked" transition:slide={{ duration: ms(180), easing: cubicOut }}><Lock size={12} /> Editing resumes when Panda finishes.</div>
    {/if}

    {#if params.length}
        <div class="filters">
            <div class="search">
                <Search size={14} />
                <input class="search" bind:value={query} placeholder="Search" aria-label="Search parameters" spellcheck="false"
                    onkeydown={(e) => {
                        if (e.key !== "Escape") return;
                        e.stopPropagation();
                        if (query) query = "";
                        else onclose();
                    }} />
                {#if query}<button class="clear" onclick={() => (query = "")} aria-label="Clear search"><X size={12} /></button>{/if}
            </div>
            {#if filterParts.length > 1}
                <select aria-label="Filter by part" value={scopePart?.name || ""} onchange={(e) => { scope = e.currentTarget.value || null; onfocus?.(null); }}
                    title={scopePart ? partLabel(scopePart) : "All parts"}
                    onpointerenter={() => scopePart && onfocus?.(new Set([scopePart.name]))}
                    onpointerleave={() => onfocus?.(null)}>
                    <option value="">All parts</option>
                    {#each filterParts as c (c.name)}
                        <option value={c.name}>{partLabel(c)}</option>
                    {/each}
                </select>
            {/if}
        </div>
        {#if sweeping || info?.sweep}
            <div class="ranges" transition:slide={{ duration: ms(180), easing: cubicOut }} class:bad={broken.length && !sweeping}>
                {#if sweeping}
                    <LoaderCircle size={12} class="spin" />
                    <span class="rtext">Checking ranges{sweeping.total ? ` ${sweeping.done}/${sweeping.total}` : "…"}</span>
                {:else if broken.length}
                    <TriangleAlert size={12} />
                    <span class="rtext" title={broken.map((p) => `${p.label}: ${rangeTip(p).replace(/\n/g, " · ")}`).join("\n")}>{broken.length} {broken.length === 1 ? "range failed" : "ranges failed"}</span>
                    <button onclick={narrow} disabled={narrowing || locked} title="Rewrite the ranges in the source to what was shown to work">Limit ranges</button>
                    {#if askPanda}<button onclick={fixRanges} disabled={locked} title="Ask Panda to make the design work across the stated ranges">Fix with Panda</button>{/if}
                {:else if rangesChecked}
                    <ShieldCheck size={12} />
                    <span class="rtext">{rangesChecked} range{rangesChecked === 1 ? "" : "s"} passed</span>
                {/if}
            </div>
        {/if}
    {/if}

    <div class="list" role="presentation" onpointerleave={() => hover(null)}>
        {#if loadError}
            <p class="empty error">{loadError}</p>
        {:else if !info}
            <p class="empty"><LoaderCircle size={14} class="spin" /> Reading parameters…</p>
        {:else if !params.length}
            <div class="empty">
                <p>This design has no adjustable dimensions yet.</p>
                {#if askPanda}
                    <button class="ask" onclick={() => askPanda("Move this design's key dimensions into params.py, grouped in sections with units and sensible ranges, so I can adjust them in the parameters panel.")}><Sparkles size={13} /> Ask Panda to add them</button>
                {/if}
            </div>
        {:else if !visible.length}
            <p class="empty">No parameters match “{query}”.</p>
        {:else}
            {#each groups as g (g.name)}
                {@const flat = words.length > 0}
                {@const isOpen = flat || open.has(g.name) || groups.length === 1}
                {@const editable = g.params.filter((p) => p.editable)}
                {@const derived = g.params.filter((p) => !p.editable)}
                {@const changed = editedIn(g)}
                <section class="group">
                    {#if groups.length > 1 || flat}
                        <button class="ghead" onclick={() => toggle(g.name)} aria-expanded={isOpen} disabled={flat}>
                            {#if !flat}<span class="chev" class:open={isOpen}><ChevronRight size={13} /></span>{/if}
                            <span class="gname">{g.name}</span>
                            <span class="gmeta">{#if changed}<i class="dot"></i>{changed} changed{" · "}{/if}{editable.length}</span>
                        </button>
                    {/if}
                    {#if isOpen}
                        <div class="rows" transition:slide={{ duration: ms(200), easing: cubicOut }}>
                            {#each editable as p (p.name)}
                                {@const f = fraction(p)}
                                {@const was = edited[p.name]}
                                {@const isEdited = p.name in edited && round(p.value, p) !== round(was, p)}
                                {@const working = busy?.names.includes(p.name)}
                                {@const range = checked(p)}
                                {@const limit = limitFor(p, current(p))}
                                <div class="row" role="group" class:working class:risky={limit} onpointerenter={() => hover(p)} title={[p.description || p.name, rangeTip(p)].filter(Boolean).join("\n")}>
                                    <span class="name" class:scrubbable={!locked} role="slider" tabindex="-1" aria-valuenow={current(p)} aria-label={p.label}
                                        onpointerdown={(e) => scrubStart(e, p)} onpointermove={scrubMove} onpointerup={scrubEnd} onpointercancel={scrubEnd}>
                                        {#if isEdited}<i class="dot" title={`Was ${show(was, p)}${p.unit ? " " + p.unit : ""}`}></i>{/if}
                                        <span class="label">{p.label}</span>
                                        {#if range?.safe}<span class="warn" aria-label="Range failed"><TriangleAlert size={11} /></span>{/if}
                                    </span>
                                    <span class="field" class:invalid={drafts[p.name] != null && Number.isNaN(evaluate(drafts[p.name]))}>
                                        <input aria-label={p.label} id={`param-${p.name}`} value={drafts[p.name] ?? show(p.value, p)} disabled={locked} inputmode="decimal" spellcheck="false"
                                            oninput={(e) => (drafts[p.name] = e.currentTarget.value)} onkeydown={(e) => onkey(e, p)} onblur={() => onblur(p)} onfocus={(e) => e.currentTarget.select()} />
                                        {#if p.unit}<span class="unit">{p.unit}</span>{/if}
                                        {#if working}<LoaderCircle size={12} class="spin" />{/if}
                                    </span>
                                    {#if isEdited && !locked}
                                        <button class="reset" onclick={() => reset(p)} title={`Back to ${show(was, p)}${p.unit ? " " + p.unit : ""}`} aria-label={`Reset ${p.label}`}><RotateCcw size={11} /></button>
                                    {:else}<span class="reset-space"></span>{/if}
                                    {#if f != null}
                                        <span class="track" class:shown={range?.safe} aria-hidden="true">
                                            {#each badZones(p) as [a, b], i (i)}<span class="zone" style:left={`${a}%`} style:width={`${b - a}%`}></span>{/each}
                                            <span class="fill" style:width={`${f * 100}%`}></span>
                                        </span>
                                    {/if}
                                </div>
                                {#if range?.safe && !limit}
                                    <p class="safe">Tested range {show(range.safe[0], p)}–{show(range.safe[1], p)} {p.unit || ""}</p>
                                {/if}
                                {#if limit}
                                    <p class="why" transition:slide={{ duration: ms(160) }}>Fails {limit.side} {show(limit.at, p)}{p.unit ? " " + p.unit : ""}: {limit.reason}</p>
                                {/if}
                            {/each}
                            {#if derived.length}
                                {#if derivedShown.has(g.name) || flat}
                                    <div transition:slide={{ duration: ms(200), easing: cubicOut }}>
                                        {#each derived as p (p.name)}
                                            <div class="row derived" role="group" onpointerenter={() => hover(p)} title={`${p.name} = ${p.expr}`}>
                                                <span class="name"><span class="label">{p.label}</span></span>
                                                <span class="field"><span class="calc">{show(p.value, p)}</span>{#if p.unit}<span class="unit">{p.unit}</span>{/if}</span>
                                                <span class="reset-space"></span>
                                            </div>
                                        {/each}
                                    </div>
                                {/if}
                                {#if !flat}
                                    <button class="more" onclick={() => toggleDerived(g.name)}>{derivedShown.has(g.name) ? "Hide" : "Show"} {derived.length} calculated value{derived.length === 1 ? "" : "s"}</button>
                                {/if}
                            {/if}
                        </div>
                    {/if}
                </section>
            {/each}
        {/if}
    </div>

    {#if busy || result}
        <footer class:bad={result && (!result.ok || failing.length)} transition:slide={{ duration: ms(180) }}>
            {#if busy}
                <LoaderCircle size={13} class="spin" />
                <span>Rebuilding{busy.parts.length ? " " + partNames(busy.parts) : ""}…</span>
            {:else if result?.error}
                <CircleAlert size={13} />
                <span class="msg" title={result.error}>Didn’t build: {result.error}</span>
                <span class="actions">
                    {#if undo.length}<button onclick={undoLast}>Undo</button>{/if}
                    {#if askPanda}<button onclick={() => askPanda(`I changed ${nameList(result.changes?.map((c) => c.name) || [])} in the parameters panel and the model stopped building: ${result.error}. Please fix it.`)}>Ask Panda</button>{/if}
                </span>
            {:else if result?.ok}
                {#if failing.length}<CircleAlert size={13} />{:else}<CircleCheck size={13} />{/if}
                <span class="msg" title={[...failing.map((r) => "Fails: " + r.text), ...(result.warnings || [])].join("\n")}>
                    {result.rebuilt?.length ? `Rebuilt ${partNames(result.rebuilt)}` : "Rebuilt"} in {result.seconds?.toFixed(1)} s{#if result.requirements?.length}{" · "}{failing.length ? `${failing.length} check${failing.length === 1 ? "" : "s"} fail: ${failing[0].text}` : `all ${result.requirements.length} checks pass`}{/if}{#if result.warnings?.length}{" · "}{result.warnings.length} warning{result.warnings.length === 1 ? "" : "s"}{/if}
                </span>
            {/if}
        </footer>
    {/if}
</div>

<style>
    button, .row, .ranges, .search, footer {
        transition: background-color 150ms, color 150ms, opacity 150ms, box-shadow 150ms;
    }
    .reset :global(svg) { animation: state-in 160ms var(--ease); }
    .params {
        --control-bg: var(--bg-2);
        position: absolute;
        top: 14px;
        right: 14px;
        bottom: 14px;
        width: var(--panel-width);
        display: flex;
        flex-direction: column;
        background: var(--raised);
        backdrop-filter: blur(14px);
        border: 1px solid var(--line);
        box-shadow: var(--shadow);
        border-radius: 18px;
        overflow: hidden;
        z-index: 3;
    }
    /* The raised panel and bg-2 are nearly identical in dark mode. */
    :global([data-theme="dark"]) .params {
        --control-bg: var(--accent-bg);
        --focus-border: var(--muted);
    }
    header {
        display: flex;
        align-items: center;
        gap: 7px;
        padding: 12px 10px 8px 14px;
        color: var(--text);
    }
    h3 {
        margin: 0;
        font-size: 13px;
        font-weight: 650;
    }
    .count {
        font-size: 11px;
        color: var(--muted);
        font-variant-numeric: tabular-nums;
    }
    .grow {
        flex: 1;
    }
    .icon {
        display: grid;
        place-items: center;
        width: 26px;
        height: 26px;
        border-radius: 8px;
        color: var(--muted);
    }
    .icon:hover:not(:disabled) {
        background: var(--control-bg);
        color: var(--text);
    }
    .icon:disabled {
        opacity: 0.35;
    }
    .locked {
        display: flex;
        align-items: center;
        gap: 6px;
        margin: 0 10px 6px;
        padding: 6px 10px;
        border-radius: 10px;
        font-size: 11.5px;
        color: var(--muted);
        background: var(--control-bg);
    }
    .filters {
        display: flex;
        gap: 8px;
        margin: 0 12px;
    }
    select {
        max-width: 46%;
        padding: 0 6px;
        border-radius: 9px;
        border: 1px solid var(--line-2);
        background: var(--surface);
        font-size: 12px;
        text-overflow: ellipsis;
        cursor: pointer;
    }
    div.search {
        flex: 1;
        min-width: 0;
        display: flex;
        align-items: center;
        gap: 7px;
        padding: 0 8px 0 10px;
        height: 32px;
        border-radius: 10px;
        background: var(--control-bg);
        color: var(--muted);
    }
    .search input {
        flex: 1;
        min-width: 0;
        border: 0;
        background: none;
        outline: none;
        font: inherit;
        font-size: 12.5px;
        color: var(--text);
    }
    .clear {
        display: grid;
        place-items: center;
        color: var(--muted);
    }
    .search:focus-within { box-shadow: 0 0 0 1px var(--focus-border, var(--line-2)); }
    .safe {
        margin: 0 10px 6px;
        font-size: 11.5px;
        color: var(--text-2);
    }
    .list {
        flex: 1;
        min-height: 0;
        overflow-y: auto;
        padding: 6px 6px 10px;
        scrollbar-width: thin;
    }
    .empty {
        margin: 18px 12px;
        font-size: 12.5px;
        color: var(--muted);
        display: flex;
        flex-direction: column;
        gap: 10px;
        align-items: flex-start;
    }
    p.empty {
        flex-direction: row;
        align-items: center;
        gap: 7px;
    }
    .empty p {
        margin: 0;
    }
    .empty.error {
        color: var(--warn);
    }
    .ask {
        display: inline-flex;
        align-items: center;
        gap: 6px;
        height: 30px;
        padding: 0 12px;
        border-radius: 999px;
        background: var(--accent);
        color: var(--on-accent);
        font-size: 12px;
        font-weight: 600;
    }
    .group + .group {
        border-top: 1px solid var(--line);
    }
    .ghead {
        display: flex;
        align-items: center;
        gap: 4px;
        width: 100%;
        height: 40px;
        padding: 0 10px 0 6px;
        border-radius: 9px;
        color: var(--text);
        font-size: 12px;
        font-weight: 600;
        text-align: left;
    }
    .ghead:hover:not(:disabled) {
        background: var(--control-bg);
    }
    .ghead:disabled {
        color: var(--muted);
        font-weight: 500;
        font-size: 11px;
        height: 24px;
        padding-left: 8px;
    }
    .chev {
        display: grid;
        place-items: center;
        color: var(--muted);
        transition: transform 0.18s var(--ease);
    }
    .chev.open {
        transform: rotate(90deg);
    }
    .gname {
        flex: 1;
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }
    .gmeta {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        font-size: 11px;
        font-weight: 500;
        color: var(--muted);
        font-variant-numeric: tabular-nums;
    }
    .dot {
        flex: none;
        width: 6px;
        height: 6px;
        border-radius: 50%;
        background: var(--accent);
    }
    .rows {
        display: flex;
        flex-direction: column;
        padding: 2px 0 4px;
    }
    .row {
        position: relative;
        display: grid;
        grid-template-columns: minmax(0, 1fr) 36% 22px;
        align-items: center;
        gap: 6px;
        min-height: 38px;
        padding: 0 4px 0 10px;
        border-radius: 9px;
    }
    .row:hover {
        background: var(--accent-bg);
    }
    .name {
        display: flex;
        align-items: center;
        gap: 6px;
        min-width: 0;
        font-size: 12.5px;
        color: var(--text);
        user-select: none;
    }
    .name.scrubbable {
        cursor: ew-resize;
    }
    .label {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }
    .field {
        display: flex;
        align-items: center;
        gap: 4px;
        height: 29px;
        padding: 0 8px;
        border-radius: 8px;
        background: var(--control-bg);
        border: 1px solid transparent;
        transition: border-color 0.15s, background 0.15s;
    }
    .field:focus-within {
        border-color: var(--focus-border, var(--line-2));
        background: var(--surface, var(--bg));
    }
    .field.invalid {
        border-color: var(--warn);
    }
    .field input {
        flex: 1;
        min-width: 0;
        border: 0;
        outline: none;
        background: none;
        font-family: var(--mono);
        font-size: 12px;
        color: var(--text);
        text-align: right;
        padding: 0;
    }
    .field input:disabled {
        color: var(--muted);
    }
    .unit {
        font-size: 11px;
        color: var(--muted);
    }
    .row.working .field {
        background: var(--bg-3);
    }
    .reset, .reset-space {
        width: 22px;
        height: 22px;
    }
    .reset {
        display: grid;
        place-items: center;
        border-radius: 7px;
        color: var(--muted);
    }
    .reset:hover {
        background: var(--control-bg);
        color: var(--text);
    }
    .track {
        position: absolute;
        left: 10px;
        right: 32px;
        bottom: 2px;
        height: 2px;
        border-radius: 1px;
        background: var(--line);
        opacity: 0;
        transition: opacity 0.15s;
    }
    .row:hover .track, .row:focus-within .track {
        opacity: 1;
    }
    .fill {
        display: block;
        height: 100%;
        border-radius: 1px;
        background: var(--muted);
    }
    .warn {
        display: inline-grid;
        flex: none;
        color: var(--warn);
    }
    .track.shown {
        opacity: 1;
    }
    .zone {
        z-index: 1;
        position: absolute;
        top: 0;
        bottom: 0;
        border-radius: 1px;
        background: var(--warn);
        opacity: 0.55;
    }
    .fill {
        position: relative;
        transition: width 100ms linear;
    }
    .row:active .fill { transition: none; }
    .row.risky .field {
        border-color: color-mix(in srgb, var(--warn) 60%, transparent);
    }
    .why {
        margin: -2px 10px 4px;
        font-size: 11px;
        line-height: 1.35;
        color: var(--warn);
    }
    .ranges {
        display: flex;
        align-items: center;
        gap: 6px;
        margin: 10px 12px 0;
        flex-wrap: wrap;
        padding: 6px 6px 6px 10px;
        min-height: 28px;
        border-radius: 10px;
        font-size: 11.5px;
        color: var(--muted);
        background: var(--control-bg);
    }
    .ranges.bad {
        color: var(--warn);
        background: var(--warn-bg);
    }
    .rtext {
        flex: 1 0 auto;
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        color: var(--text);
    }
    .ranges button {
        height: 22px;
        padding: 0 8px;
        border-radius: 999px;
        font-size: 11px;
        font-weight: 600;
        color: var(--text);
        background: var(--surface, var(--bg));
    }
    .ranges button:hover:not(:disabled) { box-shadow: var(--shadow-sm); }
    .ranges button:disabled {
        opacity: 0.5;
    }
    .row.derived .name, .calc {
        color: var(--muted);
    }
    .row.derived .field {
        background: none;
        justify-content: flex-end;
    }
    .calc {
        font-family: var(--mono);
        font-size: 12px;
    }
    .more {
        align-self: flex-start;
        margin: 2px 0 2px 10px;
        font-size: 11.5px;
        color: var(--muted);
    }
    .more:hover {
        color: var(--text);
        text-decoration: underline;
    }
    footer {
        display: flex;
        align-items: center;
        gap: 7px;
        padding: 9px 12px;
        border-top: 1px solid var(--line);
        font-size: 11.5px;
        color: var(--ok);
    }
    footer.bad {
        color: var(--warn);
    }
    footer span {
        color: var(--text);
    }
    .msg {
        flex: 1;
        min-width: 0;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }
    .actions {
        display: flex;
        gap: 4px;
    }
    .actions button {
        height: 24px;
        padding: 0 9px;
        border-radius: 999px;
        background: var(--control-bg);
        color: var(--text);
        font-size: 11.5px;
        font-weight: 600;
    }
</style>
