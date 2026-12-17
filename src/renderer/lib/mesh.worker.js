// Parses part STLs off the main thread: positions, flat normals, the feature
// edges the viewer outlines and a raycast tree, as transferable arrays. Large
// assemblies otherwise stall the window for as long as parsing and edge finding
// take. mesh.wasm (native/mesh) does the work, matching three.js bit for bit;
// three.js covers ASCII STLs and the case where WebAssembly is unavailable.
import * as THREE from "three";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";
import { compileMeshWasm, processStls } from "./mesh-wasm.js";

const loader = new STLLoader();
const wasm = compileMeshWasm(new URL("./mesh.wasm", import.meta.url)).catch(() => null);

function threeJs(buffer) {
    const geometry = loader.parse(buffer);
    geometry.computeVertexNormals();
    const position = geometry.attributes.position.array;
    const normal = geometry.attributes.normal.array;
    const edges = new THREE.EdgesGeometry(geometry, 28).attributes.position.array;
    return { position, normal, edges };
}

self.onmessage = async ({ data: { id, buffers } }) => {
    const module = await wasm;
    let fast = [];
    try {
        if (module) fast = processStls(module, buffers);
    } catch {
        fast = [];
    }
    const out = [];
    const transfer = [];
    buffers.forEach((buffer, i) => {
        try {
            const part = fast[i] || threeJs(buffer);
            out.push(part);
            transfer.push(part.position.buffer, part.normal.buffer, part.edges.buffer);
            if (part.bvh) transfer.push(part.bvh.nodes.buffer, part.bvh.order.buffer);
        } catch (error) {
            out.push({ error: String(error?.message || error) });
        }
    });
    self.postMessage({ id, parts: out }, transfer);
};
