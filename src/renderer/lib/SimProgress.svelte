<script>
    // Live card for a running simulation: stage bar, elapsed time and the studies
    // already finished by the same command. Fed by simulation/.progress.json.
    import { Activity, CircleCheck, CircleX, ChevronRight } from "@lucide/svelte";
    import { slide, fly } from "svelte/transition";
    import { cubicOut } from "svelte/easing";

    let { progress } = $props();
    const weights = { Meshing: 0.22, Solving: 0.66, Saving: 0.12 };
    const names = { Static: "Static", Modal: "Vibration", Drop: "Drop", Nonlinear: "Large deflection", Thermal: "Heat", Fatigue: "Fatigue",
        Buckling: "Buckling", Plastic: "Yielding", Thermoelastic: "Heat and load", Harmonic: "Vibration response", TimeHistory: "Time history",
        RandomVibration: "Random vibration", Impact: "Impact", Shell: "Thin wall", Airflow: "Airflow", PrintWarp: "Print warping", Motion: "Motion",
        Mechanism: "Mechanism", Flow: "Flow", Insertion: "Snap fit", Topology: "Topology" };

    let now = $state(Date.now());
    $effect(() => {
        const timer = setInterval(() => (now = Date.now()), 1000);
        return () => clearInterval(timer);
    });

    const between = $derived(progress.stage === "Done" || progress.stage === "Failed");
    const current = $derived(between ? progress.stages.length : progress.stages.indexOf(progress.stage));
    const elapsed = $derived(Math.max(0, Math.round(now / 1000 - progress.started)));
    const finished = $derived(progress.finished || []);
    const clock = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
    // Finished studies fold into one line: count and the latest result; click to see them all.
    let open = $state(false);
    const latest = $derived(finished.at(-1));
    const failed = $derived(finished.filter((run) => !run.ok).length);
    const result = (run) => (run.ok ? run.summary || "done" : "failed");
    const percent = $derived(progress.fraction == null ? "" : `${Math.round(progress.fraction * 100)}%`);
</script>

<div class="card" transition:slide={{ duration: 220, easing: cubicOut }} role="status" aria-live="polite">
    <div class="top">
        <span class="pulse" aria-hidden="true"><Activity size={14} /></span>
        <span class="title" title={progress.title}>{between ? "Preparing the next study" : progress.title}</span>
        {#if !between}<span class="clock">{clock(elapsed)}</span>{/if}
    </div>
    {#if !between}
        <div class="meta">
            {[finished.length || progress.count > 1 ? `Study ${progress.count}` : "", names[progress.type] || progress.type, progress.detail].filter(Boolean).join(" · ")}
        </div>
        <div class="bar" aria-label={`${progress.stage}${percent ? " " + percent : ""}`}>
            {#each progress.stages as name, i}
                <div class="stage" class:done={i < current} class:active={i === current} class:indeterminate={i === current && progress.fraction == null}
                     style:flex={weights[name] || 0.2} style:--fill={i === current && progress.fraction != null ? progress.fraction : 0}>
                    <i></i>
                </div>
            {/each}
        </div>
        <div class="labels">
            {#each progress.stages as name, i}
                <span style:flex={weights[name] || 0.2} class:on={i === current} class:past={i < current}>{name}{i === current && percent ? " " + percent : ""}</span>
            {/each}
        </div>
    {/if}
    {#if finished.length}
        <div class="finished" transition:slide={{ duration: 200, easing: cubicOut }}>
            <button class="summary" class:bad={failed} aria-expanded={open} onclick={() => (open = !open)}>
                <span class="count">
                    {#if failed}<CircleX size={13} />{:else}<CircleCheck size={13} />{/if}
                    {#key finished.length}<b in:fly={{ y: 6, duration: 260, easing: cubicOut }}>{finished.length}</b>{/key} done
                </span>
                <span class="latest">
                    {#key finished.length}
                        <span class="slot" in:fly={{ y: 8, duration: 300, easing: cubicOut }}>
                            <span class="name" title={latest.title}>{latest.title}</span>
                            <span class="num" class:bad={!latest.ok}>{result(latest)}</span>
                        </span>
                    {/key}
                </span>
                <ChevronRight size={13} />
            </button>
            {#if open}
                <ul transition:slide={{ duration: 220, easing: cubicOut }}>
                    {#each finished as run, i (i)}
                        <li class:bad={!run.ok} in:fly={{ y: -4, duration: 200, delay: Math.min(i, 8) * 20 }}>
                            <span class="name" title={run.title}>{run.title}</span>
                            <span class="num">{result(run)}</span>
                            <span class="time">{clock(run.seconds)}</span>
                        </li>
                    {/each}
                </ul>
            {/if}
        </div>
    {/if}
</div>

<style>
    .card {
        margin: 0 8px 8px;
        padding: 11px 12px 10px;
        border: 1px solid var(--line);
        border-radius: 12px;
        background: var(--surface);
        color: var(--text-2);
        font-size: 12px;
    }
    .top { display: flex; align-items: center; gap: 8px; }
    .pulse { display: grid; place-items: center; color: var(--text); animation: pulse 1.6s ease-in-out infinite; }
    @keyframes pulse { 50% { opacity: 0.35; } }
    .title {
        flex: 1;
        min-width: 0;
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
        color: var(--text);
        font-weight: 610;
        font-size: 12.5px;
    }
    .clock { font: 11px var(--mono); font-variant-numeric: tabular-nums; color: var(--muted); white-space: nowrap; }
    .meta {
        margin: 3px 0 9px 22px;
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
        font-size: 11.5px;
        color: var(--muted);
    }
    .bar { display: flex; gap: 3px; }
    .stage {
        position: relative;
        height: 7px;
        border-radius: 3px;
        overflow: hidden;
        background: color-mix(in srgb, var(--text) 9%, transparent);
    }
    .stage i {
        position: absolute;
        inset: 0;
        background: var(--text);
        transform-origin: left;
        transform: scaleX(var(--fill));
        transition: transform 0.4s var(--ease);
    }
    .stage.done i { transform: scaleX(1); }
    .stage.indeterminate i {
        transform: none;
        background: linear-gradient(90deg, transparent, color-mix(in srgb, var(--text) 55%, transparent), transparent);
        background-size: 45% 100%;
        background-repeat: no-repeat;
        animation: sweep 1.3s var(--ease) infinite;
    }
    @keyframes sweep { from { background-position: -60% 0; } to { background-position: 160% 0; } }
    .labels { display: flex; gap: 3px; margin-top: 5px; font-size: 10.5px; font-weight: 540; color: var(--muted); }
    .labels span { min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
    .labels .past { color: var(--text-2); }
    .labels .on { color: var(--text); font-weight: 610; }
    .finished { margin: 10px -4px -3px; border-top: 1px solid var(--line); padding-top: 4px; }
    .summary {
        display: flex;
        align-items: center;
        gap: 9px;
        width: 100%;
        padding: 5px 4px;
        border-radius: 8px;
        text-align: left;
        color: var(--text-2);
    }
    .summary:hover { background: var(--accent-bg); }
    .summary > :global(svg:last-child) { flex: none; color: var(--muted); transition: transform 0.22s var(--ease); }
    .summary[aria-expanded="true"] > :global(svg:last-child) { transform: rotate(90deg); }
    .count { display: inline-flex; align-items: center; gap: 5px; flex: none; color: var(--muted); }
    .count :global(svg) { color: var(--ok); }
    .summary.bad .count :global(svg) { color: var(--bad); }
    .count b { display: inline-block; color: var(--text); font-weight: 610; font-variant-numeric: tabular-nums; }
    .latest { position: relative; flex: 1; min-width: 0; overflow: hidden; }
    .slot { display: flex; align-items: center; gap: 8px; min-width: 0; }
    .name { flex: 1; min-width: 0; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; color: var(--text-2); }
    .num { flex: none; white-space: nowrap; font-variant-numeric: tabular-nums; color: var(--text); font-weight: 560; }
    .num.bad, li.bad .num { color: var(--bad); }
    .time { flex: none; width: 34px; text-align: right; font: 10.5px var(--mono); color: var(--muted); }
    ul { list-style: none; margin: 2px 0 4px; padding: 0 4px 0 25px; display: grid; gap: 6px; max-height: 180px; overflow: auto; }
    li { display: flex; align-items: center; gap: 8px; font-size: 11.5px; }
    @media (prefers-reduced-motion: reduce) {
        .pulse, .stage.indeterminate i { animation: none; }
        .summary > :global(svg:last-child) { transition: none; }
        .stage.indeterminate i { background: color-mix(in srgb, var(--text) 30%, transparent); }
        .stage i { transition: none; }
    }
</style>
