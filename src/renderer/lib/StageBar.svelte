<script>
    // Where Panda is in its method (Research → Measure → Plan → Model → Verify)
    // and how many of the design's requirement checks pass right now.
    import { Check, CircleAlert } from "@lucide/svelte";
    import { fly } from "svelte/transition";
    import { cubicOut } from "svelte/easing";
    import { prefersReducedMotion } from "svelte/motion";

    let { progress, projectId, modelVersion, compact = false } = $props();
    const STAGES = [
        { id: "research", label: "Research" },
        { id: "measure", label: "Measure" },
        { id: "plan", label: "Plan" },
        { id: "model", label: "Model" },
        { id: "verify", label: "Verify" },
    ];
    const current = $derived(progress?.stage || null);
    const visited = $derived(new Set(progress?.visited || []));
    const index = $derived(STAGES.findIndex((s) => s.id === current));

    let checks = $state(null);
    $effect(() => {
        modelVersion;
        const id = projectId;
        window.panda.files
            .read(id, "out/requirements.json")
            .then((f) => {
                if (id !== projectId) return;
                const list = f.kind === "text" ? JSON.parse(f.text || "[]") : [];
                checks = Array.isArray(list) && list.length ? list : null;
            })
            .catch(() => (checks = null));
    });
    const passed = $derived(checks?.filter((c) => c.passed).length ?? 0);
    const failing = $derived(checks?.filter((c) => !c.passed) || []);
    const fmt = (v) => (typeof v === "number" ? +v.toFixed(2) : v);
    const checkTitle = $derived(
        !checks
            ? ""
            : failing.length
              ? "Not met yet:\n" + failing.map((c) => `• ${c.name}: ${fmt(c.value)} ${c.op} ${fmt(c.target)}${c.unit ? " " + c.unit : ""}`).join("\n")
              : "Every requirement check passes",
    );
    const ms = (t) => (prefersReducedMotion.current ? 0 : t);
</script>

<div class="stages" in:fly={{ y: -6, duration: ms(240), easing: cubicOut }} aria-label="Panda's progress">
    {#if compact}
        {#if current}<span class="stage on"><i></i>{STAGES[index].label} <small>{index + 1}/5</small></span>{/if}
    {:else}
        {#each STAGES as s, i (s.id)}
            {#if i}<span class="sep" class:lit={i <= index}></span>{/if}
            <span class="stage" class:on={s.id === current} class:done={s.id !== current && visited.has(s.id)} aria-current={s.id === current ? "step" : undefined}>
                {#if s.id === current}<i></i>{:else if visited.has(s.id)}<Check size={11} strokeWidth={2.6} />{/if}
                {s.label}
            </span>
        {/each}
    {/if}
    {#if checks}
        <span class="checks" class:bad={failing.length} title={checkTitle}>
            {#if failing.length}<CircleAlert size={12} strokeWidth={2.4} />{:else}<Check size={12} strokeWidth={2.6} />{/if}
            {#key passed}<span in:fly={{ y: 5, duration: ms(180) }}>{passed}</span>{/key}&thinsp;/&thinsp;{checks.length} checks
        </span>
    {/if}
</div>

<style>
    .stages {
        margin-left: auto;
        display: flex;
        align-items: center;
        gap: 6px;
        min-width: 0;
        font-size: 12px;
        white-space: nowrap;
    }
    .stage {
        display: inline-flex;
        align-items: center;
        gap: 5px;
        height: 24px;
        padding: 0 9px;
        border-radius: 999px;
        color: var(--muted);
        opacity: 0.55;
        transition: color 0.2s, background 0.2s, opacity 0.2s;
    }
    .stage.done {
        color: var(--muted);
        opacity: 1;
    }
    .stage.on {
        color: var(--text);
        background: var(--bg-2);
        font-weight: 600;
        opacity: 1;
    }
    .stage small {
        font-weight: 500;
        color: var(--muted);
    }
    .stage i {
        width: 6px;
        height: 6px;
        border-radius: 50%;
        background: var(--text);
        animation: pulse 1.4s infinite;
    }
    .sep {
        width: 10px;
        height: 1.5px;
        border-radius: 1px;
        background: var(--line-2);
    }
    .sep.lit {
        background: var(--muted);
    }
    .checks {
        display: inline-flex;
        align-items: center;
        gap: 4px;
        height: 24px;
        margin-left: 6px;
        padding: 0 9px;
        border-radius: 999px;
        font-variant-numeric: tabular-nums;
        font-weight: 600;
        color: var(--ok);
        background: var(--ok-bg);
        cursor: default;
    }
    .checks.bad {
        color: var(--warn);
        background: var(--warn-bg);
    }
    .checks span {
        display: inline-block;
    }
</style>
