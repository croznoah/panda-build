<script>
    import { FolderOpen, Check, Pipette } from "@lucide/svelte";
    import { SWATCHES, themeOf, shades } from "./theme-color.js";
    import { Tween, prefersReducedMotion } from "svelte/motion";
    import { cubicOut } from "svelte/easing";
    import { untrack } from "svelte";
    import { designTitle } from "../../design-title.js";

    let { onrename, edges = $bindable(true), meta, oncanvas, ontheme, modelVersion = 0 } = $props();
    let titleDraft = $derived(meta.title);
    function commitTitle() {
        titleDraft = designTitle(titleDraft) || meta.title;
        if (titleDraft !== meta.title) onrename(titleDraft);
    }

    // What it takes to make this design: the printed parts and the required hardware.
    let bom = $state(null);
    $effect(() => {
        modelVersion;
        const id = meta.id;
        window.panda.bom(id).then((r) => id === meta.id && (bom = r));
    });
    const totalVolume = $derived(bom ? bom.printed.reduce((t, p) => t + (p.volume_cm3 || 0) * (p.qty || 1), 0) : 0);
    const printedCount = $derived(bom ? bom.printed.reduce((t, p) => t + (p.qty || 1), 0) : 0);
    const hardwareCount = $derived(bom?.hardware.reduce((sum, h) => sum + h.qty, 0) || 0);
    const fmtSize = (s) => s.map((v) => (v >= 100 ? v.toFixed(0) : v.toFixed(1))).join(" × ");
    const theme = $derived(themeOf(meta));
    const custom = $derived(!SWATCHES.some((s) => s.hex === theme));
    // Light to dark preview of the shades parts are drawn in.
    const brightness = (hex) => {
        const n = parseInt(hex.slice(1), 16);
        return (n >> 16) + ((n >> 8) & 255) + (n & 255);
    };
    const ramp = $derived(shades(theme, 6).sort((a, b) => brightness(b) - brightness(a)));
    let pickTimer;
    // The native colour picker fires continuously while dragging; save when it settles.
    function pick(hex) {
        clearTimeout(pickTimer);
        pickTimer = setTimeout(() => ontheme(hex), 120);
    }
    let w = $state(220);
    let d = $state(220);
    let h = $state(250);
    // While a field is being typed in, leave what the user typed alone; the
    // saved value only flows back in when no field is focused.
    let editing = $state(false);
    $effect(() => {
        const c = meta.canvas;
        if (untrack(() => editing)) return;
        w = c?.w ?? 220;
        d = c?.d ?? 220;
        h = c?.h ?? 250;
    });
    const valid = (v) => v !== null && v !== "" && Number.isFinite(Number(v)) && v >= 20 && v <= 2000;
    let timer;
    // Save in-range values as they are typed; anything else waits for blur.
    function commit() {
        clearTimeout(timer);
        if (![w, d, h].every(valid)) return;
        const next = { w: Math.round(w), d: Math.round(d), h: Math.round(h) };
        timer = setTimeout(() => oncanvas(next), 250);
    }
    function settle() {
        editing = false;
        const fix = (v, fallback) => (v === null || v === "" || !Number.isFinite(Number(v)) ? fallback : Math.round(Math.min(2000, Math.max(20, v))));
        w = fix(w, meta.canvas?.w ?? 220);
        d = fix(d, meta.canvas?.d ?? 220);
        h = fix(h, meta.canvas?.h ?? 250);
        clearTimeout(timer);
        oncanvas({ w, d, h });
    }
    // Mini build-volume preview: an isometric box drawn to scale, so bigger
    // printers read bigger. Axes use the usual CAD colours (X red, Y green, Z blue).
    const AXES = [
        ["Width", "X", "x"],
        ["Depth", "Y", "y"],
        ["Height", "Z", "z"],
    ];
    const VW = 300, VH = 210, C = Math.cos(Math.PI / 6), S = 0.5;
    const previewMotion = { duration: () => prefersReducedMotion.current ? 0 : 280, easing: cubicOut };
    const tw = new Tween(220, previewMotion);
    const td = new Tween(220, previewMotion);
    const th = new Tween(250, previewMotion);
    // The preview only follows values that are in range, so a half-typed
    // number does not make the box collapse.
    $effect(() => {
        if (valid(w)) tw.target = w;
        if (valid(d)) td.target = d;
        if (valid(h)) th.target = h;
    });
    const box = $derived.by(() => {
        const [x, y, z] = [tw.current, td.current, th.current];
        const k = Math.min(0.3, (VW - 90) / ((x + y) * C), (VH - 44) / ((x + y) * S + z));
        const raw = (px, py, pz) => [(px - py) * C * k, (px + py) * S * k - pz * k];
        const left = raw(0, y, 0)[0], right = raw(x, 0, 0)[0];
        const top = raw(0, 0, z)[1], bottom = raw(x, y, 0)[1];
        const ox = VW / 2 - (left + right) / 2, oy = VH / 2 - (top + bottom) / 2 + 4;
        const P = (px, py, pz) => {
            const [a, b] = raw(px, py, pz);
            return [+(a + ox).toFixed(1), +(b + oy).toFixed(1)];
        };
        const pts = (...ps) => ps.map((q) => q.join(",")).join(" ");
        const mid = (a, b, dx, dy) => [(a[0] + b[0]) / 2 + dx, (a[1] + b[1]) / 2 + dy];
        const v = {
            o: P(0, 0, 0), x: P(x, 0, 0), y: P(0, y, 0), xy: P(x, y, 0),
            z: P(0, 0, z), xz: P(x, 0, z), yz: P(0, y, z), xyz: P(x, y, z),
        };
        return {
            v,
            floor: pts(v.o, v.x, v.xy, v.y),
            top: pts(v.z, v.xz, v.xyz, v.yz),
            left: pts(v.y, v.xy, v.xyz, v.yz),
            right: pts(v.x, v.xy, v.xyz, v.xz),
            lx: mid(v.y, v.xy, -10, 16),
            ly: mid(v.x, v.xy, 10, 16),
            lz: mid(v.y, v.yz, -10, 4),
        };
    });
    const v = $derived(box.v);
    const created = $derived(new Date(meta.created).toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" }));
</script>

<div class="props">
    <section>
        <h4><label for="design-title">Design name</label></h4>
        <input
            class="title"
            bind:value={titleDraft}
            spellcheck="false"
            id="design-title"
            onblur={commitTitle}
            onkeydown={(e) => {
                if (e.key === "Enter") e.currentTarget.blur();
                if (e.key === "Escape") {
                    titleDraft = meta.title;
                    e.currentTarget.blur();
                }
            }}
        />
    </section>
    <section>
        <h4>Theme</h4>
        <p class="sub">Every part is drawn in a shade of this colour.</p>
        <div class="swatches" role="radiogroup" aria-label="Theme colour">
            {#each SWATCHES as s}
                <button class="swatch" role="radio" aria-checked={theme === s.hex} title={s.name} aria-label={s.name} style:--c={s.hex} onclick={() => ontheme(s.hex)}>
                    {#if theme === s.hex}<Check size={14} strokeWidth={3} />{/if}
                </button>
            {/each}
            <label class="swatch custom" class:on={custom} title="Custom colour" style:--c={custom ? theme : null}>
                {#if custom}<Check size={14} strokeWidth={3} />{:else}<Pipette size={14} />{/if}
                <input type="color" aria-label="Custom theme colour" value={theme} oninput={(e) => pick(e.currentTarget.value)} />
            </label>
        </div>
        <div class="ramp" aria-hidden="true">
            {#each ramp as c}
                <span style:background={c}></span>
            {/each}
        </div>
        <button class="edges" class:on={edges} role="switch" aria-checked={edges} onclick={() => (edges = !edges)}>
            Show edges <i></i>
        </button>
    </section>

    <section>
        <h4>Canvas</h4>
        <p class="sub">The build volume of your printer. Panda keeps every printed part inside it.</p>
        <div class="card">
            <svg class="preview" viewBox="0 0 {VW} {VH}" role="img" aria-label="Build volume {w} by {d} by {h} millimetres">
                <polygon class="floor" points={box.floor} />
                <line class="hidden-edge" x1={v.o[0]} y1={v.o[1]} x2={v.z[0]} y2={v.z[1]} />
                <line class="hidden-edge" x1={v.o[0]} y1={v.o[1]} x2={v.x[0]} y2={v.x[1]} />
                <line class="hidden-edge" x1={v.o[0]} y1={v.o[1]} x2={v.y[0]} y2={v.y[1]} />
                <polygon class="face side" points={box.left} />
                <polygon class="face side dim" points={box.right} />
                <polygon class="face top" points={box.top} />
                <line class="axis x" x1={v.y[0]} y1={v.y[1]} x2={v.xy[0]} y2={v.xy[1]} />
                <line class="axis y" x1={v.x[0]} y1={v.x[1]} x2={v.xy[0]} y2={v.xy[1]} />
                <line class="axis z" x1={v.y[0]} y1={v.y[1]} x2={v.yz[0]} y2={v.yz[1]} />
                <text class="lbl x" x={box.lx[0]} y={box.lx[1]} text-anchor="end">{Math.round(tw.current)}</text>
                <text class="lbl y" x={box.ly[0]} y={box.ly[1]} text-anchor="start">{Math.round(td.current)}</text>
                <text class="lbl z" x={box.lz[0]} y={box.lz[1]} text-anchor="end">{Math.round(th.current)}</text>
            </svg>
            <div class="dims">
                {#each AXES as [name, axis, cls], i}
                    <label>
                        <span><b class="dot {cls}"></b>{name} <i>{axis}</i></span>
                        <div class="num {cls}">
                            {#if i === 0}<input type="number" min="20" max="2000" bind:value={w} onfocus={() => (editing = true)} oninput={commit} onblur={settle} />
                            {:else if i === 1}<input type="number" min="20" max="2000" bind:value={d} onfocus={() => (editing = true)} oninput={commit} onblur={settle} />
                            {:else}<input type="number" min="20" max="2000" bind:value={h} onfocus={() => (editing = true)} oninput={commit} onblur={settle} />{/if}
                            <em>mm</em>
                        </div>
                    </label>
                {/each}
            </div>
        </div>
    </section>

    {#if bom && (bom.printed.length || bom.hardware.length)}
        <section>
            <h4>Bill of materials</h4>
            <p class="sub">{printedCount} printed part{printedCount === 1 ? "" : "s"}{totalVolume ? ` · ${totalVolume.toFixed(1)} cm³ of plastic` : ""}{bom.hardware.length ? ` · ${hardwareCount} hardware item${hardwareCount === 1 ? "" : "s"}` : ""}</p>
            <ul class="bom">
                {#each bom.printed as p, i (p.name)}
                    {#if (i === 0 || p.group !== bom.printed[i - 1].group) && (p.group || i > 0)}<li class="bgroup">{p.group || "Other parts"}</li>{/if}
                    <li><span class="qty">{p.qty || 1}×</span><span class="item">{p.label}{#if p.number}<span class="pn" title="Part number and revision">{p.number} {p.rev}</span>{/if}</span><span class="meta">{p.size ? fmtSize(p.size) + " mm" : ""}</span></li>
                {/each}
                {#if bom.hardware.length}<li class="bgroup">Hardware</li>{/if}
                {#each bom.hardware as h, i (i)}
                    <li title={h.note || ""}><span class="qty">{h.qty}×</span><span class="item">{h.name}</span><span class="meta">{h.spec || ""}</span></li>
                {/each}
            </ul>
        </section>
    {/if}

    <section>
        <h4>Design</h4>
        <dl>
            <dt>Created</dt>
            <dd>{created}</dd>
            <dt>Spent</dt>
            <dd>${(meta.cost || 0).toFixed(2)}</dd>
        </dl>
        <button class="btn" onclick={() => window.panda.projects.reveal(meta.id)}><FolderOpen size={14} /> Show folder</button>
    </section>
</div>

<style>
    .bom .pn {
        display: block;
        margin-top: 1px;
        font-family: var(--mono);
        font-size: 10.5px;
        color: var(--muted);
    }
    .bom .bgroup {
        display: block;
        padding: 6px 8px;
        background: var(--bg-1);
        font-size: 12px;
        font-weight: 600;
        color: var(--text-2);
    }
    .bom {
        list-style: none;
        margin: 10px 0 0;
        padding: 0;
        display: flex;
        flex-direction: column;
        gap: 2px;
    }
    .bom li {
        transition: background-color 150ms;
        animation: fade 180ms var(--ease);
        display: grid;
        grid-template-columns: 23px 1fr fit-content(48%);
        align-items: center;
        gap: 6px;
        padding: 5px 8px;
        border-radius: 8px;
        font-size: 12.5px;
    }
    .bom li:hover {
        background: var(--bg-2);
    }
    .bom .qty {
        font-family: var(--mono);
        font-size: 11.5px;
        color: var(--muted);
    }
    .bom .item {
        min-width: 0;
        overflow-wrap: anywhere;
        font-weight: 550;
    }
    .bom .meta {
        font-size: 11.5px;
        color: var(--muted);
        text-align: right;
        font-variant-numeric: tabular-nums;
        overflow-wrap: anywhere;
    }
    .edges {
        display: flex;
        align-items: center;
        justify-content: space-between;
        width: 100%;
        margin-top: 16px;
        font-size: 13.5px;
        font-weight: 600;
    }
    .edges i {
        width: 26px;
        height: 16px;
        border-radius: 999px;
        background: var(--bg-3);
        position: relative;
        transition: background 0.25s var(--ease);
    }
    .edges i::after {
        content: "";
        position: absolute;
        top: 2px;
        left: 2px;
        width: 12px;
        height: 12px;
        border-radius: 50%;
        background: var(--surface);
        box-shadow: var(--shadow-sm);
        transition: transform 0.3s var(--spring);
    }
    .edges.on {
        color: var(--text);
    }
    .edges.on i {
        background: var(--accent);
    }
    .edges.on i::after {
        transform: translateX(10px);
        background: var(--on-accent);
    }

    .props {
        height: 100%;
        overflow-y: auto;
        padding: 6px 18px 20px;
    }
    section {
        padding: 14px 0 18px;
        border-bottom: 1px solid var(--line);
        animation: state-in 200ms var(--ease);
    }
    section:last-child {
        border: 0;
    }
    .title {
        width: 100%;
        height: 38px;
        margin-top: 4px;
        padding: 0 12px;
        border: 1px solid var(--line);
        border-radius: 10px;
        background: var(--bg-1);
        color: var(--text);
        font-size: 14px;
        user-select: text;
    }
    .title:focus {
        background: var(--surface);
        border-color: var(--line-2);
        box-shadow: 0 0 0 4px var(--accent-bg);
        outline: none;
    }
    h4 {
        margin: 0 0 4px;
        font-size: 13.5px;
        font-weight: 680;
    }
    .sub {
        margin: 0 0 14px;
        font-size: 12.5px;
        color: var(--muted);
        line-height: 1.5;
    }
    .props {
        --ax-x: #e5484d;
        --ax-y: #2f9e6a;
        --ax-z: #3b7cf6;
    }
    .card {
        border: 1px solid var(--line);
        border-radius: 18px;
        background: var(--bg-1);
        padding: 6px 12px 12px;
    }
    .preview {
        display: block;
        width: 100%;
        height: auto;
        max-height: 220px;
    }
    .floor {
        fill: var(--bg-2);
        stroke: var(--line-2);
        stroke-width: 1;
    }
    .face {
        stroke: var(--line-2);
        stroke-width: 1;
        stroke-linejoin: round;
    }
    .face.side {
        fill: color-mix(in srgb, var(--surface) 55%, transparent);
    }
    .face.side.dim {
        fill: color-mix(in srgb, var(--bg-2) 60%, transparent);
    }
    .face.top {
        fill: color-mix(in srgb, var(--surface) 80%, transparent);
    }
    .hidden-edge {
        stroke: var(--line-2);
        stroke-width: 1;
        stroke-dasharray: 3 3;
    }
    .axis {
        stroke-width: 2.5;
        stroke-linecap: round;
    }
    .axis.x { stroke: var(--ax-x); }
    .axis.y { stroke: var(--ax-y); }
    .axis.z { stroke: var(--ax-z); }
    .lbl {
        font: 600 11.5px var(--mono);
    }
    .lbl.x { fill: var(--ax-x); }
    .lbl.y { fill: var(--ax-y); }
    .lbl.z { fill: var(--ax-z); }
    .dot {
        display: inline-block;
        width: 7px;
        height: 7px;
        border-radius: 50%;
        margin-right: 6px;
        vertical-align: 1px;
    }
    .dot.x { background: var(--ax-x); }
    .dot.y { background: var(--ax-y); }
    .dot.z { background: var(--ax-z); }
    .num.x:focus-within { border-color: var(--ax-x); box-shadow: 0 0 0 4px color-mix(in srgb, var(--ax-x) 14%, transparent); }
    .num.y:focus-within { border-color: var(--ax-y); box-shadow: 0 0 0 4px color-mix(in srgb, var(--ax-y) 14%, transparent); }
    .num.z:focus-within { border-color: var(--ax-z); box-shadow: 0 0 0 4px color-mix(in srgb, var(--ax-z) 14%, transparent); }
    .dims {
        display: grid;
        grid-template-columns: repeat(3, 1fr);
        gap: 8px;
        margin-top: 4px;
    }
    .dims label {
        min-width: 0;
        display: flex;
        flex-direction: column;
        gap: 6px;
        font-size: 12px;
        font-weight: 600;
        color: var(--text-2);
    }
    .dims i {
        font-style: normal;
        color: var(--muted);
        font-weight: 500;
        margin-left: 2px;
    }
    .num {
        display: flex;
        align-items: center;
        height: 38px;
        padding: 0 12px 0 14px;
        border-radius: 999px;
        border: 1px solid var(--line-2);
        background: var(--surface);
        transition:
            border-color 0.2s var(--ease),
            box-shadow 0.2s var(--ease);
    }
    .num:focus-within {
        border-color: var(--text);
        box-shadow: 0 0 0 4px var(--accent-bg);
    }
    .num input {
        flex: 1;
        min-width: 0;
        border: 0;
        outline: none;
        background: transparent;
        font: 500 13px var(--mono);
        user-select: text;
    }
    .num input:focus-visible {
        outline: none;
    }
    .num input::-webkit-inner-spin-button {
        display: none;
    }
    .num em {
        font-style: normal;
        font-size: 11.5px;
        color: var(--muted);
    }
    dl {
        display: grid;
        grid-template-columns: auto 1fr;
        gap: 6px 16px;
        margin: 10px 0 14px;
        font-size: 13px;
    }
    dt {
        color: var(--muted);
    }
    dd {
        margin: 0;
    }
    .swatches {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
    }
    .swatch {
        position: relative;
        display: grid;
        place-items: center;
        width: 30px;
        height: 30px;
        border-radius: 50%;
        background: var(--c);
        color: #fff;
        box-shadow: inset 0 0 0 1px rgba(0, 0, 0, 0.08);
        cursor: pointer;
        transition: transform 0.18s var(--ease), box-shadow 0.18s var(--ease);
    }
    .swatch:hover {
        transform: scale(1.08);
    }
    .swatch[aria-checked="true"],
    .swatch.on {
        box-shadow: 0 0 0 2px var(--bg), 0 0 0 4px var(--c);
    }
    .swatch.custom:not(.on) {
        background: conic-gradient(#e5484d, #d4a22b, #33a36b, #2aa5a0, #4f7fe0, #8b62d9, #e0607e, #e5484d);
    }
    .swatch.custom input {
        position: absolute;
        inset: 0;
        opacity: 0;
        cursor: pointer;
    }
    .ramp {
        display: flex;
        height: 14px;
        margin-top: 14px;
        border-radius: 999px;
        overflow: hidden;
    }
    .ramp span {
        flex: 1;
    }
</style>
