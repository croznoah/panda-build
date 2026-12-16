// What the History tab says about each saved version: Panda's own summary of
// the turn and the simulation run with it. Everything here is pure so it can be tested alone.

/** The first sentence of Panda's reply, as a short headline. */
export function summarize(text) {
    let s = String(text || "")
        .replace(/```[\s\S]*?```/g, " ")
        .split(/\n\s*\n/)
        .map((p) => p.trim())
        .find((p) => p && !/^#{1,6}\s/.test(p) && !/^(?:[-*+]\s|\d+\.\s|[>|])/.test(p));
    if (!s) return "";
    s = s
        .replace(/!?\[([^\]]*)\]\([^)]*\)/g, "$1")
        .replace(/`/g, "")
        .replace(/(\*\*|__|~~)(.+?)\1/g, "$2")
        // Single * or _ only where they wrap words, so clamp_body and M6*1 keep theirs.
        .replace(/(^|[^\w*])([*_])(?=\S)(.+?)(?<=\S)\2(?![\w*])/g, "$1$3")
        .replace(/\s+/g, " ")
        .trim();
    // Up to the first sentence end (not a decimal point like "2.5"), or a colon that opens a list.
    const end = s.search(/[.!?](?=\s|$)|:(?=\s|$)/);
    if (end > 20) s = s.slice(0, end + (s[end] === ":" ? 0 : 1));
    s = s.replace(/[:;,]$/, "");
    // "I have upgraded the threads" reads better as "Upgraded the threads".
    s = s.replace(/^(?:I(?:'ve| have)|I)\s+([a-z])/, (_, c) => c.toUpperCase());
    return s.length > 180 ? s.slice(0, 177).replace(/\s+\S*$/, "") + "…" : s;
}

/**
 * The turns in a chat's timeline: the user's message, the reply that ended
 * the turn and when it was sent. Steering messages belong to the turn they
 * were sent in.
 */
export function turnsOf(timeline) {
    const turns = [];
    let open = null;
    for (const item of timeline || []) {
        if (item.kind === "user" && !item.steer) {
            open = { userId: item.id, text: String(item.text || ""), time: item.time || 0, reply: "" };
            turns.push(open);
        } else if (open && item.kind === "assistant" && item.text && !item.progress) {
            open.reply = item.text;
        } else if (item.kind === "turn") {
            open = null;
        }
    }
    return turns;
}

/** Older versions were saved with only a label: tell restores and copies from turns. */
export function kindOf(version) {
    if (version.kind) return version.kind;
    const label = String(version.label || "");
    if (label === "Before restoring an earlier version") return "before-restore";
    if (/^Restored version from /.test(label)) return "restore";
    if (/^Copied from /.test(label)) return "copy";
    if (label === "Current design") return "initial";
    return "turn";
}

const short = (v) => (Math.abs(v) >= 100 ? v.toFixed(0) : Math.abs(v) >= 10 ? v.toFixed(1) : v.toPrecision(2).replace(/\.?0+$/, ""));

/**
 * A one-line verdict for the simulation saved with a version, judged like
 * the Simulation tab judges it.
 */
export function simVerdict(summary) {
    if (!summary?.study) return null;
    const { study, metrics: m = {}, checks = {} } = summary;
    const base = { id: summary.id || null, type: study.type || "Study", title: study.title || "", part: study.part || "" };
    if (study.type === "PrintWarp" && m["Bottom warp mm"] != null) {
        const w = m["Bottom warp mm"];
        const level = w < 0.1 ? "good" : w < 0.3 ? "fair" : "bad";
        return { ...base, level, text: { good: "Should print flat", fair: "Slight corner lift", bad: "Likely to warp" }[level] + ` · ${short(w)} mm` };
    }
    if (study.type === "Airflow" && m["Margin to service limit °C"] != null) {
        const margin = m["Margin to service limit °C"];
        const level = margin >= 10 ? "good" : margin >= 0 ? "fair" : "bad";
        return { ...base, level, text: `${level === "bad" ? "Too hot" : "Runs cool enough"} · peak ${short(m["Peak °C"] ?? 0)} °C` };
    }
    const away = m["Ratio away from supports"];
    const key = [
        away != null && (checks.singularAtSupport || away > 1.02 * (m["Min strength ratio"] ?? Infinity)) && "Ratio away from supports",
        m["Snap strain ratio"] != null && "Snap strain ratio",
        m["Strain ratio"] != null && "Strain ratio",
        m["Min strength ratio"] != null && "Min strength ratio",
        m["Buckling factor"] != null && "Buckling factor",
    ].find(Boolean);
    if (!key) return { ...base, level: null, text: "Results saved" };
    const r = Number(m[key]);
    const level = r >= 1.5 ? "good" : r >= 0.97 ? "fair" : "bad";
    const text = level === "bad" ? `Likely to fail · ${short(r)}×` : r < 1 ? `At the limit · ${short(r)}×` : `Holds · ${short(r)}× margin`;
    return { ...base, level, text };
}
