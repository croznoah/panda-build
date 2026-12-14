// The name a part is shown under: the label the model gave it, or its file
// name made readable ("main_bracket" -> "Main bracket").
export function partLabel(part) {
    const label = part.info?.label?.trim();
    if (label) return label;
    let words = String(part.name || "")
        .replace(/([a-z])([A-Z])/g, "$1 $2")
        .split(/[\s_\-.]+/)
        .filter(Boolean);
    // A reference part is already tagged as one, so drop "ref" from its name.
    if (part.reference && words.length > 1) words = words.filter((w) => !/^ref(erence)?$/i.test(w));
    const text = words.join(" ").toLowerCase();
    return text ? text[0].toUpperCase() + text.slice(1) : part.name;
}
