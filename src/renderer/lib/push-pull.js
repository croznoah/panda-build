// STL coordinates are in the part's assembled frame, before motion/explode poses.
// A plane key lets a second grab anywhere on the plane reuse an explicit search.
export function planeKey(hit, movement = 0) {
    const n = hit.normal;
    const offset = n.reduce((v, x, i) => v + x * hit.local[i], 0);
    return JSON.stringify([hit.part, ...n.map((v) => Math.round(v * 1e5)), Math.round((offset + movement) * 1e4)]);
}

export function facePlane(hit, box) {
    const n = hit.normal;
    const key = planeKey(hit);
    const i = n.findIndex((v) => Math.abs(v) > 0.99999999);
    if (i < 0 || !box) return { key };
    const axis = "xyz"[i];
    const min = box.min[axis], max = box.max[axis];
    const end = n[i] > 0 ? max : min;
    if (Math.abs(hit.local[i] - end) > 0.001) return { key };
    return { key, side: (n[i] > 0 ? "+" : "-") + axis, min, max };
}

export function usableLinks(links, info) {
    if (!Array.isArray(links)) return [];
    return links.filter((c) => Number.isFinite(c?.rate) && Math.abs(c.rate) >= 1e-6 &&
        info?.params?.some((p) => p.name === c.name && p.editable && p.unit === "mm"))
        .sort((a, b) => Math.abs(b.rate) - Math.abs(a.rate));
}

export function faceLinks(part, face, info) {
    if (!face.side || part.reference) return [];
    const declared = part.info?.face_params?.[face.side];
    if (Array.isArray(declared)) return usableLinks([{ name: declared[0], rate: declared[1] }], info);
    // Range endpoints alone cannot prove linearity. Check both predicted
    // planes against the current mesh, a third independent sample.
    const links = info?.faceLinks?.[part.name]?.[face.side];
    return usableLinks(links, info).filter(({ expected }) => Array.isArray(expected) &&
        Math.abs(expected[0] - face.min) < 0.001 && Math.abs(expected[1] - face.max) < 0.001);
}

export function dragTarget(drag, info) {
    const c = drag.candidates[drag.pick];
    const p = info?.params?.find((q) => q.name === c?.name);
    if (!p) return null;
    const grid = p.integer ? 1 : drag.fine ? 0.01 : Math.abs(p.value) >= 10 ? 0.5 : 0.1;
    // Snap the displacement, not the absolute value. A click on a 12.34 mm
    // feature must never round it to 12.5 or start a rebuild.
    const delta = Math.round(drag.mm / c.rate / grid) * grid;
    const raw = +(p.value + delta).toFixed(6);
    const min = p.min ?? -Infinity, max = p.max ?? Infinity;
    const value = delta === 0 ? p.value : Math.min(p.integer ? Math.floor(max) : max, Math.max(p.integer ? Math.ceil(min) : min, raw));
    const safe = info.sweep?.params?.[p.name]?.safe;
    return { p, value, mm: (value - p.value) * c.rate, limited: value !== raw,
        risky: !!safe && (value < safe[0] || value > safe[1]) };
}
