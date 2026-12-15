<script>
    import {
        Globe, Search, MousePointerClick, Download, Eye, SquareTerminal, FilePen, FileText, Box,
        MessageCircleQuestion, LoaderCircle, BookOpen, ScanSearch, Ruler, ChevronRight, ShieldCheck, Activity, MessageSquareText, CircleAlert,
    } from "@lucide/svelte";
    import { slide } from "svelte/transition";
    import { cubicOut } from "svelte/easing";
    import ProjectImage from "./ProjectImage.svelte";
    import Thinking from "./Thinking.svelte";
    import SimProgress from "./SimProgress.svelte";
    const anim = { duration: 220, easing: cubicOut };

    let { items, projectId, live } = $props();
    let open = $state(false);
    let expanded = $state({});

    const actions = {
        web_search: [Search, "Searched"],
        browser_open: [Globe, "Opened"],
        browser_read: [Globe, "Read page"],
        browser_action: [MousePointerClick, "Used browser"],
        download: [Download, "Downloaded"],
        view_image: [Eye, "Inspected"],
        bash: [SquareTerminal, "Ran command"],
        write_file: [FilePen, "Wrote"],
        edit_file: [FilePen, "Edited"],
        read_file: [FileText, "Read"],
        render: [Box, "Rendered"],
        compare: [ScanSearch, "Compared"],
        rectify: [Ruler, "Measured"],
        skill: [BookOpen, "Read skill"],
        ask_user: [MessageCircleQuestion, "Asked a question"], // saved conversations from before ask_user was removed
        review: [ShieldCheck, "Design review"], // saved conversations from before the reviewer was removed
    };
    const plurals = {
        web_search: "searches", browser_open: "pages opened", browser_read: "page reads",
        browser_action: "browser actions", download: "downloads", view_image: "image checks",
        bash: "commands", render: "renders", compare: "comparisons", rectify: "measurements", write_file: "file writes", edit_file: "edits", read_file: "file reads", skill: "skills",
    };
    const categories = [
        ["Research", Globe, ["web_search", "browser_open", "browser_read", "browser_action", "download", "view_image", "rectify"]],
        ["Files", FilePen, ["write_file", "read_file", "edit_file", "skill"]],
        ["Terminal", SquareTerminal, ["bash"]],
        ["Renders", Box, ["render", "compare"]],
    ];

    // Saved conversations may end with a review verdict (the reviewer has been
    // removed). Keep it one click away there.
    const review = $derived(items.at(-1)?.name === "review" ? items.at(-1) : null);
    const log = $derived(review ? items.slice(0, -1) : items);
    const tools = $derived(log.filter((item) => item.kind === "tool"));
    const current = $derived(tools.findLast((item) => item.status === "running"));
    const simulating = $derived(current?.progress);
    const failed = $derived(tools.filter((item) => item.status === "failed").length);
    const counts = $derived(categories.map(([title, icon, names]) => ({
        title, icon, count: tools.filter((item) => names.includes(item.name)).length,
    })).filter((category) => category.count));
    const batches = $derived.by(() => {
        const groups = [];
        for (const item of log) {
            const last = groups.at(-1);
            if (item.name && item.name !== "review" && item.status === "done" &&
                last?.[0].name === item.name && last[0].status === "done") last.push(item);
            else groups.push([item]);
        }
        return groups;
    });

    // A command that ran simulations reads as such once it is done.
    function simulated(item) {
        const runs = item.progress?.finished || [];
        if (!runs.length) return null;
        const names = runs.map((r) => r.title).join(", ");
        return runs.length === 1 ? names : `${runs.length} studies: ${names}`;
    }

    function argsText(item) {
        const a = item.args || {};
        if (item.name === "write_file") return a.content;
        if (item.name === "edit_file") return (a.edits || []).map((e) => `- ${e.find}\n+ ${e.replace}`).join("\n\n");
        if (item.name === "bash") return "$ " + a.command;
        return item.detail;
    }
</script>

{#snippet action(item)}
    {@const [Icon, label] = item.progress?.finished?.length ? [Activity, "Simulated"] : actions[item.name] || [FileText, item.label]}
    {@const isReview = item.name === "review"}
    {@const busy = item.status === "running"}
    {@const passed = isReview && item.detail === "passed"}
    <div class="action" class:review={isReview} class:failed={item.status === "failed"}>
        <button class="row" aria-expanded={!!expanded[item.id]} onclick={() => (expanded[item.id] = !expanded[item.id])}>
            {#if busy}<LoaderCircle size={15} class="spin" />{:else}<Icon size={15} />{/if}
            <span class="label">{busy ? item.label : label}</span>
            <span class="detail" class:passed title={item.detail}>
                {item.status === "cancelled" ? "Cancelled" : item.status === "failed" ? "Failed" : passed ? "Passed" : (!busy && simulated(item)) || item.detail}
            </span>
            <ChevronRight size={14} />
        </button>
        {#if expanded[item.id]}
            <div class="output selectable" transition:slide={anim}>
                {#if isReview}
                    <p>Independent check of the exported model against the request and available references.</p>
                {:else if argsText(item)}
                    <pre>{argsText(item)}</pre>
                {/if}
                {#if item.images?.length}
                    <div class="images">
                        {#each item.images as rel}
                            <ProjectImage {projectId} {rel} alt={label} class={isReview || item.name === "render" ? "render" : "thumb"} />
                        {/each}
                    </div>
                {/if}
                {#if item.output}<pre>{item.output}</pre>{/if}
            </div>
        {/if}
    </div>
{/snippet}

<div class="group">
    {#if log.length}
        <button class="head" aria-expanded={open} onclick={() => (open = !open)}>
            {#if current || (live && !review)}<LoaderCircle size={15} class="spin" />{:else}<Activity size={15} />{/if}
            <span class="label">{simulating ? "Simulating" : current ? current.label : tools.length ? `${tools.length} action${tools.length === 1 ? "" : "s"}` : "Work notes"}</span>
            {#if current}
                <span class="detail" title={current.detail}>{simulating ? simulating.title : current.detail}</span>
            {:else}
                <span class="counts">
                    {#each counts as category}
                        <span title={category.title} aria-label={category.title + " " + category.count}>
                            <category.icon size={13} />{category.count}
                        </span>
                    {/each}
                </span>
            {/if}
            {#if failed}<span class="errors"><CircleAlert size={12} /> {failed} failed</span>{/if}
            <ChevronRight size={14} />
        </button>
        {#if simulating}<SimProgress progress={simulating} />{/if}
        {#if open}
            <div class="log" transition:slide={anim}>
                {#each batches as batch (batch[0].id)}
                    {@const item = batch[0]}
                    {@const Icon = actions[item.name]?.[0] || FileText}
                    {#if item.kind === "thinking"}
                        <div class="thought"><Thinking {item} compact /></div>
                    {:else if item.kind === "assistant"}
                        <div class="note">
                            <MessageSquareText size={14} />
                            {#if item.superseded}
                                <details><summary>Earlier draft</summary><p class="selectable">{item.text}</p></details>
                            {:else}
                                <span class="selectable">{item.text}</span>
                            {/if}
                        </div>
                    {:else if batch.length > 2}
                        <details class="batch">
                            <summary>
                                <Icon size={15} />
                                {batch.length} {plurals[item.name] || "actions"}
                                <ChevronRight size={14} />
                            </summary>
                            {#each batch as entry (entry.id)}{@render action(entry)}{/each}
                        </details>
                    {:else}
                        {#each batch as entry (entry.id)}{@render action(entry)}{/each}
                    {/if}
                {/each}
            </div>
        {/if}
    {/if}
    {#if review}{@render action(review)}{/if}
</div>

<style>
    .thought {
        padding: 6px 12px 6px 11px;
    }
    .group {
        border: 1px solid var(--line);
        border-radius: 15px;
        background: var(--bg-1);
        overflow: hidden;
        font-size: 12.5px;
        color: var(--text-2);
    }
    button, .note {
        display: flex;
        align-items: center;
        text-align: left;
        gap: 9px;
        padding: 9px 12px;
        width: 100%;
    }
    button:hover { background: var(--accent-bg); }
    button:focus-visible { outline-offset: -2px; border-radius: 10px; }
    .group :global(svg) { flex: none; }
    button > :global(svg:last-child) {
        color: var(--muted);
        transition: transform 0.2s var(--ease);
    }
    button[aria-expanded="true"] > :global(svg:last-child) { transform: rotate(90deg); }
    .label {
        color: var(--text);
        font-weight: 610;
        white-space: nowrap;
    }
    .detail {
        flex: 1;
        min-width: 0;
        overflow: hidden;
        white-space: nowrap;
        text-overflow: ellipsis;
        font-size: 12px;
    }
    .counts, .counts span, .batch summary {
        display: flex;
        align-items: center;
        gap: 4px;
    }
    .counts {
        flex: 1;
        gap: 10px;
        font-size: 12px;
        flex-wrap: wrap;
    }
    .batch summary {
        padding: 7px 8px;
        gap: 9px;
        border-radius: 9px;
        color: var(--text);
        font-weight: 510;
    }
    .batch summary:hover { background: var(--bg-1); }
    .batch summary :global(svg:last-child) { margin-left: auto; color: var(--muted); }
    .batch summary :global(svg:last-child) { transition: transform 0.2s var(--ease); }
    .batch[open] summary :global(svg:last-child) { transform: rotate(90deg); }
    .batch { interpolate-size: allow-keywords; }
    .batch::details-content {
        block-size: 0;
        overflow: hidden;
        transition: block-size 0.22s var(--ease), content-visibility 0.22s allow-discrete;
    }
    .batch[open]::details-content { block-size: auto; }
    .batch .action { margin-left: 16px; border-left: 1px solid var(--line); }
    .review .passed {
        flex: none;
        margin-left: auto;
        padding: 1px 8px;
        background: var(--ok-bg);
        color: color-mix(in srgb, var(--ok) 76%, var(--text));
        border-radius: 999px;
        font-size: 11.5px;
    }
    .errors, .failed .detail {
        display: inline-flex;
        gap: 4px;
        align-items: center;
        white-space: nowrap;
        color: var(--bad);
    }
    .log, .group > .review:not(:first-child) { border-top: 1px solid var(--line); }
    .log {
        padding: 4px;
        background: var(--surface);
        max-height: min(44vh, 440px);
        overflow: auto;
        overscroll-behavior: contain;
    }
    .log button {
        padding: 7px 8px;
        border-radius: 9px;
    }
    .log .label { font-weight: 510; }
    .note {
        align-items: flex-start;
        overflow-wrap: anywhere;
        padding: 9px;
    }
    .note :global(svg) { margin-top: 2px; }
    summary { cursor: pointer; }
    .review .detail {
        text-align: right;
        font-weight: 560;
    }
    .review .row :global(svg:first-child) { color: var(--text-2); }
    .output {
        margin: 0 8px 8px;
        border: 1px solid var(--line);
        border-radius: 10px;
        background: var(--bg);
        overflow: auto;
        max-height: 360px;
    }
    pre, p {
        margin: 0;
        padding: 8px 10px;
        white-space: pre-wrap;
        overflow-wrap: anywhere;
    }
    pre { font: 11.5px/1.55 var(--mono); }
    pre + pre { border-top: 1px solid var(--line); }
    .images { display: flex; gap: 6px; flex-wrap: wrap; padding: 6px; }
    .images :global(.thumb) { width: 92px; height: 70px; }
    .images :global(.render) { width: 100%; aspect-ratio: 1.1; }
</style>
