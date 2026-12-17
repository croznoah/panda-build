// Loader for mesh.wasm (native/mesh): parses binary STLs and computes flat
// normals, outline edges and a raycast tree, matching three.js bit for bit.
// Each batch gets a fresh instance of the compiled module, so the memory the
// largest part needed is released once the batch's arrays are copied out.

// The threshold EdgesGeometry(geometry, 28) compares face normals against,
// computed with the same Math.cos the viewer used before.
export const EDGE_DOT = Math.cos((Math.PI / 180) * 28);

/** Compiles mesh.wasm from bytes, a Response or a URL. */
export async function compileMeshWasm(source) {
    if (source instanceof URL || typeof source === "string") source = await fetch(source);
    if (typeof Response !== "undefined" && source instanceof Response) {
        try {
            return await WebAssembly.compileStreaming(source.clone());
        } catch {
            source = await source.arrayBuffer();
        }
    }
    return WebAssembly.compile(source);
}

/**
 * For each binary STL: { position, normal, edges, bvh: { nodes, order } }, or
 * null when the file is ASCII or malformed (the caller falls back to three.js).
 * One instance serves the batch and is dropped with it.
 */
export function processStls(module, buffers, edgeDot = EDGE_DOT) {
    const { exports: w } = new WebAssembly.Instance(module, {});
    return buffers.map((buffer) => {
        const bytes = new Uint8Array(buffer);
        const ptr = w.alloc(bytes.length);
        new Uint8Array(w.memory.buffer, ptr, bytes.length).set(bytes);
        const tris = w.stl_process(ptr, bytes.length, edgeDot);
        w.dealloc(ptr, bytes.length);
        if (tris < 0) return null;
        const mem = w.memory.buffer;
        const n = tris * 9;
        const copy = (Type, at, len) => new Type(mem, at, len).slice();
        const out = {
            position: copy(Float32Array, w.out_position(), n),
            normal: copy(Float32Array, w.out_normal(), n),
            edges: copy(Float32Array, w.out_edges(), w.out_edges_len()),
            bvh: {
                nodes: copy(Uint32Array, w.out_bvh_nodes(), w.out_bvh_nodes_len()),
                order: copy(Uint32Array, w.out_bvh_order(), tris),
            },
        };
        w.out_clear();
        return out;
    });
}

export const processStl = (module, buffer, edgeDot) => processStls(module, [buffer], edgeDot)[0];
