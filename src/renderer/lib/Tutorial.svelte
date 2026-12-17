<script>
    import { onMount, tick } from "svelte";
    import { ArrowRight, ExternalLink, KeyRound, Download, MessageSquare, Boxes, Cog, Globe, Search, FileText, Ruler, Wrench, Activity, History, Rotate3d } from "@lucide/svelte";
    import TourKey from "./TourKey.svelte";
    import TourModel from "./TourModel.svelte";
    import Segmented from "./Segmented.svelte";
    import samples from "../assets/roller-arm.json";
    import { palette } from "./simulation-view.js";

    let { info, onclose, onsaved } = $props();
    let dialog;
    let heading = $state();
    let angle = $state(90);
    let step = $state(0);
    let separation = $state(22);
    let selected = $state("Bearing");
    let field = $state("Displacement");
    let thickness = $state("12");
    let reference = $state("Search");
    let format = $state("Drawings");
    let key = $state("");
    let error = $state("");
    let saving = $state(false);

    const lessons = [
        {
            id: "welcome", tab: "Chat", icon: MessageSquare, title: "Build a roller arm with Panda",
            text: "Choose New design and tell Panda what needs to fit. Attach a sketch, a photo or a supplier’s STEP file. Panda writes the CAD model and checks it against your dimensions.",
            prompt: "Design an aluminum roller arm with a 608 bearing, four M4 mounting holes and cutouts to save weight.",
        },
        {
            id: "research", tab: "Browser", icon: Globe, title: "Find the dimensions that matter",
            text: "Paste a product link in chat. Panda can search the web, download drawings and measure reference images. Follow the search in Browser and open the saved references in Files.",
            prompt: "Find the 608-2RS drawing and check the bore, outside diameter and width before sizing the seat.",
        },
        {
            id: "assembly", tab: "Model", icon: Boxes, title: "Take the assembly apart",
            text: "Drag the slider to separate the parts. In Model, explode multi-part designs or cut a section to see hidden features. For linked joints, move one part and watch for collisions marked in red.",
            prompt: "Add a pivoting base. Link the joints and check that the arm clears the base through its full swing.",
        },
        {
            id: "hardware", tab: "Hardware", icon: Wrench, title: "Know what to buy and where it fits",
            text: "Select a hardware type to lift those parts out of the arm. When Panda lists hardware, open Hardware for quantities, sizes and installation notes. Use Show on model to locate each mount.",
            prompt: "Use M4 × 16 socket screws. Check the hole count, shank clearance and room for each screw head.",
        },
        {
            id: "motion", tab: "Motion", icon: Cog, title: "Make two gears move together",
            text: "Turn the orange gear and watch the white marks on the hubs. The blue gear has twice as many teeth, so it turns half as far in reverse. Ask Panda to link joints in Model for gears or hinged mechanisms.",
            prompt: "Build a 2∶1 gear pair with 20 and 40 teeth, raised hubs and six cutouts per gear. Link their rotations.",
        },
        {
            id: "study", tab: "Simulation", icon: Activity, title: "See where the arm bends",
            text: "Tell Panda the material, supports and load in chat. It builds a mesh and runs the study. Switch fields here. In a live project, click a point in Simulation to ask Panda about a hot spot.",
            prompt: "Fix the left end face of the 8 mm 6061 aluminum arm. Apply 100 N downward across the right end face.",
        },
        {
            id: "history", tab: "History", icon: History, title: "Compare weight and stiffness",
            text: "Switch between two thicknesses under the same load. In your design, press P for Parameters or ask Panda to rebuild and rerun. Compare runs in Simulation and restore an earlier version in History.",
            prompt: "Thicken the arm to 12 mm. How much deflection do we save for the extra mass?",
        },
        {
            id: "export", tab: "Export", icon: Download, title: "From model to workshop",
            text: "Press M and pick two points to check a distance. Review the checks in chat, then use Export for parts, drawings or a bill of materials. Save the study’s PDF separately in Simulation.",
            prompt: "Add tolerances for the bearing seat and put the mounting hole dimensions on the drawing.",
        },
    ];
    const topics = $derived([
        ...lessons.map(({tab, icon}, id) => ({id, label: tab, icon})),
        ...info.hasKey ? [] : [{id: lessons.length, label: info.openRouter ? "OpenRouter" : "Gateway", icon: KeyRound}],
    ]);
    const last = $derived(topics.length - 1);
    const lesson = $derived(lessons[step]);
    const mode = $derived(lesson?.id);
    const sample = $derived(samples[mode === "history" ? thickness : 8]);
    const plot = $derived(mode === "study" ? field : "Displacement");
    // Both revisions use the same displacement scale so their colors are comparable.
    const limit = $derived(Math.max(...samples[8][plot]));
    const credential = $derived(info.openRouter ? "OpenRouter API key" : "gateway token");
    const options = (...labels) => labels.map(label => ({id: label, label}));
    const formats = {
        Drawings: "PDF sheets and full-scale DXF views",
        STEP: "Editable solids for another CAD tool",
        "3MF": "All parts on one slicer plate",
        BOM: "CSV parts list with quantities and revisions",
    };

    onMount(() => {
        dialog.showModal();
        heading.focus();
    });

    async function go(next) {
        error = "";
        step = next;
        await tick();
        heading.focus();
    }

    async function save(event) {
        event.preventDefault();
        if (saving || !key.trim()) return;
        if (/^•|\s/.test(key.trim())) {
            error = "Paste the full " + credential + " without spaces.";
            return;
        }
        saving = true;
        try {
            await window.panda.settings.set({ apiKey: key.trim() });
            onsaved();
            onclose();
        } catch {
            error = "Couldn’t save the key. Try again or add it later in Settings.";
            saving = false;
        }
    }
</script>

<dialog bind:this={dialog} aria-labelledby="tutorial-title"
    oncancel={(event) => { event.preventDefault(); if (!saving) onclose(); }}>
    <header>
        <span>Tour · {step + 1} of {last + 1}</span>
        {#if step < last}
            <button class="btn ghost" onclick={() => info.hasKey ? onclose() : go(last)}>Skip tour</button>
        {:else if !lesson}
            <button class="btn ghost" disabled={saving} onclick={onclose}>Set up later</button>
        {/if}
    </header>
    <nav aria-label="Tour topics" inert={saving}>
        {#each topics as topic (topic.id)}
            <button aria-current={step === topic.id ? "step" : undefined} onclick={() => go(topic.id)}>
                <topic.icon size={15} />{topic.label}
            </button>
        {/each}
    </nav>
    <div class="lesson">
        {#if lesson}
            <div class="demo">
                <div class="stage" class:drawing={mode === "export" || (mode === "research" && reference === "Drawing")}>
                    {#if mode === "research" && reference === "Search"}
                        <div class="browser">
                            <strong><Globe size={15}/> Browser · Example search</strong>
                            <div class="query"><Search size={15}/>608-2RS bearing dimensions PDF</div>
                            <button onclick={() => reference = "Drawing"}>
                                <FileText size={23}/>
                                <span><b>Open the bearing drawing</b>Check the supplier’s dimensions</span>
                                <ArrowRight size={15}/>
                            </button>
                            <button onclick={() => reference = "3D view"}>
                                <Ruler size={23}/>
                                <span><b>Inspect the bearing in 3D</b>Match the seat to the outer ring</span>
                                <ArrowRight size={15}/>
                            </button>
                        </div>
                    {:else if mode === "export" || (mode === "research" && reference === "Drawing")}
                        <svg viewBox="0 0 400 240" role="img" aria-label={mode === "research" ? "Bearing dimensions in millimetres" : "Roller arm plan and elevation in millimetres"}>
                            {#if mode === "research"}
                                <g transform="translate(150 128)">
                                    {#each [76, 65, 39, 28] as r}<circle {r} />{/each}
                                    <path d="M-88 0H88 M0 -88V88" stroke-dasharray="10 3 2 3" opacity=".45"/>
                                    <path d="M-76 -4V-94 M76 -4V-94 M-76 -90H76 M-28 0V12 M28 0V12 M-28 8H28"/>
                                    <text y="-98">Ø22</text><text y="1">Ø8</text>
                                </g>
                                <path d="M280 52h48v152h-48z M280 100h48 M280 156h48 M280 52V33 M328 52V33 M280 38H328"/>
                                <text x="304" y="30">7</text>
                            {:else}
                                <g transform="translate(200 102) scale(2.8)">
                                    <rect x="-57" y="-18" width="114" height="36" rx="6" />
                                    {#each [-21,-2,17] as cx}<circle {cx} r="7" />{/each}
                                    <circle cx="39" r="11" />
                                    {#each [-49,-36] as cx}{#each [-10,10] as cy}<circle {cx} {cy} r="2.25" />{/each}{/each}
                                    <path d="M-57 29h114v8H-57z M-57 -12V-26 M57 -12V-26 M-57 -24H57 M57 29H65 M57 37H65 M63 29V37"/>
                                </g>
                                <text x="200" y="27">114</text><text x="388" y="199">8</text>
                            {/if}
                        </svg>
                    {:else}
                        <TourModel {sample} {limit} {mode} field={plot} {angle} {separation} {selected}/>
                        <span class="hint"><Rotate3d size={14} /> Drag to rotate</span>
                    {/if}
                    {#if mode === "study" || mode === "history"}
                        <div class="scale">
                            0 <i style:background={'linear-gradient(to right,' + palette.join(",") + ')'}></i>
                            {limit.toPrecision(3)} {plot === "Stress" ? "MPa" : "mm"}
                        </div>
                    {/if}
                </div>
                <div class="tools">
                    {#if mode === "welcome"}
                        <b>Roller arm · 114 × 36 × 8 mm</b>
                        <span>Interactive example · No API key needed</span>
                    {:else if mode === "research"}
                        <Segmented options={options("Search", "Drawing", "3D view")} bind:value={reference}/>
                        <span>608-2RS · 8 mm bore · 22 mm outside · 7 mm wide</span>
                    {:else if mode === "assembly"}
                        <label>Exploded view <output>{separation} mm</output>
                            <input type="range" min="0" max="32" bind:value={separation} aria-label="Part separation"/>
                        </label>
                    {:else if mode === "hardware"}
                        <Segmented options={options("Bearing","Screws")} bind:value={selected}/>
                        <span>{selected === "Bearing" ? "1 × 608-2RS bearing · Ø22 mm seat" : "4 × M4 × 16 socket screws · Ø4.5 mm holes"}</span>
                    {:else if mode === "motion"}
                        <label>Drive {angle}° <output>Output {-(angle / 2)}°</output>
                            <input type="range" min="0" max="360" bind:value={angle} aria-label="Drive angle"/>
                        </label>
                    {:else if mode === "study"}
                        <Segmented options={options("Displacement","Stress")} bind:value={field}/>
                        <span>Precomputed surface estimates · Arm only · 100 N ↓</span>
                    {:else if mode === "history"}
                        <Segmented options={["8","12"].map(id => ({id, label:id+" mm"}))} bind:value={thickness}/>
                        <span>{sample.mass} g · {Math.max(...sample.Displacement).toFixed(3)} mm max displacement</span>
                    {:else}
                        <Segmented size="sm" options={options(...Object.keys(formats))} bind:value={format}/>
                        <span>{formats[format]}</span>
                    {/if}
                </div>
            </div>
            <div class="copy">
                <h2 tabindex="-1" bind:this={heading} id="tutorial-title">{lesson.title}</h2>
                <p>{lesson.text}</p>
                <blockquote><strong><MessageSquare size={14}/> Example prompt</strong>{lesson.prompt}</blockquote>
            </div>
        {:else}
            <div class="demo">
                <div class="stage"><TourKey /></div>
            </div>
            <div class="copy">
                <h2 tabindex="-1" bind:this={heading} id="tutorial-title">Add your {credential}</h2>
                <p>Panda uses your {credential} to send design requests to {info.openRouter ? "OpenRouter" : "your configured gateway"}. You can also set it up later in Settings.</p>
                <form id="access" onsubmit={save}>
                    <label for="tutorial-key">{info.openRouter ? "OpenRouter API key" : "Gateway token"}</label>
                    {#if info.openRouter}
                        <a href="https://openrouter.ai/keys" target="_blank" rel="noopener noreferrer">Get a key <ExternalLink size={13} /></a>
                    {/if}
                    <input id="tutorial-key" class="field" type="password" required autocomplete="off" spellcheck="false"
                        placeholder={info.openRouter ? "sk-or-…" : "Paste your token"} bind:value={key} disabled={saving} />
                    {#if error}<small role="alert">{error}</small>{/if}
                </form>
            </div>
        {/if}
    </div>
    {#if step === last && info.runtime?.installable && !info.runtime.current}
        <p>Finish setting up the CAD engine on the home screen before your first build.</p>
    {/if}
    <footer>
        {#if step > 0}<button class="btn" disabled={saving} onclick={() => go(step - 1)}>Back</button>{/if}
        {#if !lesson}
            <button class="btn primary" form="access" disabled={saving || !key.trim()}>{saving ? "Saving…" : "Save and finish"}</button>
        {:else if step === last}
            <button class="btn primary" onclick={onclose}>Finish tour</button>
        {:else}
            <button class="btn primary" onclick={() => go(step + 1)}>{step === lessons.length - 1 ? "Set up access" : "Next"} <ArrowRight size={15} /></button>
        {/if}
    </footer>
</dialog>

<style>
    dialog {
        width: min(1010px, 94vw);
        border: 1px solid var(--line);
        border-radius: 24px;
        background: var(--surface);
        color: var(--text);
        padding: 20px 28px 26px;
        box-shadow: var(--shadow-lg);
    }
    dialog::backdrop { background: var(--scrim); backdrop-filter: blur(6px); }
    header, footer, strong, a, form, .hint, .scale, label {
        display:flex; align-items:center; gap:8px;
    }
    header, form, label { justify-content:space-between; }
    header { min-height:34px; margin-bottom:12px; font-size:13px; color:var(--text-2); }
    header button { margin-right:-12px; }
    nav {
        display:flex;
        gap:1px;
        width:fit-content;
        max-width:100%;
        margin-inline:auto;
        overflow-x:auto;
        padding:5px;
        border-radius:999px;
        background:var(--bg-1);
    }
    nav button {
        display:flex;
        align-items:center;
        gap:6px;
        padding:9px 16px;
        border-radius:999px;
        font-size:13px;
        font-weight:550;
        color:var(--text-2);
    }
    nav button:hover { background:var(--bg-2); }
    nav button[aria-current] { background:var(--surface); color:var(--text); box-shadow:var(--shadow-sm); }
    .lesson { display:grid; grid-template-columns: 1.14fr 1fr; gap:30px; margin-top:22px; min-height:354px; }
    .copy { align-self:center; }
    .demo { display:flex; flex-direction:column; border:1px solid var(--line); border-radius:18px; overflow:hidden; }
    .stage {
        flex:1; min-height:258px; position:relative; overflow:hidden;
        background-color:color-mix(in srgb, #68a8d9 12%, var(--bg-1));
        background-image:radial-gradient(#6592b63d 1px, transparent 1px);
        background-size:16px 16px;
    }
    .browser { margin:22px; padding:18px; border-radius:15px; background:var(--surface); box-shadow:var(--shadow); }
    .browser button, .query { display:flex; align-items:center; gap:12px; width:100%; text-align:left; font-size:13px; }
    .query { border-radius:20px; background:var(--bg-2); padding:8px 12px; margin:10px 0; }
    .browser span { flex:1; color:var(--text-2); font-size:12px; }
    .browser b { display:block; color:var(--text); font-size:14px; }
    .browser button { border-radius:10px; padding:8px; }
    .browser button:hover { background:var(--bg-1); }
    .drawing { display:grid; place-items:center; }
    svg[role="img"] { width:94%; fill:none; stroke:var(--text-2); stroke-width:1.4; }
    svg path, svg circle, svg rect { vector-effect:non-scaling-stroke; }
    svg text { fill:var(--text); stroke:none; font:14px var(--mono); text-anchor:middle; }
    .hint { position:absolute; top:18px; left:18px; pointer-events:none; font-size:12px; color:var(--text-2); }
    .scale { position:absolute; bottom:14px; width:80%; left:10%; font:11px var(--mono); pointer-events:none; }
    .scale i { flex:1; height:7px; border-radius:5px; }
    .tools { display:flex; flex-direction:column; align-items:center; justify-content:center; gap:8px; min-height:94px; padding:12px; }
    .tools span { font-size:13px; color:var(--text-2); }
    .tools label { width:88%; }
    output { font:13px var(--mono); }
    blockquote { margin:18px 0 0; padding:14px 16px; border-radius:14px; font-size:14px; background:var(--bg-1); user-select:text; }
    strong { margin-bottom:6px; color:var(--text-2); font-size:12px; }
    label, form { flex-wrap:wrap; }
    input[type="range"] { width:100%; accent-color:var(--accent); margin:4px 0; }
    h2 { margin:0 0 10px; font-size:27px; line-height:1.12; letter-spacing:-0.8px; outline:none; }
    p { margin:8px 0 0; color:var(--text-2); font-size:15px; }
    footer { margin-top:22px; }
    .primary { margin-left:auto; }
    form { margin-top:22px; font-weight:550; }
    a { color:var(--text-2); font-size:13px; gap:4px; }
    small { color:var(--bad); }
    @media (max-width:930px) {
        .lesson { grid-template-columns:1fr; }
    }
</style>
