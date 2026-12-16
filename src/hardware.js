// Shared by the live BOM, saved builds and the Hardware tab.
export function hardwareRows(entries) {
    const rows = new Map();
    for (const item of Array.isArray(entries) ? entries : []) {
        if (typeof item?.name !== "string" || !item.name.trim()) continue;
        const qty = Number(item.qty ?? 1);
        if (!Number.isSafeInteger(qty) || qty < 1) continue;
        const name = item.name.trim();
        const spec = String(item.spec || "").trim() || null;
        const id = typeof item.catalog_id === "string" ? item.catalog_id : null;
        const family = id?.split(".").slice(0, 2).join(".");
        const key = JSON.stringify([id || name, spec]);
        const row = rows.get(key) || { key, name, spec, family, catalog_id: id, qty: 0, note: null, parts: [], points: [], dimensions: {} };
        row.qty += qty;
        if (item.note && row.note !== item.note) row.note = [row.note, String(item.note)].filter(Boolean).join(" · ");
        for (const part of Array.isArray(item.parts) ? item.parts : [])
            if (typeof part === "string" && !row.parts.includes(part)) row.parts.push(part);
        for (const point of Array.isArray(item.points) ? item.points : [])
            if (Array.isArray(point) && point.length === 3 && point.every(Number.isFinite)) row.points.push(point);
        for (const [k, v] of Object.entries(item.dimensions || {})) if (Number.isFinite(v) && v > 0 && v <= 100000) row.dimensions[k] = v;
        rows.set(key, row);
    }
    return [...rows.values()];
}
