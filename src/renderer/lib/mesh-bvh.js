// Raycasting through the tree mesh.wasm builds (native/mesh/src/bvh.rs).
// three.js tests every triangle of a mesh on every raycast; with a tree on the
// geometry (geometry.bvh) only triangles in boxes the ray crosses are tested.
// The per-triangle test below is three.js's own (Mesh.js checkGeometryIntersection),
// run in ascending triangle order, so the hits and their order are unchanged.
import * as THREE from "three";

const LEAF = 0x80000000;
const _vA = new THREE.Vector3(), _vB = new THREE.Vector3(), _vC = new THREE.Vector3();
const _point = new THREE.Vector3(), _world = new THREE.Vector3();
let stack = new Int32Array(64);
let found = new Uint32Array(256);

/** Triangle numbers in leaves the ray crosses, ascending. Returns a count; numbers in `found`. */
function candidates({ nodes, order }, ray) {
    const f = new Float32Array(nodes.buffer, nodes.byteOffset, nodes.length);
    const { x: ox, y: oy, z: oz } = ray.origin;
    const { x: dx, y: dy, z: dz } = ray.direction;
    const ix = 1 / dx, iy = 1 / dy, iz = 1 / dz;
    let sp = 0, n = 0;
    stack[sp++] = 0;
    while (sp) {
        const at = stack[--sp] * 8;
        let tmin = 0, tmax = Infinity, lo, hi, pad, a, b;
        lo = f[at]; hi = f[at + 3]; pad = 1e-6 * (1 + Math.max(Math.abs(lo), Math.abs(hi)));
        if (dx === 0) { if (ox < lo - pad || ox > hi + pad) continue; }
        else { a = (lo - pad - ox) * ix; b = (hi + pad - ox) * ix; tmin = Math.max(tmin, Math.min(a, b)); tmax = Math.min(tmax, Math.max(a, b)); }
        lo = f[at + 1]; hi = f[at + 4]; pad = 1e-6 * (1 + Math.max(Math.abs(lo), Math.abs(hi)));
        if (dy === 0) { if (oy < lo - pad || oy > hi + pad) continue; }
        else { a = (lo - pad - oy) * iy; b = (hi + pad - oy) * iy; tmin = Math.max(tmin, Math.min(a, b)); tmax = Math.min(tmax, Math.max(a, b)); }
        lo = f[at + 2]; hi = f[at + 5]; pad = 1e-6 * (1 + Math.max(Math.abs(lo), Math.abs(hi)));
        if (dz === 0) { if (oz < lo - pad || oz > hi + pad) continue; }
        else { a = (lo - pad - oz) * iz; b = (hi + pad - oz) * iz; tmin = Math.max(tmin, Math.min(a, b)); tmax = Math.min(tmax, Math.max(a, b)); }
        if (tmax < tmin) continue;
        const x = nodes[at + 7];
        if (x & LEAF) {
            const first = nodes[at + 6], count = x & ~LEAF;
            if (n + count > found.length) {
                const grown = new Uint32Array(found.length * 2 + count);
                grown.set(found.subarray(0, n));
                found = grown;
            }
            for (let i = 0; i < count; i++) found[n++] = order[first + i];
        } else {
            if (sp + 2 > stack.length) {
                const grown = new Int32Array(stack.length * 2);
                grown.set(stack);
                stack = grown;
            }
            stack[sp++] = nodes[at + 6];
            stack[sp++] = at / 8 + 1;
        }
    }
    found.subarray(0, n).sort();
    return n;
}

function intersect(mesh, raycaster, ray, uv, uv1, normal, a, b, c) {
    const position = mesh.geometry.attributes.position;
    const material = mesh.material;
    _vA.fromBufferAttribute(position, a);
    _vB.fromBufferAttribute(position, b);
    _vC.fromBufferAttribute(position, c);
    const hit = material.side === THREE.BackSide
        ? ray.intersectTriangle(_vC, _vB, _vA, true, _point)
        : ray.intersectTriangle(_vA, _vB, _vC, material.side === THREE.FrontSide, _point);
    if (hit === null) return null;
    _world.copy(_point).applyMatrix4(mesh.matrixWorld);
    const distance = raycaster.ray.origin.distanceTo(_world);
    if (distance < raycaster.near || distance > raycaster.far) return null;
    const intersection = { distance, point: _world.clone(), object: mesh };
    const barycoord = new THREE.Vector3();
    THREE.Triangle.getBarycoord(_point, _vA, _vB, _vC, barycoord);
    if (uv) intersection.uv = THREE.Triangle.getInterpolatedAttribute(uv, a, b, c, barycoord, new THREE.Vector2());
    if (uv1) intersection.uv1 = THREE.Triangle.getInterpolatedAttribute(uv1, a, b, c, barycoord, new THREE.Vector2());
    if (normal) {
        intersection.normal = THREE.Triangle.getInterpolatedAttribute(normal, a, b, c, barycoord, new THREE.Vector3());
        if (intersection.normal.dot(ray.direction) > 0) intersection.normal.multiplyScalar(-1);
    }
    const face = { a, b, c, normal: new THREE.Vector3(), materialIndex: 0 };
    THREE.Triangle.getNormal(_vA, _vB, _vC, face.normal);
    intersection.face = face;
    intersection.barycoord = barycoord;
    return intersection;
}

const original = THREE.Mesh.prototype._computeIntersections;

/** Routes raycasts on meshes whose geometry has a tree (geometry.bvh) through it. */
export function installBvhRaycast() {
    if (THREE.Mesh.prototype._computeIntersections !== original) return;
    THREE.Mesh.prototype._computeIntersections = function (raycaster, intersects, rayLocalSpace) {
        const geometry = this.geometry;
        const bvh = geometry.bvh;
        const { drawRange, attributes } = geometry;
        if (!bvh || geometry.index || Array.isArray(this.material) || this.isSkinnedMesh || this.morphTargetInfluences
            || drawRange.start !== 0 || drawRange.count !== Infinity || bvh.order.length * 3 !== attributes.position.count)
            return original.call(this, raycaster, intersects, rayLocalSpace);
        const n = candidates(bvh, rayLocalSpace);
        const { uv, uv1, normal } = attributes;
        for (let k = 0; k < n; k++) {
            const i = found[k] * 3;
            const hit = intersect(this, raycaster, rayLocalSpace, uv, uv1, normal, i, i + 1, i + 2);
            if (hit) {
                hit.faceIndex = Math.floor(i / 3);
                intersects.push(hit);
            }
        }
    };
}
