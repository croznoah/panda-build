// Mesh pipeline benchmark: what the viewer's mesh worker does to each part STL
// (parse, flat normals, outline edges) and what a hover raycast costs.
// Usage: node --expose-gc scripts/bench-mesh.mjs [design dirs or .stl files...]
// With no arguments it uses every design under ~/Documents/Panda Build.
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import * as THREE from "three";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";

const args = process.argv.slice(2);
const roots = args.length ? args : [path.join(os.homedir(), "Documents", "Panda Build")];

function stls(p) {
    if (p.endsWith(".stl")) return [p];
    const out = [];
    const designOut = path.join(p, "out");
    if (fs.existsSync(designOut)) {
        for (const f of fs.readdirSync(designOut)) if (f.endsWith(".stl")) out.push(path.join(designOut, f));
        return out;
    }
    if (!fs.statSync(p).isDirectory()) return out;
    for (const d of fs.readdirSync(p)) if (d !== ".panda" && !d.startsWith(".")) out.push(...stls(path.join(p, d)));
    return out;
}

const files = roots.flatMap(stls);
const buffers = files.map((f) => {
    const b = fs.readFileSync(f);
    return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
});
const tris = buffers.reduce((n, b) => n + new DataView(b).getUint32(80, true), 0);
console.log(`${files.length} STLs, ${(buffers.reduce((n, b) => n + b.byteLength, 0) / 1e6).toFixed(1)} MB, ${tris} triangles`);

export function jsPipeline(buffer) {
    const loader = new STLLoader();
    const geometry = loader.parse(buffer);
    geometry.computeVertexNormals();
    const edges = new THREE.EdgesGeometry(geometry, 28).attributes.position.array;
    return { position: geometry.attributes.position.array, normal: geometry.attributes.normal.array, edges };
}

export function time(label, fn, runs = 7) {
    const samples = [];
    for (let i = 0; i < runs; i++) {
        globalThis.gc?.();
        const t = performance.now();
        fn();
        samples.push(performance.now() - t);
    }
    samples.sort((a, b) => a - b);
    const med = samples[samples.length >> 1];
    console.log(`${label.padEnd(36)} median ${med.toFixed(1).padStart(8)} ms   min ${samples[0].toFixed(1).padStart(8)} ms`);
    return med;
}

export function peak(label, fn) {
    globalThis.gc?.();
    const before = process.memoryUsage();
    let keep;
    let max = 0;
    const timer = setInterval(() => (max = Math.max(max, process.memoryUsage().rss)), 1);
    keep = fn();
    clearInterval(timer);
    const after = process.memoryUsage();
    max = Math.max(max, after.rss);
    const mb = (n) => (n / 1e6).toFixed(1).padStart(7);
    console.log(`${label.padEnd(36)} heap+buffers ${mb(after.heapUsed + after.arrayBuffers - before.heapUsed - before.arrayBuffers)} MB retained, rss peak +${mb(max - before.rss)} MB`);
    return keep;
}

if (import.meta.url === `file://${process.argv[1]}`) {
    const { compileMeshWasm, processStl, processStls } = await import("../src/renderer/lib/mesh-wasm.js");
    const { installBvhRaycast } = await import("../src/renderer/lib/mesh-bvh.js");
    const module = await compileMeshWasm(fs.readFileSync(new URL("../src/renderer/lib/mesh.wasm", import.meta.url)));
    const wasmPipeline = (b) => processStl(module, b);

    const js = time("three.js parse+normals+edges", () => buffers.map(jsPipeline));
    const rs = time("Rust parse+normals+edges+BVH", () => processStls(module, buffers));
    console.log(`  ${(js / rs).toFixed(1)}x faster`);
    // The largest single design: what one viewer load costs.
    const byDesign = new Map();
    files.forEach((f, i) => {
        const d = path.dirname(path.dirname(f));
        byDesign.set(d, [...(byDesign.get(d) || []), buffers[i]]);
    });
    const heaviest = [...byDesign.values()].reduce((a, b) => (b.reduce((n, x) => n + x.byteLength, 0) > a.reduce((n, x) => n + x.byteLength, 0) ? b : a));
    const t1 = time("three.js, heaviest design", () => heaviest.map(jsPipeline));
    const t2 = time("Rust, heaviest design", () => processStls(module, heaviest));
    console.log(`  ${(t1 / t2).toFixed(1)}x faster`);

    // Hover raycasts against the largest part, from a 20x20 grid of screen points.
    const big = buffers.reduce((a, b) => (b.byteLength > a.byteLength ? b : a));
    const r = wasmPipeline(big);
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(r.position, 3));
    geometry.setAttribute("normal", new THREE.BufferAttribute(r.normal, 3));
    geometry.computeBoundingSphere();
    const fastGeometry = geometry.clone();
    fastGeometry.bvh = r.bvh;
    const camera = new THREE.PerspectiveCamera(35, 1.5, 0.1, 10000);
    const s = geometry.boundingSphere;
    camera.up.set(0, 0, 1);
    camera.position.set(s.center.x + s.radius * 2, s.center.y - s.radius * 2.5, s.center.z + s.radius * 1.5);
    camera.lookAt(s.center);
    camera.updateMatrixWorld();
    installBvhRaycast();
    const ray = new THREE.Raycaster();
    const rays = 400;
    const cast = (mesh) => {
        let hits = 0;
        for (let i = 0; i < rays; i++) {
            ray.setFromCamera(new THREE.Vector2(((i % 20) / 19 - 0.5) * 0.9, (Math.floor(i / 20) / 19 - 0.5) * 0.9), camera);
            if (ray.intersectObject(mesh, false).length) hits++;
        }
        return hits;
    };
    const plain = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial());
    const fast = new THREE.Mesh(fastGeometry, new THREE.MeshStandardMaterial());
    const tris = r.position.length / 9;
    const a = time(`three.js raycast x${rays} (${tris} tris)`, () => cast(plain));
    const b = time(`BVH raycast x${rays}`, () => cast(fast));
    console.log(`  ${(a / rays).toFixed(4)} ms -> ${(b / rays).toFixed(4)} ms per hover ray, ${(a / b).toFixed(0)}x faster, ${cast(fast)}/${rays} hit (same: ${cast(plain) === cast(fast)})`);

    peak("three.js pipeline memory", () => buffers.map(jsPipeline));
    peak("Rust pipeline memory", () => processStls(module, buffers));
}
