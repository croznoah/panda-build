// Parses part STLs off the main thread: positions, smooth normals and the feature
// edges the viewer outlines, as transferable arrays. Large assemblies otherwise
// stall the window for as long as parsing and edge finding take.
import * as THREE from "three";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";

const loader = new STLLoader();

self.onmessage = ({ data: { id, buffers } }) => {
    const out = [];
    const transfer = [];
    for (const buffer of buffers) {
        try {
            const geometry = loader.parse(buffer);
            geometry.computeVertexNormals();
            const position = geometry.attributes.position.array;
            const normal = geometry.attributes.normal.array;
            const edges = new THREE.EdgesGeometry(geometry, 28).attributes.position.array;
            out.push({ position, normal, edges });
            transfer.push(position.buffer, normal.buffer, edges.buffer);
        } catch (error) {
            out.push({ error: String(error?.message || error) });
        }
    }
    self.postMessage({ id, parts: out }, transfer);
};
