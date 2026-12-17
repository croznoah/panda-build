// mesh.wasm must match three.js exactly: same positions, normals and outline
// edges as STLLoader + computeVertexNormals + EdgesGeometry(28), and raycasts
// through its tree must return the same hits as three.js's brute-force raycast.
// Runs on generated shapes, plus every saved design under ~/Documents/Panda Build
// when that folder exists.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import * as THREE from "three";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";
import { compileMeshWasm, processStl } from "../src/renderer/lib/mesh-wasm.js";
import { installBvhRaycast } from "../src/renderer/lib/mesh-bvh.js";

const module = await compileMeshWasm(fs.readFileSync(new URL("../src/renderer/lib/mesh.wasm", import.meta.url)));

function toStl(geometry) {
    const g = geometry.index ? geometry.toNonIndexed() : geometry;
    const p = g.attributes.position.array;
    const tris = p.length / 9;
    const buf = new ArrayBuffer(84 + tris * 50);
    const dv = new DataView(buf);
    dv.setUint32(80, tris, true);
    for (let t = 0; t < tris; t++) for (let k = 0; k < 9; k++) dv.setFloat32(84 + t * 50 + 12 + k * 4, p[t * 9 + k], true);
    return buf;
}

const generated = {
    box: toStl(new THREE.BoxGeometry(10, 20, 30, 3, 4, 5)),
    torusKnot: toStl(new THREE.TorusKnotGeometry(10, 3, 300, 40)),
    sphere: toStl(new THREE.SphereGeometry(7.5, 64, 48)),
    cylinder: toStl(new THREE.CylinderGeometry(3, 5, 12, 48, 4, true)),
    cone: toStl(new THREE.ConeGeometry(4, 9, 7)),
    // Degenerate triangles and an open sheet with boundary edges.
    sheet: toStl(new THREE.PlaneGeometry(10, 10, 9, 9)),
    empty: toStl(new THREE.BufferGeometry().setAttribute("position", new THREE.Float32BufferAttribute([], 3))),
};
{
    const dv = new DataView(generated.sheet);
    dv.setFloat32(84 + 12 + 12, dv.getFloat32(84 + 12, true), true); // collapse one corner
    dv.setFloat32(84 + 12 + 16, dv.getFloat32(84 + 16, true), true);
    dv.setFloat32(84 + 12 + 20, dv.getFloat32(84 + 20, true), true);
}

const designs = path.join(os.homedir(), "Documents", "Panda Build");
const real = {};
if (fs.existsSync(designs))
    for (const d of fs.readdirSync(designs)) {
        const out = path.join(designs, d, "out");
        if (!fs.existsSync(out)) continue;
        for (const f of fs.readdirSync(out)) {
            if (!f.endsWith(".stl")) continue;
            const b = fs.readFileSync(path.join(out, f));
            real[`${d}/${f}`] = b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
        }
    }

function reference(buffer) {
    const g = new STLLoader().parse(buffer);
    g.computeVertexNormals();
    return { g, edges: new THREE.EdgesGeometry(g, 28).attributes.position.array };
}

const sameBits = (a, b) => a.length === b.length && Buffer.compare(Buffer.from(a.buffer, a.byteOffset, a.byteLength), Buffer.from(b.buffer, b.byteOffset, b.byteLength)) === 0;

for (const [name, buffer] of Object.entries({ ...generated, ...real })) {
    test(`same mesh as three.js: ${name}`, () => {
        const ref = reference(buffer);
        const got = processStl(module, buffer);
        assert.ok(got, "processed");
        assert.ok(sameBits(got.position, ref.g.attributes.position.array), "positions");
        assert.ok(sameBits(got.normal, ref.g.attributes.normal.array), "normals");
        assert.ok(sameBits(got.edges, ref.edges), `edges (${got.edges.length} vs ${ref.edges.length})`);
    });
}

test("ASCII STL falls back to three.js", () => {
    const text = "solid x\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid x\n";
    assert.equal(processStl(module, new TextEncoder().encode(text).buffer), null);
});

test("truncated STL falls back to three.js", () => {
    const b = generated.box.slice(0, 84 + 50 * 3);
    new DataView(b).setUint32(80, 1000, true);
    new DataView(b).setUint8(0, 0);
    assert.equal(processStl(module, b), null);
});

test("raycasts through the tree return three.js's hits", () => {
    const cases = { ...generated, ...Object.fromEntries(Object.entries(real).slice(0, 12)) };
    delete cases.empty;
    for (const [name, buffer] of Object.entries(cases)) {
        const got = processStl(module, buffer);
        const plain = new THREE.BufferGeometry();
        plain.setAttribute("position", new THREE.BufferAttribute(got.position, 3));
        plain.setAttribute("normal", new THREE.BufferAttribute(got.normal, 3));
        const fast = plain.clone();
        fast.bvh = got.bvh;
        const box = new THREE.Box3().setFromBufferAttribute(plain.attributes.position);
        const center = box.getCenter(new THREE.Vector3());
        const r = box.getSize(new THREE.Vector3()).length() / 2;
        for (const side of [THREE.FrontSide, THREE.BackSide, THREE.DoubleSide]) {
            const a = new THREE.Mesh(plain, new THREE.MeshBasicMaterial({ side }));
            const b = new THREE.Mesh(fast, new THREE.MeshBasicMaterial({ side }));
            for (const m of [a, b]) {
                m.position.set(3, -2, 1);
                m.rotation.set(0.3, 0.2, 0.9);
                m.updateMatrixWorld();
            }
            const ray = new THREE.Raycaster();
            let seed = 7;
            const rand = () => ((seed = (seed * 16807) % 2147483647) / 2147483647) * 2 - 1;
            for (let i = 0; i < 150; i++) {
                const origin = new THREE.Vector3(rand(), rand(), rand()).multiplyScalar(r * 3).add(center).add(a.position);
                const target = new THREE.Vector3(rand(), rand(), rand()).multiplyScalar(r * 0.8).add(center).add(a.position);
                // Some rays along axes, where boxes have zero thickness.
                if (i % 10 === 0) target.set(origin.x, origin.y, center.z);
                ray.set(origin, target.sub(origin).normalize());
                installBvhRaycast();
                const want = ray.intersectObject(a, false);
                const have = ray.intersectObject(b, false);
                const key = (h) => `${h.faceIndex}:${h.distance}:${h.point.toArray()}:${h.face.normal.toArray()}:${h.normal.toArray()}`;
                assert.deepEqual(have.map(key), want.map(key), `${name} ray ${i}`);
            }
        }
    }
});
