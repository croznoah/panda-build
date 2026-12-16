// A design's requirement checks (out/requirements.json), summed up for the build card.

/** How many checks pass, and the ones that do not; null when there are none. */
export function checkSummary(list) {
    if (!Array.isArray(list) || !list.length) return null;
    const failing = list.filter((c) => !c.passed).map(({ name, value, op, target, unit }) => ({ name, value, op, target, unit }));
    return { passed: list.length - failing.length, total: list.length, failing };
}

const fmt = (v) => (typeof v === "number" ? +v.toFixed(2) : v);

/** Hover text listing what is not met yet. Builds saved before failing checks were kept have no list. */
export function checkTip(summary) {
    if (!summary) return "";
    if (summary.passed === summary.total) return "Every requirement check passes";
    if (!summary.failing) return `${summary.total - summary.passed} not met yet`;
    return "Not met yet:\n" + summary.failing.map((c) => `• ${c.name}: ${fmt(c.value)} ${c.op} ${fmt(c.target)}${c.unit ? " " + c.unit : ""}`).join("\n");
}
