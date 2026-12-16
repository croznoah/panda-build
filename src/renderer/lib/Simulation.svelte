<script>
    import { onMount, untrack } from "svelte";
    import { Activity, Sparkles, Box, Scissors, Download, Grid3X3, LoaderCircle, MousePointer2, Pause, Play, RotateCcw, ChevronDown, GitCompare, SlidersHorizontal, Info, CircleCheck, X, ArrowUpRight, TriangleAlert, Layers } from "@lucide/svelte";
    import { SimulationView, palette, range, support } from "./simulation-view.js";
    import { partLabel } from "./part-label.js";
    import ViewCube from "./ViewCube.svelte";
    import Segmented from "./Segmented.svelte";

    let { previews = new Map(), projectId, modelVersion, active, running, theme, askPanda, notify } = $props();
    const kinds = { connector:"Axial connector", spring:"Spring", stop:"One-sided stop", convection:"Convection", radiation:"Emissivity", impact:"Impact face", fixed:"Fixed", support:"Restrained", pin:"Radial pin", force:"Force", pressure:"Pressure", torque:"Torque", gravity:"Gravity", mass:"Attached mass", displacement:"Enforced move", temperature:"Temperature", heat:"Heat input" };
    const units = { connector:"N/mm", spring:"N/mm", stop:"N/mm", convection:"W/m²K", force:"N", pressure:"MPa", torque:"N·mm", heat:"W", temperature:"°C", gravity:"1 g", mass:"g", displacement:"mm" };
    const types = { Plastic:"Plastic deformation", Impact:"Plane impact", Harmonic:"Forced response", Nonlinear:"Finite deformation", Thermoelastic:"Thermal stress", Static:"Static stress", Modal:"Natural frequencies", Thermal:"Heat transfer", Buckling:"Linear buckling", Fatigue:"Fatigue", Drop:"Drop impact", Motion:"Hinge motion", Topology:"Topology", Flow:"Creeping flow", Mechanism:"Mechanism", TimeHistory:"Transient response", RandomVibration:"Random vibration", Insertion:"Snap-fit insertion", PrintWarp:"Print warping", Shell:"Thin-wall shell", Airflow:"Airflow & cooling" };
    const fmt = (x) => Number.isFinite(x) ? String(+x.toPrecision(4)) : "—";
    // Legend ends: a value that is zero to within the scale reads as 0, not 1.8e-7.
    const tick = (x, span) => fmt(Math.abs(x) < 1e-4 * Math.max(span, 1e-30) ? 0 : x);
    const duration = (h) => h >= 8760 * 0.95 ? `${+(h / 8760).toPrecision(2)} year${Math.abs(h / 8760 - 1) < 0.05 ? "" : "s"}`
        : h >= 720 ? `${+(h / 730).toPrecision(2)} months` : h >= 48 ? `${+(h / 24).toPrecision(2)} days` : `${short(h)} h`;
    const short = (x) => Number.isFinite(x) ? String(+x.toPrecision(3)) : "—";
    const studyName = (s) => s.title || types[s.type] || s.type;
    let host, viewer = $state.raw(null);
    let parts = $state.raw([]), response = $state.raw(null);
    let busy = $state(""), error = $state(""), mode = $state("setup"), fieldIndex = $state(0);
    let probe = $state(null), wire = $state(false), deform = $state(false), animate = $state(false);
    let progress = $state(0), returning = false;
    let width = $state(0), height = $state(0), legendHeight = $state(0), introHeight = $state(0);
    let panelWidth = $state(Number(localStorage.getItem("simulationWidth")) || 0);
    let panelHeight = $state(Number(localStorage.getItem("simulationHeight")) || 0);
    let drag = $state(null);
    const stacked = $derived(width <= 620);
    const minimum = $derived(stacked ? Math.min(200, height / 2) : 286);
    const maximum = $derived(stacked ? Math.max(minimum, height - 270) : Math.max(minimum, width - 330));
    const preferred = $derived(stacked ? panelHeight || height * .58 : panelWidth || Math.min(340, width * .32));
    const clampSize = size => Math.round(Math.max(minimum, Math.min(maximum, size)));
    const size = $derived(clampSize(preferred));

    function resize(size) {
        if (stacked) panelHeight = size;
        else panelWidth = size;
    }
    function saveSize() {
        drag = null;
        localStorage.setItem(stacked ? "simulationHeight" : "simulationWidth", String(stacked ? panelHeight : panelWidth));
    }
    function resizeKey(e) {
        const keys = stacked ? ["ArrowUp", "ArrowDown"] : ["ArrowLeft", "ArrowRight"];
        if (!keys.includes(e.key)) return;
        e.preventDefault();
        resize(clampSize(size + (e.key === keys[0] ? 16 : -16)));
        saveSize();
    }

    let section = $state(null), cut = $state(0.5), hoverPoint = $state(null);
    let revision = $state(0), loaded = "", disposed = false;
    const study = $derived(response?.study);
    const result = $derived(response?.result);
    const checks = $derived(result?.checks);
    const conditions = $derived([...(study?.conditions || []), ...(study?.thermal || [])]);
    // How a printed part was modelled: the slicer settings used, or that it was treated as solid.
    const printSources = { user:"your settings", notes:"from project notes", assumed:"assumed settings", variant:"comparison case" };
    const upward = (b) => {
        const i = b.map(Math.abs).indexOf(Math.max(...b.map(Math.abs)));
        return Math.abs(b[i]) > 0.99 ? `${b[i] < 0 ? "−" : "+"}${"XYZ"[i]} up` : "tilted";
    };
    const printing = $derived.by(() => {
        const p = checks?.print;
        if (p) return { text:`${Math.round(p.infill * 100)}% ${p.pattern} · ${p.walls} walls · ${p.layer} mm layers · ${upward(p.build)}${p.buildAssumed ? " as modelled" : ""}`,
            source:p.calibrated ? "coupon-calibrated" : printSources[p.source] || printSources.assumed, assumed:!p.calibrated && (p.source || "assumed") === "assumed" };
        if (material?.printed && result) return { text:study?.print === false ? "Solid plastic estimate" : "Solid plastic: print settings not modelled in this study", source:"", assumed:true };
        return null;
    });
    const series = $derived(checks?.response || checks?.temperatures || checks?.impact || checks?.creep?.curve || checks?.travelHistory);
    const chartTitle = $derived(checks?.response ? "Amplitude · mm" : checks?.impact ? "Contact force · N"
        : checks?.creep?.curve ? (checks.creep.unit === "N" ? "Holding force over time · N" : "Creep deflection · mm")
        : checks?.travelHistory ? "Peak displacement · mm" : "Peak temperature · °C");
    const chartAxis = $derived(checks?.response ? "Hz" : checks?.creep?.curve ? "Hours" : "Seconds");
    // One curve per result: force against travel for insertion and large-deformation studies, else the time or frequency series.
    const curve = $derived.by(() => {
        const contact = checks?.contactHistory;
        if (contact?.length && contact.some(r => r.force != null))
            return {rows:[[0,0], ...contact.map(r => [r.travel, r.force])], title:"Insertion force · N", axis:"Travel · mm", unit:"N", xunit:"mm"};
        if (contact?.length)
            return {rows:[[0,0], ...contact.map(r => [100*r.scale, r.contactForce])], title:"Contact force · N", axis:"Load · %", unit:"N", xunit:"%"};
        if (checks?.dropHistory?.length)
            return {rows:[[0,0], ...checks.dropHistory.map(r => [r.t, r.force])], title:"Impact force · N", axis:"Time · ms", unit:"N", xunit:"ms"};
        if (checks?.loadCurve?.length)
            return {rows:[[0,0], ...checks.loadCurve.map(r => [r.travel, r.force])], title:"Force against travel · N", axis:"Travel · mm", unit:"N", xunit:"mm"};
        if (series?.length) {
            return {rows:series.map(r => [r[0], r.at(-1)]), title:chartTitle, axis:chartAxis, unit:chartTitle.split(" · ")[1], xunit:chartAxis === "Hours" ? "h" : chartAxis === "Hz" ? "Hz" : "s"};
        }
        return null;
    });
    const chart = $derived.by(() => {
        if (!curve) return null;
        const xs = curve.rows.map(r => r[0]), ys = curve.rows.map(r => r[1]);
        const min = Math.min(...ys), max = Math.max(...ys);
        const x0 = Math.min(...xs), x1 = Math.max(...xs);
        const X = (x) => 4 + 232*(x-x0)/(x1-x0 || 1), Y = (y) => 74 - 66*(y-min)/(max-min || 1);
        const pts = curve.rows.map(([x,y]) => [X(x), Y(y)]);
        const top = ys.indexOf(max);
        const base = Y(Math.max(min, Math.min(0, max)));
        return {...curve, pts, points:pts.map(p => p.map(v => v.toFixed(2)).join(",")).join(" "),
            area:`M${pts[0][0]},${base} L${pts.map(p => p.join(",")).join(" L")} L${pts.at(-1)[0]},${base}Z`,
            zero: min < 0 && max > 0 ? Y(0) : null, peak:{x:pts[top][0], y:pts[top][1], value:max, at:xs[top]},
            max, min, start:x0, end:x1};
    });
    function chartHover(e) {
        const box = e.currentTarget.getBoundingClientRect();
        const x = (e.clientX - box.left) / box.width * 240;
        let best = 0;
        chart.pts.forEach((p, i) => { if (Math.abs(p[0] - x) < Math.abs(chart.pts[best][0] - x)) best = i; });
        hoverPoint = {x:chart.pts[best][0], y:chart.pts[best][1], row:chart.rows[best]};
    }
    // Plain-language verdict: the governing margin, what limits it, and the margin relative to the limit.
    const verdict = $derived.by(() => {
        if (!result || !study) return null;
        const m = result.metrics;
        if (study.type === "Airflow" && checks?.airflow?.limitC != null) {
            const margin = m["Margin to service limit °C"], peak = m["Peak °C"], limit = checks.airflow.limitC;
            const level = margin >= 10 ? "good" : margin >= 0 ? "fair" : "bad";
            return {level, progress:limit / (limit + Math.max(peak, 1e-9)), marker:limit + " °C", value:peak, unit:"°C",
                headline:{good:"Runs cool enough", fair:"Close to its softening point", bad:`Too hot for ${checks.airflow.limitMaterial}`}[level],
                detail:`The hottest point reaches ${short(peak)} °C against about ${limit} °C for ${checks.airflow.limitMaterial}. `
                    + (level === "good" ? "Airflow keeps it comfortably below the limit." : "Add airflow, vents or fins, spread the heat, or use a higher-temperature material.")};
        }
        if (study.type === "PrintWarp") {
            const w = m["Bottom warp mm"], d = m["Peak distortion mm"];
            let level = w < 0.1 ? "good" : w < 0.3 ? "fair" : "bad";
            const bent = d >= 0.3 && level === "good";
            if (bent) level = "fair";
            return {level, progress:null, value:w, unit:"mm",
                headline:bent ? "Flat on the bed, but distorts" : {good:"Should print flat", fair:"Slight corner lift likely", bad:"Likely to warp"}[level],
                detail:`The bed face lifts about ${short(w)} mm once released${bent || d >= 0.3 ? `; the shape moves up to ${short(d)} mm where the colours peak` : ""}. `
                    + (level === "good" ? "No brim needed." : bent ? "Support long overhangs, or reorient so they sit lower." : "Add a brim, use an enclosure or reorient.")};
        }
        const options = [
            // A peak at an idealized support is a modelling artefact: the ratio away from supports governs whenever it is reported.
            m["Ratio away from supports"] != null && (checks?.singularAtSupport || m["Ratio away from supports"] > 1.02 * (m["Min strength ratio"] ?? Infinity))
                && ["Ratio away from supports", "material strength away from the supports"],
            m["Snap strain ratio"] != null && ["Snap strain ratio", "snap strain"],
            m["Strain ratio"] != null && ["Strain ratio", "strain limit"],
            m["Min strength ratio"] != null && ["Min strength ratio", checks?.print?.layerLimited ? "layer adhesion" : "material strength"],
            m["Buckling factor"] != null && ["Buckling factor", "buckling"],
        ].filter(Boolean);
        if (!options.length) return null;
        const [key, limit] = options[0];
        const r = m[key];
        const level = r >= 1.5 ? "good" : r >= 0.97 ? "fair" : "bad";
        const when = [checks?.creep ? `after ${duration(checks.creep.hours)}` : "", checks?.temperature ? `at ${short(checks.temperature.celsius)} °C` : ""].filter(Boolean).join(" ");
        let detail;
        if (key === "Buckling factor") detail = `Buckles at ${short(r)}× the applied load.`;
        else if (key === "Snap strain ratio") detail = `Peak arm strain ${short(m["Peak strain %"])}% against ${short(m["Peak strain %"]*r)}% allowed.`;
        else if (key === "Strain ratio") detail = `Peak strain ${short(m["Peak strain %"])}% against a ${short(checks?.strainLimitPct)}% working limit.`;
        else if (key === "Ratio away from supports") detail = `The peak at the idealized support (ratio ${short(m["Min strength ratio"])}) depends on how the part is held; the margin away from it governs.`;
        else if (key === "Min strength ratio" && m["Stress away from impact MPa"] != null)
            detail = `Peak ${short(m["Stress away from impact MPa"])} MPa away from the contact point against ${limit}; the ${short(m["Peak stress MPa"])} MPa contact peak is local.`;
        else if (m["Peak stress MPa"] != null) detail = `Peak ${short(m["Peak stress MPa"] )} MPa against ${limit}${key === "Min strength ratio" && !checks?.print ? " of " + short(m["Peak stress MPa"]*r) + " MPa" : ""}.`;
        // Name the load the verdict was judged at, so "Likely to fail" never stands without its case.
        // Forces and torques add as vectors (a load split into components reads as its resultant).
        const unit = (axis) => {
            if (Array.isArray(axis)) { const n = Math.hypot(...axis) || 1; return axis.map(v => v / n); }
            const v = [0, 0, 0]; v["XYZ".indexOf(String(axis).at(-1))] = String(axis).startsWith("-") ? -1 : 1; return v;
        };
        const amount = (kind) => {
            const list = conditions.filter(c => c.kind === kind && Number.isFinite(c.value));
            if (kind !== "force" && kind !== "torque") return list.reduce((t, c) => t + Math.abs(c.value), 0);
            const sum = list.reduce((t, c) => unit(c.axis).map((u, i) => t[i] + u * c.value), [0, 0, 0]);
            return Math.hypot(...sum);
        };
        const loads = [["force", "N"], ["torque", "N·mm"], ["pressure", "MPa"], ["displacement", "mm push"], ["mass", "g carried"]]
            .map(([k, u]) => [amount(k) * (k === "mass" ? 1 : checks?.reachedFraction ?? 1), u]).filter(([v]) => v > 0).map(([v, u]) => `${short(v)} ${u}`);
        if (checks?.reachedFraction) loads[0] = `${loads[0] ?? "the load"} (${Math.round(checks.reachedFraction * 100)}% of the requested load, where the solve stopped)`;
        if (conditions.some(c => c.kind === "gravity")) loads.push("its own weight");
        if (loads.length) detail = `At ${loads.join(" + ")}: ${detail.charAt(0).toLowerCase()}${detail.slice(1)}`;
        return {level, progress:r/(r+1), marker:"1×", value:r, unit:"×", limit,
            headline:level === "bad" ? `Likely to fail${when ? " " + when : ""}` : r < 1 ? `At the limit${when ? " " + when : ""}` : `Holds${when ? " " + when : ""} with ${short(r)}× margin`,
            sub:r < 1 ? `${level === "bad" ? "Over" : "Just over"} the ${limit} limit by ${+(100*(1/r-1)).toPrecision(2)}%` : level === "fair" ? `Thin margin: limited by ${limit}` : `Limited by ${limit}`,
            detail:detail + (limit === "layer adhesion" && r < 1.5 ? " Reorient so layers run along the load path, or add walls." : "")};
    });
    // A ratio of 1 lands at the midpoint. Higher margins approach the right edge.
    const segmentCount = 24;
    const data = $derived(result?.geometry || response?.preview);
    const field = $derived(mode === "results" && result ? result.fields[fieldIndex] : null);
    const seconds = $derived(field?.motion?.seconds || field?.mechanism?.frames.at(-1)?.time);
    const playable = $derived(field?.vector || field?.motion || field?.mechanism);
    const metricFor = (f) => ({
        Stress:"Peak stress MPa", Displacement:"Displacement mm", "Safety factor":"Min strength ratio",
        "Equivalent plastic strain":"Plastic strain %", Temperature:"Peak °C", "Fatigue life":"Cycles at peak",
        Buckling:"Buckling factor", "Material density":"Retained %", "Displacement envelope":"Peak travel mm",
        "Print strength ratio":"Min strength ratio", "Contact pressure":"Peak pressure MPa", "Peak travel":"Peak travel mm",
        Pressure:"Peak pressure Pa", Speed:"Peak speed m/s", "RMS travel":"Peak RMS mm", "Peak-time displacement":"Displacement mm",
        "Peak amplitude":"Amplitude mm", "Peak stress":"Peak stress MPa", "Air speed":"Peak air speed m/s", "Warp distortion":"Peak distortion mm", "Residual stress":"Residual stress MPa", Strain:"Peak strain %",
    })[f.name] || (f.name.startsWith("Mode ") ? f.name+" Hz" : null);
    const rows = $derived(result?.fields.map(f => {
        const key = metricFor(f);
        const value = f.name === "Mesh quality" ? checks?.minQuality : result.metrics[key];
        const unit = key?.endsWith(" Hz") ? "Hz" : key === "Buckling factor" ? "×" : f.name === "Mesh quality" ? "" : f.unit;
        const name = ({Stress:"Peak stress", "Safety factor":"Min. strength ratio", "Material density":"Retained material",
            Temperature:"Peak temperature", Buckling:"Buckling factor", "Equivalent plastic strain":"Plastic strain",
            "Print strength ratio":"Min. print strength ratio", "RMS travel":"Peak RMS travel", "Peak-time displacement":"Peak displacement"})[f.name] || f.name;
        return {name, unit, value, key};
    }) || []);
    // Extra metrics: split the unit off the name ("Peak insertion force N" -> "Peak insertion force", "N").
    const moreMetrics = $derived(Object.entries(result?.metrics || {}).filter(([key]) =>
        !rows.some(row => row.key === key) && key !== "Mass g").map(([key, value]) => {
            const m = key.match(/^(.*?)\s(N|mm|MPa|%|g|Hz|°C|h|J|N·mm|Pa|m\/s|mm²|ms|µs|W|W\/m²K|L\/min|N s)$/);
            return [m ? m[1] : key, value, m ? m[2] : key.endsWith("ratio") || key.endsWith("factor") ? "×" : ""];
        }));
    // The verdict card already says when strength is exceeded and when layers govern.
    const warnings = $derived(result?.notes.filter(n => /exceeds|low-quality|last retained|Archived run|layer adhesion/i.test(n)
        && !(verdict && /exceeds the selected strength|fails by layer adhesion/i.test(n))) || []);
    const notes = $derived(result?.notes.filter(n => n !== checks?.warning && !warnings.includes(n) && !n.startsWith("Check mesh convergence")) || []);
    const limits = $derived(field && range(field));
    // The model pin repeats the panel's number at the place it comes from.
    const pin = $derived.by(() => {
        if (!field || !checks?.peakAt) return null;
        const row = rows[fieldIndex];
        if (field.name === "Stress") return {point:checks.peakAt, value:row?.value, label:"Peak", unit:"MPa"};
        if (field.name === "Safety factor" && !checks.print) return {point:checks.peakAt, value:row?.value, label:"Weakest", unit:"×"};
        if (field.reverse) return {label:"Weakest"};
        if (field.name === "Warp distortion") return {point:checks.peakAt, value:result.metrics["Bottom warp mm"], label:"Lifts", unit:"mm"};
        return null;
    });
    const material = $derived(typeof study?.material === "string" ? response.materials[study.material] : study?.material);
    const inputs = { yieldMPa:"Initial yield · MPa",hardening:"Hardening · MPa",filterRadius:"Filter radius · mm", damping:"Damping ratio",modes:"Modes", increments:"Load increments", thickness:"Wall · mm", temperature:"Service · °C", reference:"Reference · °C", initial:"Initial · °C", specificHeat:"Heat capacity · J/kg K", expansion:"Expansion · /K", stiffness:"Contact · N/mm",torsion:"Spring · N mm/rad",drag:"Damping · N mm s/rad",height:"Drop height · mm",dt:"Step · s",steps:"Steps",pivot:"Pivot · mm",axis:"Axis",gravity:"Gravity",speed:"Initial rad/s",seconds:"Duration · s",torque:"Torque · N mm",fraction:"Retained fraction",iterations:"Iterations",stress1:"High · MPa",stress2:"Low · MPa",cycles1:"Cycles at high",cycles2:"Cycles at low"};
    const parameters = $derived(Object.entries(inputs).filter(([key]) => study?.[key] != null));
    const current = $derived(response?.history.findIndex((r) => r.id === result?.id) ?? -1);
    const other = $derived(response?.history.find((r, i) => i !== current && r.study.part === study?.part && r.study.type === study?.type));
    const partNames = s => s.parts?.length ? s.parts : [s.part];
    const partTitle = names => names.map(name => partLabel({name, info: parts.find(p => p.name === name)})).join(" + ");
    const normalize = text => text.toLowerCase().replace(/[\s_-]+/g, "");
    function runTitle(s, label) {
        // Strip only a matching part prefix, preserving custom study titles.
        const title = studyName(s);
        const match = title.match(/^(.+?)\s*(?:[—–:]| - )\s*(.+)$/);
        if (match && [label, partNames(s).join(" + ")].some(name => normalize(name) === normalize(match[1]))) return match[2];
        return title;
    }
    const label = $derived(study ? partTitle(partNames(study)) : response && partTitle([response.part]));
    const headerParts = $derived(study ? partNames(study).slice(0, 4) : []);
    const groups = $derived.by(() => {
        const byPart = new Map();
        for (const [index, run] of (response?.history ?? []).entries()) {
            const names = partNames(run.study);
            const key = JSON.stringify(names);
            if (!byPart.has(key)) byPart.set(key, {names, title: partTitle(names), runs: []});
            const group = byPart.get(key);
            group.runs.push({id: run.id, title: runTitle(run.study, group.title), type: types[run.study.type] || run.study.type, index});
        }
        return [...byPart.values()];
    });
    const face = $derived(data?.faces.find((f) => f.id === probe?.id));

    onMount(() => {
        viewer = new SimulationView(host, (hit) => probe = hit);
        const off = window.panda.on.simulation((event) => {
            if (event.projectId === projectId) revision++;
        });
        return () => {
            disposed = true;
            off();
            viewer.dispose();
        };
    });

    $effect(() => {
        const key = modelVersion + "/" + revision;
        if (active && !busy && loaded !== key) {
            loaded = key;
            untrack(() => load());
        }
    });
    $effect(() => {
        if (viewer?.data && data && (viewer.data !== data || viewer.field !== field)) viewer.fadePrevious();
        viewer?.show(data, conditions.flatMap(c => c.kind === "connector" ? [c,{...c,face:c.other}] : [c]), probe?.id, field, wire, theme, deform, pin, untrack(() => progress));
    });
    $effect(() => viewer?.fit(playable ? legendHeight : data && !study ? introHeight : 0));
    $effect(() => viewer?.setSection(section, cut));
    $effect(() => {
        mode; fieldIndex; result;
        probe = hoverPoint = null;
        animate = deform = returning = false;
        progress = 0;
    });

    function seek(fraction) {
        progress = fraction;
        viewer?.seek?.(fraction);
    }
    function scrub(fraction) {
        animate = returning = false;
        deform = fraction > 0;
        seek(fraction);
    }
    function play() {
        if (!animate) {
            if (progress === 1) seek(0);
            deform = true;
        }
        animate = !animate;
    }
    $effect(() => {
        if (!active || !animate || !playable) return;
        // Motion follows simulation time. Static deformation eases out and back.
        const durationMs = seconds ? seconds * 1000 : 400 * Math.PI;
        const start = untrack(() => {
            if (seconds) return progress;
            const phase = Math.acos(1 - 2 * progress) / Math.PI;
            return returning ? 2 - phase : phase;
        });
        const origin = performance.now();
        let frame;
        const tick = now => {
            const phase = start + Math.max(0, now - origin) / durationMs;
            returning = !seconds && phase % 2 >= 1;
            seek(seconds ? phase % 1 : (1 - Math.cos(phase * Math.PI)) / 2);
            frame = requestAnimationFrame(tick);
        };
        frame = requestAnimationFrame(tick);
        return () => cancelAnimationFrame(frame);
    });

    async function load(args = {}) {
        busy = "load";
        error = "";
        try {
            const file = await window.panda.files.read(projectId, "out/manifest.json");
            parts = file.kind === "text" ? JSON.parse(file.text).filter((p) => !p.reference) : [];
            const setup = await window.panda.files.read(projectId, "simulation/study.json");
            if (!parts.length && setup.kind !== "text") {
                response = null;
                return;
            }
            if (!args.key && !args.part && setup.kind !== "text") args.part = parts[0]?.name;
            const next = await window.panda.simulation(projectId, { action:"load", ...args });
            if (next.error) throw Error(next.error);
            if (disposed) return;
            suggestions = null;
            response = next;
            fieldIndex = 0;
            mode = next.result ? "results" : "setup";
            probe = null;
            animate = deform = false;
        } catch (e) {
            response = null;
            error = e.message;
        } finally {
            busy = "";
        }
    }

    async function exportReport() {
        busy = "report";
        error = "";
        try {
            const reply = await window.panda.simulation(projectId, {action:"report", key:result.id, name:studyName(study) + " " + study.part});
            if (reply.error) throw Error(reply.error);
            if (reply.path) notify?.(`Saved the simulation report to ${reply.folder}/`, [
                { label:"Show in folder", link:true, run:() => window.panda.files.openExported(reply.path, "reveal") },
                { label:"Open PDF", run:() => window.panda.files.openExported(reply.path, "open") },
            ]);
        } catch (e) {
            error = e.message;
        } finally {
            busy = "";
        }
    }

    const defaults = [
        { label:"How much will this part bend under load?", prompt:"check stress and deflection under " },
        { label:"Which frequencies will make this part vibrate most?", prompt:"find the first four natural frequencies. " },
        { label:"How will heat spread through this part?", prompt:"simulate heat flow from " },
    ];
    let suggestions = $state.raw(null);
    $effect(() => {
        if (!active || running || busy || study || !response?.preview) return;
        const { part, preview, history } = response;
        const previousRuns = history.filter(r => r.study.part === part).slice(0, 3).map(r => ({
            type: r.study.type, title: r.study.title, sameGeometry: r.study.revision === preview.revision,
            metrics: Object.fromEntries(Object.entries(r.metrics || {}).filter(([,v]) => Number.isFinite(v)).slice(0, 6)),
        }));
        // A late reply must never replace suggestions for a different selection.
        let stale = false;
        const request = { action:"suggest", part, revision:preview.revision, preview:previews.get(part), previousRuns };
        window.panda.simulation(projectId, request).catch(() => null).then(items => {
            if (!stale) suggestions = Array.isArray(items) && items.length === 3 ? items : defaults;
        });
        return () => { stale = true; };
    });

    function ask(text) {
        let context = result ? "For " + studyName(study) + " on " + study.part + (current > 0 ? " (run " + result.id.slice(0,8) + ")" : "") + ", " :
            response ? "For " + response.part + ", " : "";
        if (probe) {
            context += "at face " + probe.id + " near (" + probe.point.map(fmt).join(", ") + ") mm, ";
            if (field) context += "where " + field.name.toLowerCase() + " is " + fmt(probe.value) + " " + field.unit + ", ";
        }
        askPanda(context ? context + text.replace(/^[A-Z](?=[a-z])/, c => c.toLowerCase()) : text);
    }
</script>

{#snippet testSkeleton()}
    <div class="tests" aria-hidden="true">
        {#each [65, 78, 70] as length}
            <div class="placeholder"><span style:width={length + "%"}></span><i></i></div>
        {/each}
    </div>
{/snippet}

{#snippet metric(name, value, unit = "")}
    <div class="line compare"><span>{name}</span><b>{value}{#if unit}&nbsp;<em>{unit}</em>{/if}</b></div>
{/snippet}

{#snippet vector(name, values, unit)}
    <div class="vector">
        <div class="line"><span>{name}</span><span>{unit}</span></div>
        <div class="axes">
            {#each values as value,i}
                <div><small>{"XYZ"[i]}</small><b>{fmt(value)}</b></div>
            {/each}
        </div>
    </div>
{/snippet}

<div class="simulation" bind:clientWidth={width} bind:clientHeight={height} style:--size={size + "px"}>
    <section class="stage" aria-label="Simulation viewport">
        <div class="canvas" bind:this={host}></div>
        {#if data}
            <div class="top">
                <div class="group">
                    {#if result}
                        <Segmented size="sm" bind:value={mode} options={[{id:"setup", label:"Setup"}, {id:"results", label:"Results"}]} />
                    {:else}
                        {@const canPick = parts.length > 1 && !study}
                        <div class="badge" class:picker={canPick} title={label}>
                            {#if busy === "load"}<LoaderCircle class="spin" size={16}/>
                            {:else if previews.get(response.part) && !study?.parts?.length}
                                <img src={previews.get(response.part)} alt="" />
                            {:else}<Box size={16} />{/if}
                            <span>{label}</span>
                            {#if canPick}
                                <ChevronDown size={14} />
                                <select disabled={!!busy} aria-label="View part" value={response.part} onchange={(e) => load({part:e.currentTarget.value})}>
                                    {#each parts as p (p.name)}
                                        <option value={p.name}>
                                            {#if previews.get(p.name)}<img src={previews.get(p.name)} alt="" />
                                            {:else}<Box size={20} />{/if}
                                            <span class="run">
                                                {partLabel({name:p.name, info:p})}
                                                {#if p.size?.length}<small>{p.size.map(fmt).join(" × ")} mm</small>{/if}
                                            </span>
                                        </option>
                                    {/each}
                                </select>
                            {/if}
                        </div>
                    {/if}
                    <button class="icon" class:on={wire} title="Show mesh" aria-label="Show mesh" aria-pressed={wire} onclick={() => wire = !wire}><Grid3X3 size={16}/></button>
                    <button class="icon" class:on={section} title="Section view" aria-label="Section view" aria-pressed={!!section} onclick={() => section = section ? null : "X"}><Scissors size={16}/></button>
                    {#if section}
                        <div class="section" role="group" aria-label="Section plane">
                            {#each ["X","Y","Z"] as a}
                                <button aria-pressed={section === a} onclick={() => section = a}>{a}</button>
                            {/each}
                            <input type="range" min="0.02" max="0.98" step="0.005" bind:value={cut} aria-label="Section position"/>
                        </div>
                    {/if}
                </div>
                {#if viewer}<ViewCube {viewer} />{/if}
            </div>
            <div class="bottom">
                {#if probe}
                    <div class="probe">
                        <button onclick={() => ask(field ? "explain this result and how to improve it." : "use this face for ")}>Face {probe.id} · {field ? fmt(probe.value) + " " + field.unit : face.type + " · " + fmt(face.area) + " mm²"} <ArrowUpRight size={13}/></button>
                        <button aria-label="Clear probe" onclick={() => probe = null}><X size={13}/></button>
                    </div>
                {/if}
                {#if field}
                    {#key field}
                    <div class="legend" bind:clientHeight={legendHeight}>
                        <div class="line"><b>{field.name === "Stress" ? "Surface stress" : field.name}</b><span>{field.unit}</span></div>
                        <div class="ramp" style:background={"linear-gradient(90deg," + (field.reverse ? [...palette].reverse() : palette).join(",") + ")"}></div>
                        <div class="line nums"><span>{tick(limits.min, limits.max - limits.min)}</span><span>{fmt((limits.min+limits.max)/2)}</span><span>{fmt(limits.max)}{limits.capped ? "+" : ""}</span></div>
                        {#if field.name === "Stress" && result.metrics["Peak stress MPa"] > limits.max * 1.05}
                            <p class="smoothed">Colours average neighbouring elements; the pin marks the sharper element peak.</p>
                        {/if}
                        {#if playable}
                            <div class="playback" role="group" aria-label="Simulation playback">
                                {#if seconds}
                                    <div class="line">
                                        <b>Motion</b>
                                        <span>{fmt(progress * seconds)} / {fmt(seconds)} s</span>
                                    </div>
                                {/if}
                                <div class="line transport">
                                    <button class="play" aria-label={animate ? "Pause" : "Play"} onclick={play}>
                                        {#if animate}<Pause size={14} fill="currentColor"/>{:else}<Play size={14} fill="currentColor"/>{/if}
                                    </button>
                                    <input type="range" min="0" max="1" step="0.001" value={progress}
                                        aria-label={seconds ? "Motion time" : "Deformation amount"}
                                        aria-valuetext={seconds ? fmt(progress * seconds) + " seconds" : Math.round(progress * 100) + "%"}
                                        style:--played={progress * 100 + "%"}
                                        onpointerdown={() => animate = false} oninput={e => scrub(e.currentTarget.valueAsNumber)}/>
                                    <button class="reset" aria-label="Reset playback" title="Reset playback" onclick={() => scrub(0)}><RotateCcw size={15}/></button>
                                </div>
                            </div>
                        {/if}
                    </div>
                    {/key}
                    <small>{deform && field.vector ? "Exaggerated shape · " : ""}Hover to read values · click to ask about a spot</small>
                {:else if !study}
                    <div class="intro" class:waiting={running} bind:clientHeight={introHeight}>
                        {#if running}
                            <h2><LoaderCircle size={17} class="spin"/> Waiting for study results</h2>
                        {:else}
                            <h2><Sparkles size={17}/> Suggested simulations</h2>
                            <p role="status">
                                {#if busy}Preparing simulation view…
                                {:else if !suggestions}Finding tests for {label}…
                                {:else if suggestions === defaults}Choose a test or describe your own in chat.
                                {:else}Based on your design and selected part.{/if}
                            </p>
                            {#if busy || !suggestions}
                                {@render testSkeleton()}
                            {:else}
                                <div class="tests">
                                    {#each suggestions as test, index}
                                        <button title={test.prompt} style:--delay={index * 45 + "ms"} onclick={() => ask(test.prompt)}>
                                            {test.label} <ArrowUpRight size={16}/>
                                        </button>
                                    {/each}
                                </div>
                            {/if}
                        {/if}
                    </div>
                {:else if !probe}
                    <div class="probe"><MousePointer2 size={14}/> Click a face to reference it in chat</div>
                {/if}
            </div>
        {/if}
        {#if !data}
            <div class="veil">
                {#if busy === "load"}
                    {@const thumbnail = previews.get(parts[0]?.name)}
                    <div class="preparing" role="status">
                        <div class="loading-part" aria-hidden="true">
                            {#if thumbnail}<img src={thumbnail} alt="" />{:else}<Box size={52} strokeWidth={1.2}/>{/if}
                        </div>
                        Preparing simulation view…
                    </div>
                    <div class="bottom" aria-hidden="true">
                        <div class="intro skeleton">
                            <i></i><i></i>
                            {@render testSkeleton()}
                        </div>
                    </div>
                {:else}
                    <Activity size={32}/><h2>{error ? "Couldn’t load simulation" : "New simulation"}</h2>
                    <span>{error || "Describe a part and a test in chat. Results will appear here."}</span>
                    {#if error}<button class="btn" onclick={() => load()}>Try again</button>{/if}
                    <button class="btn primary" onclick={() => ask("Help me set up a simulation for ")}>Start in chat <ArrowUpRight size={14}/></button>
                {/if}
            </div>
        {/if}
    </section>

    {#if study}
        {@const runLabel = runTitle(study, label)}
        {@const analysis = types[study.type] || study.type}
        <aside aria-label="Simulation details" id="simulation-details">
            <!-- A focusable ARIA window separator supports arrow keys as well as dragging. -->
            <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
            <div class="resize" class:dragging={!!drag} role="separator" tabindex="0" aria-label="Resize simulation details"
                aria-controls="simulation-details" aria-orientation={stacked ? "horizontal" : "vertical"}
                aria-valuemin={Math.round(minimum)} aria-valuemax={Math.round(maximum)} aria-valuenow={size}
                title="Drag to resize · Double-click to reset"
                onpointerdown={e => {
                    if (e.button !== 0) return;
                    e.currentTarget.setPointerCapture(e.pointerId);
                    drag = {start:stacked ? e.clientY : e.clientX, size};
                }}
                onpointermove={e => {
                    if (drag) resize(clampSize(drag.size + drag.start - (stacked ? e.clientY : e.clientX)));
                }}
                onlostpointercapture={saveSize} onkeydown={resizeKey}
                ondblclick={() => {resize(0); saveSize();}}></div>
            <header>
                {#key label}
                    <div class="part-art" class:multiple={headerParts.length > 1} aria-hidden="true">
                        {#each headerParts as name}
                            {#if previews.get(name)}<img src={previews.get(name)} alt="" />
                            {:else}<Box size={20} />{/if}
                        {/each}
                    </div>
                {/key}
                <div class="identity">
                    <h2 title={label}>{label}</h2>
                    {#if analysis && analysis !== runLabel && !stacked}<small>{analysis}</small>{/if}
                </div>
                {#if response.history.length > 1 || (!result && response.history.length)}
                    <div class="history picker" title="View saved run">
                        <span aria-hidden="true">Runs</span>
                        {#if busy === "load"}<LoaderCircle class="spin" size={14}/>{:else}<ChevronDown size={14}/>{/if}
                        <select disabled={!!busy} aria-label="Runs" value={result?.id || ""} onchange={(e) => load({key:e.currentTarget.value})}>
                            {#if !result}<option value="">Current setup</option>{/if}
                            {#each groups as group}
                                <optgroup label={group.title}>
                                    <legend>
                                        {#each group.names as name}
                                            {#if previews.get(name)}<img src={previews.get(name)} alt="" />
                                            {:else}<Box size={18}/>{/if}
                                        {/each}
                                        {group.title}
                                    </legend>
                                    {#each group.runs as run}
                                        <option value={run.id}>
                                            <span class="run">
                                                {run.title}
                                                <small>
                                                    {#if run.type && run.type !== run.title}<Activity size={14}/>{run.type}<span aria-hidden="true">·</span>{/if}
                                                    {run.index === 0 ? "Latest" : run.index === 1 ? "Previous" : run.index + " runs ago"}
                                                </small>
                                            </span>
                                        </option>
                                    {/each}
                                </optgroup>
                            {/each}
                        </select>
                    </div>
                {/if}
                {#key runLabel}
                    <div class="run-title" title={studyName(study)}>{runLabel}</div>
                {/key}
            </header>
            {#key (result?.id || study.revision) + mode}
            <div class="content" class:setup={mode === "setup"}>
                {#if response.stale}
                    <p class="warning"><TriangleAlert size={15}/> Earlier geometry. Rerun on the current model in chat.</p>
                {/if}
                {#if field}
                    {#if verdict}
                        <div class="verdict {verdict.level}" role="status">
                            {#if verdict.progress == null}
                                <div class="badge-icon">{#if verdict.level === "bad"}<TriangleAlert size={20}/>{:else}<CircleCheck size={20}/>{/if}</div>
                            {/if}
                            <div>
                                <b>{verdict.headline}</b>
                                {#if verdict.sub}<small class="sub">{verdict.sub}</small>{/if}
                                {#if verdict.progress != null}
                                    <div class="meter" aria-hidden="true">
                                        <div class="segments">
                                            {#each Array(segmentCount) as _, i}
                                                <i class:filled={i < Math.round(verdict.progress * segmentCount)} style:--step={i}></i>
                                            {/each}
                                        </div>
                                        <span>{verdict.marker} limit</span>
                                    </div>
                                {/if}
                                <small>{verdict.detail}</small>
                                {#if printing}<small class="as-printed" class:assumed={printing.assumed}><Layers size={12}/><span>{printing.text}{#if printing.source}{" · "}<em>{printing.source}</em>{/if}</span></small>{/if}
                            </div>
                        </div>
                    {/if}
                    {#each warnings as warning}<p class="warning"><TriangleAlert size={14}/> {warning}</p>{/each}
                    <h3>Results</h3>
                    <div class="fields" role="group" aria-label="Result field" style:--index={fieldIndex}>
                        {#each rows as row,i}
                            <button class="result-row" aria-pressed={i === fieldIndex} onclick={() => fieldIndex = i}>
                                <i></i><span>{row.name}</span>
                                {#if row.value != null}<b>{fmt(row.value)} <em>{row.unit}</em></b>{/if}
                            </button>
                        {/each}
                    </div>
                    {#if moreMetrics.length}
                        <div class="additional">
                            <h3>Additional metrics</h3>
                            {#each moreMetrics as [name,value,unit]}
                                {@render metric(name, fmt(value), unit)}
                            {/each}
                        </div>
                    {/if}
                    {#if checks?.history}
                        <details class="sensitivity" class:review={!!checks.warning}>
                            <summary>
                                {#if checks.warning}<TriangleAlert size={16}/>{:else}<CircleCheck size={16}/>{/if}
                                <div>{checks.warning ? "Review mesh sensitivity" : "Within mesh tolerance"}
                                    <small>{checks.displacementChange > checks.stressChange ? "Deflection" : "Stress"} changed {fmt(Math.max(checks.stressChange,checks.displacementChange))}% · Target {checks.tolerance}%</small>
                                </div>
                                <ChevronDown size={15}/>
                            </summary>
                            <div class="inset">
                                {#if checks.warning}<p>{checks.warning}</p>{/if}
                                <div class="grid"><span>Elements</span><span>Travel · mm</span><span>Peak · MPa</span>
                                    {#each checks.history as row}
                                        <b>{row.elements.toLocaleString()}</b><b>{fmt(row.displacement)}</b><b>{fmt(row.stress)}</b>
                                    {/each}
                                </div>
                                <p>Maximum change across meshes</p>
                                {#each [["Deflection", checks.displacementChange], ["Stress", checks.stressChange]] as item}
                                    <div class="line compare" class:caution={item[1] > checks.tolerance}><span>{item[0]}</span><b>{fmt(item[1])}%</b></div>
                                {/each}
                            </div>
                        </details>
                    {:else if checks?.warning}
                        <p class="warning"><TriangleAlert size={14}/> {checks.warning}</p>
                    {:else if study.type === "Static"}
                        <small class="unchecked"><Info size={15}/> Mesh sensitivity unchecked</small>
                    {/if}
                    {#if chart}
                        <section class="chart">
                            <div class="line"><h3>{chart.title}</h3>
                                <small class="readout">{#if hoverPoint}{fmt(hoverPoint.row[1])} {chart.unit} at {fmt(hoverPoint.row[0])} {chart.xunit}{:else}Peak {fmt(chart.peak.value)} {chart.unit}{/if}</small>
                            </div>
                            <svg viewBox="0 0 240 80" width="100%" role="img" aria-label={chart.title} onpointermove={chartHover} onpointerleave={() => hoverPoint = null}>
                                <defs><linearGradient id="fill" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="#3586da" stop-opacity=".22"/><stop offset="1" stop-color="#3586da" stop-opacity="0"/></linearGradient></defs>
                                <path d="M4 8H236 M4 41H236 M4 74H236" stroke="var(--line-2)" />
                                {#if chart.zero != null}<path d="M4 {chart.zero}H236" stroke="var(--muted)" stroke-dasharray="2 3"/>{/if}
                                <path class="area" d={chart.area} fill="url(#fill)"/>
                                <polyline class="trace" pathLength="1" points={chart.points} fill="none" stroke="#3586da" stroke-linejoin="round" stroke-width="2"/>
                                <circle class="peak" cx={chart.peak.x} cy={chart.peak.y} r="3.2" fill="var(--bg)" stroke="#3586da" stroke-width="2"/>
                                {#if hoverPoint}
                                    <path d="M{hoverPoint.x} 6V76" stroke="var(--text-2)" stroke-width=".8"/>
                                    <circle cx={hoverPoint.x} cy={hoverPoint.y} r="3.6" fill="#3586da" stroke="var(--bg)" stroke-width="1.5"/>
                                {/if}
                            </svg>
                            <div class="line compare"><span>{fmt(chart.start)}</span><span>{chart.axis}</span><span>{fmt(chart.end)}</span></div>
                        </section>
                    {/if}
                    {#if checks?.minQuality != null}
                        <details>
                            <summary><SlidersHorizontal size={15}/> Solver checks <ChevronDown size={15}/></summary>
                            <div class="inset">
                                {@render metric("Mesh", study.mesh || "Balanced")}
                                {@render metric("Elements", result.elements.toLocaleString())}
                                {@render metric("Minimum quality", fmt(checks.minQuality))}
                                {@render metric("Below 0.1 minSICN", checks.poor)}
                                {#if checks.residual != null}{@render metric("Relative residual", fmt(checks.residual))}{/if}
                                {#if checks.reaction}
                                    {@render vector("Total reaction", checks.reaction, "N")}
                                    {#if checks.moment}{@render vector("Moment about origin", checks.moment, "N·mm")}{/if}
                                    {@render metric("Force imbalance", fmt(checks.forceError), "N")}
                                {/if}
                                {#if checks.peakAt}{@render vector("Stress peak", checks.peakAt, "mm")}{/if}
                                {#each checks.connectors || [] as force, i}{@render metric("Connector " + (i+1), fmt(force), "N")}{/each}
                                {#if checks.iterations}{@render metric("Newton iterations", checks.iterations)}{/if}
                                {#if checks.contactForce != null}
                                    {@render metric("Stop force", fmt(checks.contactForce), "N")}
                                    {@render metric("Penetration", fmt(checks.penetration), "mm")}
                                {/if}
                            </div>
                        </details>
                    {/if}
                    {#if other}
                        <details><summary><GitCompare size={15}/> Compare runs <ChevronDown size={15}/></summary>
                            <div class="inset">
                                <small>Comparing with {studyName(other.study)}</small>
                                <table class="comparison">
                                    <thead><tr><th>Metric</th><th>Other</th><th>Selected</th></tr></thead>
                                    <tbody>
                                        {#each Object.entries(other.metrics) as [key,val]}
                                            <tr><th scope="row">{key}</th><td>{fmt(val)}</td><td><b>{fmt(result.metrics[key])}</b></td></tr>
                                        {/each}
                                    </tbody>
                                </table>
                            </div>
                        </details>
                    {/if}
                    {#if notes.length}
                        <details><summary><Info size={15}/> Assumptions <ChevronDown size={15}/></summary>
                            <ul class="inset">{#each notes as note}<li>{note}</li>{/each}</ul>
                        </details>
                    {/if}
                {:else}
                    {#if conditions.length}
                    <section>
                        <h3>Loads &amp; supports</h3>
                        {#each conditions as c}
                            <button class="condition" class:selected={!!c.face && probe?.id === c.face} disabled={!c.face} onclick={() => {
                                const f = data.faces.find((x) => x.id === c.face);
                                if (f) probe = {id:f.id,point:f.center};
                            }}>
                                <span class="mark" class:fixture={support(c.kind)}><b>{kinds[c.kind] || c.kind}</b><small>{c.face ? "Face " + c.face : "Whole part"}{c.other ? " → " + c.other : ""}</small></span>
                                <span>{c.axes || c.axis || ""} {c.value ?? ""} {units[c.kind] || ""} {c.ambient != null ? "at "+c.ambient+" °C" : ""} {c.preload != null ? "initial "+c.preload+" N" : ""} {c.gap != null ? "gap "+c.gap+" mm" : ""}</span>
                            </button>
                        {/each}
                    </section>
                    {/if}
                    {#if study.type === "Thermal" || study.type === "Thermoelastic"}
                        <section><h3>Conductivity</h3><p>{study.conductivity ?? checks?.conductivity ?? material?.conductivity} W/(m K)</p></section>
                    {/if}
                    {#if study.bodyMaterials}
                        <section><h3>Bonded bodies</h3>
                            {#each Object.entries(study.bodyMaterials) as [id,card]}{@render metric("Body " + id, card.name || card)}{/each}
                        </section>
                    {:else if study.orthotropic}
                        <section>
                            <h3>Directional properties</h3>
                            {@render metric("E", study.orthotropic.E.join(" / "), "MPa")}
                            {@render metric("G", study.orthotropic.G.join(" / "), "MPa")}
                            {@render metric("ν", study.orthotropic.nu.join(" / "))}
                        </section>
                    {:else if material}
                        <section><h3>Material</h3>
                            <div class="line material"><Box size={16}/><b>{material.name}</b>
                                {#if result?.metrics["Mass g"]}<small>{fmt(result.metrics["Mass g"])} g</small>{/if}
                            </div>
                            {#if study.across}<p>Across-layer estimate</p>{/if}
                            {#if checks?.print}
                                {@const p = checks.print}
                                {@render metric("Infill", `${Math.round(p.infill * 100)}% ${p.pattern}`)}
                                {@render metric("Walls · skins", `${p.walls} · ${p.skins}`)}
                                {@render metric("Layer · nozzle", `${p.layer} · ${p.nozzle}`, "mm")}
                                {@render metric("Printed", upward(p.build) + (p.buildAssumed ? " (assumed)" : ""))}
                                {@render metric("Layer bond", `${short(p.interlayerMPa)} of ${short(p.alongMPa)}`, "MPa")}
                                <p>{p.calibrated ? "Coupon-calibrated filament" : printSources[p.source] ? printSources[p.source].charAt(0).toUpperCase() + printSources[p.source].slice(1) : "Assumed settings"}{p.auto ? " from the project's print profile" : ""}. Tell Panda your slicer settings to update them.</p>
                            {:else if printing}
                                <p>{printing.text}.</p>
                            {/if}
                        </section>
                    {/if}
                    <section>
                        <h3>Mesh</h3>
                        <div class="line compare"><span>{study.mesh || "Balanced"}{!["Motion","Thermal"].includes(study.type) ? study.order === 1 ? " · Linear" : " · Quadratic" : ""}</span>
                            {#if result}<b>{result.elements.toLocaleString()} elements</b>{/if}</div>
                        {#if study.refine?.length}<p>Refined faces · {study.refine.join(", ")}</p>{/if}
                        {#if checks?.history?.at(-1)?.refine?.length && study.adaptive}<p>Final refined faces · {checks.history.at(-1).refine.join(", ")}</p>{/if}
                    </section>
                    {#if parameters.length || study.bonded || study.blocks?.length || study.frequencies}
                        <section>
                            <h3>Study inputs</h3>
                            {#each parameters as [key, title]}{@render metric(title, study[key])}{/each}
                            {#if study.bonded}{@render metric("Shared faces bonded", data?.bodies?.length, "bodies")}{/if}
                            {#each study.blocks || [] as block,i}
                                {@render metric("Block " + (i+1), block.cycles + " cycles at " + block.scale + "× · mean " + (block.mean || 0), "MPa")}
                            {/each}
                            {#if study.frequencies}
                                {@render metric(study.frequencies.length + " samples", study.frequencies[0] + " to " + study.frequencies.at(-1), "Hz")}
                            {/if}
                        </section>
                    {/if}
                    {#if study.description}<section><h3>Description</h3><p>{study.description}</p></section>{/if}
                {/if}
            </div>
            {/key}
            <footer>
                {#if error}<p class="error" role="alert">{error}</p>{/if}
                {#if result}
                    <button class="btn primary" disabled={!!busy} onclick={exportReport}><Download size={15}/> {busy === "report" ? "Exporting…" : "Export report"}</button>
                {:else}
                    <button class="btn primary" onclick={() => ask("run this setup and explain the results.")}>Review in chat <ArrowUpRight size={15}/></button>
                {/if}
            </footer>
        </aside>
    {/if}
</div>

<style>
    .simulation { display:flex; height:100%; min-height:0; container-type:inline-size; font-size:13px; }
    .stage { flex:1; position:relative; min-width:0; background:var(--viewer-bg); overflow:hidden; }
    .canvas, .veil { position:absolute; inset:0; }
    .canvas :global(canvas) { display:block; width:100%; height:100%; }
    .top, .bottom { position:absolute; left:16px; right:16px; pointer-events:none; display:flex; gap:10px; align-items:flex-start; justify-content:space-between; }
    .top { top:16px; }
    .top > *, .bottom > * { pointer-events:auto; }
    .group, .line, .probe, .badge { display:flex; align-items:center; gap:8px; }
    .group { flex-wrap:wrap; }
    .line { justify-content:space-between; }
    .bottom { bottom:20px; flex-direction:column; align-items:center; }
    .bottom small { text-align:center; }
    .probe, .badge, .legend, .top .icon, .group :global(.segmented) {
        padding:9px 13px; background:var(--raised); backdrop-filter:blur(14px); border:1px solid var(--line);
        border-radius:20px; font-size:12px; font-weight:540; box-shadow:var(--shadow-sm);
    }
    .top .group { min-width:0; }
    .badge {
        min-width:0; max-width:min(260px, 100%); height:36px; padding:0 11px;
        font-size:13.5px; font-weight:630;
    }
    .badge > img { width:28px; height:26px; object-fit:contain; flex:none; }
    .badge > span { white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
    .badge > :global(svg) { flex:none; }
    .badge.picker:hover, .badge.picker:has(:open) { background:var(--surface); border-color:var(--line-2); }
    .group :global(.segmented) { padding:3px; }
    .icon { display:grid; place-items:center; width:36px; height:36px; border:1px solid var(--line-2); border-radius:50%; flex:none; }
    .top .icon { padding:0; }
    .top .icon.on { background:var(--accent); color:var(--on-accent); }
    .legend { width:min(330px,100%); border-radius:14px; padding:13px 16px; }
    .legend .smoothed { margin:7px 0 0; font-size:11.5px; line-height:1.35; color:var(--muted); }
    .ramp { height:9px; border-radius:10px; margin:9px 0 6px; }
    .nums { font:11px var(--mono); }
    .veil { display:flex; align-items:center; justify-content:center; flex-direction:column; gap:13px; background:var(--scrim); text-align:center; padding:20px; }
    .veil span { max-width:340px; color:var(--text-2); }
    aside {
        position:relative; width:var(--size); flex:none; display:flex; flex-direction:column;
        border-left:1px solid var(--line); background:var(--bg); animation:enter .32s var(--ease);
    }
    .resize {
        position:absolute; z-index:2; left:-6px; top:0; width:12px; height:100%;
        display:grid; place-items:center; cursor:col-resize; touch-action:none; user-select:none;
    }
    .resize::before { content:""; width:4px; height:38px; border-radius:9px; background:var(--line-2); transition:background .18s; }
    .resize:is(:hover, :focus-visible, .dragging)::before { background:var(--text-2); }
    h2,h3,p { margin:0; }
    h2 { font-size:18px; letter-spacing:-.55px; font-weight:660; }
    h3 { font-size:13px; font-weight:630; margin-bottom:11px; }
    footer { padding:18px 20px; flex:none; }
    header {
        display:grid; grid-template-columns:auto minmax(0,1fr) auto; align-items:center;
        gap:11px 10px; flex:none; padding:16px; border-bottom:1px solid var(--line);
    }
    .part-art {
        display:grid; place-items:center; width:46px; height:46px;
        color:var(--muted); animation:enter .25s var(--ease);
    }
    .part-art.multiple { grid-template-columns:repeat(2,1fr); grid-auto-rows:minmax(0,1fr); gap:2px; }
    .part-art img {
        width:100%; height:100%; min-width:0; min-height:0; object-fit:contain;
        filter:drop-shadow(0 2px 2px rgb(0 0 0 / .12));
    }
    .identity h2 {
        line-height:1.25; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
    }
    .identity small { margin-top:3px; font-weight:510; }
    .run-title {
        grid-column:1 / -1; display:-webkit-box; -webkit-box-orient:vertical; -webkit-line-clamp:3;
        overflow:hidden; overflow-wrap:anywhere; text-wrap:balance; font-size:15px; font-weight:610;
        letter-spacing:-.2px; line-height:1.35; animation:enter .22s var(--ease);
    }
    .section { display:flex; align-items:center; gap:2px; padding:4px 10px 4px 4px; border-radius:99px; background:var(--surface); border:1px solid var(--line); box-shadow:var(--shadow-sm); animation:pop .22s var(--ease); }
    .section button { width:26px; height:26px; border-radius:50%; font-size:11.5px; font-weight:600; color:var(--text-2); transition:background .2s, color .2s; }
    .section button:hover { background:var(--bg-2); }
    .section button[aria-pressed=true] { background:var(--text); color:var(--bg); }
    .section input { width:96px; margin-left:6px; accent-color:var(--text); }
    @keyframes pop { from { opacity:0; transform:translateX(-6px) scale(.96); } }
    .trace { stroke-dasharray:1; stroke-dashoffset:1; animation:draw .9s var(--ease) .1s forwards; }
    .chart svg { touch-action:none; cursor:crosshair; overflow:visible; }
    .chart h3 { margin-bottom:8px; }
    .chart .readout { font-variant-numeric:tabular-nums; margin-bottom:8px; }
    .area, .peak { opacity:0; animation:fade .5s var(--ease) .7s forwards; }
    @keyframes fade { to { opacity:1; } }
    .verdict { display:flex; gap:13px; align-items:center; padding:13px 14px; border-radius:16px; background:var(--bg-1); border:1px solid var(--line); animation:enter .32s var(--ease); }
    .verdict b { display:block; font-size:14.5px; font-weight:660; letter-spacing:-.3px; line-height:1.3; }
    .verdict .sub { font-weight:560; margin-top:1px; }
    .verdict small { font-size:11.5px; line-height:1.45; margin-top:2px; }
    .verdict .as-printed { display:flex; gap:6px; align-items:flex-start; margin-top:7px; padding-top:7px; border-top:1px solid color-mix(in srgb, var(--status) 18%, transparent); color:var(--text-2); }
    .verdict .as-printed :global(svg) { flex:none; margin-top:2px; }
    .verdict .as-printed em { font-style:normal; color:var(--muted); }
    .verdict .as-printed.assumed em { color:var(--status); font-weight:560; }
    .verdict.good { background:var(--ok-bg); --status:var(--ok); }
    .verdict.fair { background:var(--warn-bg); --status:var(--warn); }
    .verdict.bad { background:var(--bad-bg); --status:var(--bad); }
    .verdict .sub, .badge-icon { color:var(--status); }
    .verdict > div:last-child { flex:1; min-width:0; }
    .meter { margin:12px 0 6px; text-align:center; }
    .segments { display:flex; gap:3px; }
    .segments i { flex:1; height:13px; border-radius:3px; background:color-mix(in srgb, var(--status) 17%, transparent); }
    .segments .filled { background:var(--status); animation:fill-segment .24s var(--ease) calc(var(--step) * 18ms) backwards; }
    @keyframes fill-segment { from { opacity:.17; transform:scaleY(.65); } }
    .meter span { display:block; font-size:10.5px; font-weight:560; color:var(--text-2); }
    .meter span::before { content:""; display:block; width:1px; height:5px; background:currentColor; margin:3px auto 1px; }
    .badge-icon { display:grid; place-items:center; width:40px; height:40px; border-radius:50%; background:var(--surface); flex:none; }
    .stage :global(.sim-overlay) { position:absolute; inset:0; pointer-events:none; overflow:hidden; }
    .stage :global(.sim-pin) { position:absolute; left:0; top:0; transition:opacity .2s; }
    .stage :global(.sim-pin i) { position:absolute; left:-5px; top:-5px; width:10px; height:10px; border-radius:50%; background:#cc3545; border:2px solid #fff; box-shadow:0 1px 4px rgba(0,0,0,.35); }
    .stage :global(.sim-pin span) { position:absolute; left:0; bottom:13px; transform:translateX(-50%); white-space:nowrap; padding:5px 9px; border-radius:10px; font-size:11.5px; font-weight:560; color:var(--text-2);
        background:var(--raised); backdrop-filter:blur(14px); border:1px solid var(--line); box-shadow:var(--shadow-sm); animation:pop .3s var(--ease); }
    .stage :global(.sim-pin span::after) { content:""; position:absolute; left:50%; bottom:-8px; height:7px; border-left:1.5px solid var(--text-2); opacity:.6; }
    .stage :global(.sim-pin b) { color:var(--text); font-weight:650; font-variant-numeric:tabular-nums; }
    .stage :global(.sim-pin.hidden i) { opacity:.35; background:transparent; border-color:#cc3545; }
    .stage :global(.sim-tip) { position:absolute; left:0; top:0; padding:5px 9px; border-radius:9px; font:600 11.5px var(--mono); color:var(--bg); background:var(--text); opacity:0; transition:opacity .15s; box-shadow:var(--shadow-sm); white-space:nowrap; }
    .stage :global(.sim-tip.on) { opacity:.94; }
    @keyframes draw { to { stroke-dashoffset:0; } }
    .history { background:var(--bg-1); border:1px solid var(--line); border-radius:99px; display:flex; gap:6px; align-items:center; }
    .history { padding:7px 9px 7px 12px; }
    .picker { position:relative; transition:background .2s, border-color .2s; }
    .history > span { font-size:13px; line-height:18px; font-weight:620; }
    .picker:has(:focus-visible) { outline:2px solid var(--text); }
    .picker select { cursor:pointer; opacity:0; position:absolute; inset:0; width:100%; appearance:base-select; }
    .picker select::picker(select) {
        appearance:base-select;
        inset:auto; top:anchor(bottom); right:anchor(right); margin-top:8px;
        width:min(380px, 90vw); max-height:min(550px, 64vh); padding:8px; overflow:auto;
        color:var(--text); background:var(--surface); border:1px solid var(--line-2);
        border-radius:16px; box-shadow:var(--shadow-lg); font:500 13px var(--sans);
    }
    .badge select::picker(select) {
        left:anchor(left); right:auto; width:min(320px, 90vw);
    }
    .badge option::checkmark { order:1; margin-left:auto; }
    .badge option img { width:44px; height:38px; object-fit:contain; flex:none; }
    .badge option small { font-variant-numeric:tabular-nums; }
    .picker select:open::picker(select) { animation:enter .2s var(--ease); }
    .history optgroup { padding:0; font:inherit; }
    .history optgroup + optgroup { border-top:1px solid var(--line); margin-top:8px; padding-top:4px; }
    .history legend {
        display:flex; align-items:center; flex-wrap:wrap; gap:12px; padding:8px 12px 10px;
        font-size:16px; font-weight:720; letter-spacing:-.3px; overflow-wrap:anywhere;
    }
    .history img { width:46px; height:40px; object-fit:contain; }
    .picker option {
        display:flex; align-items:center; gap:12px; padding:12px 14px; border-radius:13px;
        white-space:normal; overflow-wrap:anywhere; font:640 15px/1.35 var(--sans);
        transition:background .16s, box-shadow .16s;
    }
    .picker option::checkmark {
        content:""; width:16px; height:16px; flex:none; visibility:visible;
        border:1.5px solid var(--line-2); border-radius:50%;
    }
    .picker option:checked::checkmark {
        border-color:var(--accent); background:var(--accent); box-shadow:inset 0 0 0 3px var(--surface);
    }
    .picker .run { min-width:0; }
    .picker option small {
        display:flex; align-items:center; gap:6px; flex-wrap:wrap; color:var(--text-2);
        margin-top:5px; font-size:12.5px; font-weight:530;
    }
    .picker option:checked { background:var(--accent-bg); box-shadow:inset 0 0 0 1px var(--line-2); }
    .picker option:hover, .picker option:focus-visible { background:var(--bg-2); }
    .picker > :global(svg:last-of-type) { transition:transform .25s var(--ease); }
    .picker:has(:open) > :global(svg:last-of-type) { transform:rotate(180deg); }
    .content { flex:1; min-height:0; overflow:auto; padding:16px; animation:slide-in .3s var(--ease); overflow-wrap:anywhere; }
    .content.setup { --offset:-12px; }
    @keyframes slide-in { from { opacity:0; transform:translateX(var(--offset, 12px)); } }
    .legend { animation:enter .24s var(--ease); }
    .content > * + * { margin-top:10px; }
    .content > h3 { margin:15px 3px 7px; }
    .content > h3:first-child { margin-top:0; }
    .content section, .additional, details, .unchecked {
        border:1px solid var(--line); border-radius:16px; background:var(--surface);
        padding:13px; box-shadow:var(--shadow-sm);
    }
    .content section h3, .additional h3 { margin-bottom:6px; }
    .unchecked, .warning { display:flex; gap:9px; align-items:flex-start; }
    .unchecked :global(svg), .warning :global(svg) { flex:none; margin-top:2px; }
    .vector, .comparison { font-size:12px; color:var(--text-2); font-variant-numeric:tabular-nums; margin-top:8px; }
    .axes { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); }
    .axes { text-align:center; margin:6px 0 8px; gap:4px; }
    .axes div { padding:5px 2px; background:var(--bg-1); border-radius:9px; }
    .axes small { font-size:10px; }
    .comparison { width:100%; table-layout:fixed; border-collapse:collapse; text-align:right; }
    .comparison th, .comparison td { padding:6px 0 6px 5px; font-weight:450; }
    .comparison th:first-child { width:44%; text-align:left; padding-left:0; }
    .comparison thead th { font-size:11px; font-weight:600; }
    .comparison tr { border-bottom:1px solid var(--line); }
    .comparison tbody tr:last-child { border-bottom:0; }
    .axes b, .comparison b, .compare:not(.caution) b { color:var(--text); }
    .compare b { text-align:right; }
    .compare + .compare, li + li { border-top:1px solid var(--line); }
    ul.inset { margin:0; list-style:none; }
    li { padding:9px 0; font-size:12px; line-height:1.55; color:var(--text-2); }
    li:last-child { padding-bottom:0; }
    small, p { display:block; font-size:12px; line-height:1.5; color:var(--text-2); font-weight:450; }
    p { margin-top:8px; overflow-wrap:anywhere; }
    .fields { position:relative; background:var(--bg-1); border-radius:19px; padding:5px; --row:46px; }
    .fields::before {
        content:""; position:absolute; top:5px; left:5px; right:5px; height:var(--row);
        transform:translateY(calc(var(--index) * var(--row))); transition:transform .27s var(--ease);
        background:var(--surface); border:1px solid var(--line); box-shadow:var(--shadow-sm);
        border-radius:15px; box-sizing:border-box;
    }
    .result-row,.material { display:flex; gap:9px; align-items:center; }
    .result-row { width:100%; height:var(--row); position:relative; padding:0 11px; text-align:left; color:var(--text-2); font-size:12.5px; font-weight:530; transition:color .2s; }
    .result-row span { flex:1; min-width:0; overflow-wrap:anywhere; }
    .result-row b { font-size:14px; letter-spacing:-.35px; font-weight:630; font-variant-numeric:tabular-nums; }
    .result-row em { font-size:11px; color:var(--text-2); font-style:normal; font-weight:500; }
    .result-row i { flex:none; height:13px; width:13px; border-radius:50%; border:1.5px solid var(--line-2); transition:border .2s var(--ease); }
    .result-row:hover i { border-color:var(--muted); }
    .result-row[aria-pressed=true] i { border:4px solid var(--text); }
    .result-row[aria-pressed=true], .result-row:hover { color:var(--text); }
    .result-row[aria-pressed=true] { font-weight:640; }
    .playback { margin-top:11px; padding-top:10px; border-top:1px solid var(--line-2); }
    .playback span { color:var(--text-2); font-variant-numeric:tabular-nums; }
    .transport { gap:12px; }
    .line + .transport { margin-top:8px; }
    .transport button { display:grid; place-items:center; width:30px; height:30px; border-radius:50%; transition:background .2s, transform .18s; }
    .transport button:active { transform:scale(.92); }
    .play { background:var(--accent); color:var(--on-accent); }
    .play:hover { background:var(--accent-hover); }
    .reset { color:var(--text-2); }
    .reset:hover, .history:hover { background:var(--bg-2); }
    .transport input { flex:1; min-width:0; appearance:none; background:transparent; height:26px; cursor:grab; margin:0; }
    .transport input:active { cursor:grabbing; }
    .transport input::-webkit-slider-runnable-track {
        height:5px; border-radius:5px;
        background:linear-gradient(to right, var(--text) var(--played), var(--bg-3) var(--played));
    }
    .transport input::-webkit-slider-thumb {
        appearance:none; width:15px; height:15px; margin-top:-5px; border-radius:50%;
        background:var(--text); border:2px solid var(--surface); box-shadow:var(--shadow-sm);
    }
    .content details { padding:0; interpolate-size:allow-keywords; transition:border-color .2s, background .2s; }
    details:hover, details[open] { border-color:var(--line-2); }
    details:not([open]):hover { background:var(--bg-1); }
    details::details-content { height:0; opacity:0; overflow:clip; transition:height .27s var(--ease),opacity .22s,content-visibility .27s allow-discrete; }
    details[open]::details-content { height:auto; opacity:1; }
    summary { padding:14px 13px; border-radius:16px; display:flex; align-items:center; font-size:13px; gap:9px; font-weight:590; cursor:pointer; list-style:none; }
    summary :global(svg) { flex:none; }
    summary :global(svg:last-child) { margin-left:auto; transition:transform .25s var(--ease); color:var(--muted); }
    details[open] summary :global(svg:last-child) { transform:rotate(180deg); }
    details.sensitivity.review { background:var(--warn-bg); color:color-mix(in srgb,var(--warn) 78%,var(--text)); }
    .sensitivity:not(.review) summary :global(svg:first-child) { color:var(--ok); }
    .sensitivity small { margin-top:3px; font-size:11.5px; }
    .inset { color:var(--text); padding:0 13px 13px; }
    .material { justify-content:flex-start; padding:4px 0; }
    .material small { margin-left:auto; }
    .condition { display:flex; align-items:center; justify-content:space-between; gap:10px; width:100%; margin:7px 0; padding:12px 14px; font-size:12px; background:var(--bg-1); border-radius:15px; text-align:right; transition:background .2s,box-shadow .2s; }
    .condition.selected { box-shadow:inset 0 0 0 1.5px var(--text); }
    .mark { position:relative; padding-left:19px; text-align:left; }
    .mark b,.material b { font-size:13px; font-weight:590; }
    .mark::before { content:""; position:absolute; left:0; top:4px; width:9px; height:9px; border-radius:50%; background:#f38b38; }
    .mark.fixture::before { background:#1baf83; }
    @keyframes enter { from {opacity:0; transform:translateY(6px)} to {opacity:1; transform:translateY(0)} }
    @media (prefers-reduced-motion:reduce) {
        aside, .content, .legend, .section, .verdict, .segments .filled, .stage :global(.sim-pin span) { animation:none; }
        .picker select:open::picker(select) { animation:none; }
        .trace { animation:none; stroke-dashoffset:0; }
        .area, .peak { animation:none; opacity:1; }
        aside *, aside *::before, aside *::after, details::details-content, summary :global(svg:last-child) { transition:none; }
    }
    .veil:has(.preparing) { padding:16px 16px 20px; overflow:auto; }
    .veil .bottom { position:static; width:100%; }
    .preparing {
        display:grid; justify-items:center; gap:18px; margin:auto;
        color:var(--text-2); font-weight:570;
    }
    .loading-part {
        display:grid; place-items:center; position:relative; width:clamp(76px, 14vh, 120px); aspect-ratio:1;
        background:var(--surface); border:1px solid var(--line); border-radius:50%; box-shadow:var(--shadow);
    }
    .loading-part::after {
        content:""; position:absolute; inset:-6px; border:2px solid transparent;
        border-top-color:var(--text-2); border-radius:50%; animation:spin 1.35s linear infinite;
    }
    .loading-part img { width:68%; aspect-ratio:1; object-fit:contain; animation:breathe 2s ease-in-out infinite; }
    @keyframes breathe { 50% { transform:translateY(-3px); } }
    .intro {
        width:min(590px, 100%); text-align:center; padding:18px; background:var(--raised);
        backdrop-filter:blur(16px); border:1px solid var(--line); border-radius:20px; box-shadow:var(--shadow);
    }
    .intro.waiting { width:auto; }
    .intro h2, .probe button { display:flex; align-items:center; justify-content:center; gap:7px; }
    .intro p { margin-top:4px; font-size:13px; text-wrap:balance; }
    .tests { display:grid; gap:7px; margin-top:15px; }
    .tests button, .placeholder {
        display:flex; align-items:center; justify-content:space-between; gap:12px;
        min-height:44px; padding:10px 14px; border-radius:12px; border:1px solid var(--line-2);
    }
    .placeholder {
        background:var(--bg-1); border-color:var(--line);
    }
    .skeleton > i, .placeholder > * {
        display:block; border-radius:8px; background:linear-gradient(105deg,var(--bg-3) 35%,var(--bg-2) 50%,var(--bg-3) 65%);
        background-size:250% 100%; animation:shimmer 1.6s linear infinite;
    }
    .skeleton > i { width:42%; height:18px; margin:4px auto 10px; }
    .skeleton > i + i { width:60%; height:12px; margin-bottom:7px; }
    .placeholder i { width:18px; height:18px; border-radius:6px; }
    .placeholder span { height:11px; }
    @keyframes shimmer { from { background-position:100% 0; } to { background-position:0 0; } }
    .tests button {
        background:var(--surface); box-shadow:var(--shadow-sm); font-size:14px; font-weight:570; text-align:left;
        line-height:1.4; overflow-wrap:anywhere; animation:enter .26s var(--ease) var(--delay) backwards;
        transition:background .16s, border-color .16s, transform .16s var(--ease);
    }
    .tests button :global(svg) { flex:none; color:var(--text-2); }
    .tests button:hover { background:var(--bg-2); border-color:var(--muted); transform:translateY(-1px); }
    .tests button:active { transform:scale(.99); }
    .condition:hover { background:var(--bg-3); }
    @container (max-width: 555px) {
        .intro { padding:13px; }
        .tests { margin-top:12px; gap:6px; }
        .tests button, .placeholder { padding:9px 11px; font-size:13px; }
    }
    @media (prefers-reduced-motion: reduce) {
        .loading-part::after, .loading-part img, .skeleton > i, .placeholder > *, .tests button { animation:none; }
    }
    .warning { color:var(--warn); background:var(--warn-bg); padding:12px; border-radius:15px; }
    .grid { margin:14px 0; display:grid; grid-template-columns:repeat(3,1fr); gap:9px; font-size:11px; text-align:right; }
    .grid > :nth-child(3n+1) { text-align:left; }
    .grid b { font:550 11.5px var(--mono); }
    .grid span { color:var(--text-2); }
    .compare { font-size:12px; padding:5px 0; color:var(--text-2); }
    .compare b { font-size:12px; font-weight:600; font-variant-numeric:tabular-nums; }
    .compare em { font-style:normal; font-weight:500; color:var(--text-2); font-size:11px; }
    .compare.caution { color:var(--warn); }
    footer { border-top:1px solid var(--line); }
    footer .btn { width:100%; justify-content:center; }
    footer p { margin:0 0 10px; overflow-wrap:anywhere; max-height:95px; overflow:auto; }
    .error { color:var(--bad); }
    @container (max-width: 620px) {
        .stage:has(+ aside) { position:absolute; top:0; width:100%; height:calc(100% - var(--size)); }
        aside { width:100%; height:var(--size); margin-top:auto; border-left:0; border-top:1px solid var(--line); }
        .resize { top:-6px; left:0; width:100%; height:12px; cursor:row-resize; }
        .resize::before { width:38px; height:4px; }
        .playback { margin-top:5px; padding-top:5px; }
        .line + .transport { margin-top:3px; }
        header,footer { padding:9px 14px; }
        .content { padding:12px 14px; }
        .fields { --row:38px; }

        header { row-gap:2px; }
        .part-art { grid-row:1 / 3; }
        .identity h2 { font-size:16px; }
        .run-title { grid-column:2; font-size:13px; font-weight:510; color:var(--text-2); -webkit-line-clamp:2; }
        .history { grid-column:3; grid-row:1 / 3; }
        h3 { margin-bottom:7px; }
        .top { top:7px; left:7px; right:7px; }
        .bottom { bottom:8px; gap:4px; }
        .bottom small { display:none; }
        .legend { padding:6px 12px; }
        .ramp { margin:3px 0; }
    }
</style>
