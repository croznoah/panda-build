// Where each part goes when the user moves the design's joints or explodes it.
// Joints come from out/assembly.json (panda.joint); poses are Matrix4s applied on
// top of each part's exported place.
import * as THREE from "three";

/** The move a joint makes at value, relative to its rest value. */
export function jointMatrix(joint, value) {
    const delta = Number(value) - Number(joint.rest || 0);
    const axis = new THREE.Vector3(...joint.axis).normalize();
    if (joint.kind === "slider") return new THREE.Matrix4().makeTranslation(axis.multiplyScalar(delta));
    const origin = new THREE.Vector3(...joint.origin);
    return new THREE.Matrix4()
        .makeTranslation(origin)
        .multiply(new THREE.Matrix4().makeRotationAxis(axis, THREE.MathUtils.degToRad(delta)))
        .multiply(new THREE.Matrix4().makeTranslation(origin.clone().negate()));
}

/**
 * Every joint's value once coupled joints (panda.joint(follows=, ratio=)) are
 * worked out from the joint that drives them: rest + ratio * the leader's move.
 */
export function drivenValues(joints = [], values = {}) {
    const byName = new Map(joints.map((j) => [j.name, j]));
    const out = {};
    const get = (j, depth = 0) => {
        if (j.name in out) return out[j.name];
        const lead = j.follows && byName.get(j.follows);
        const v = lead && depth < 32 ? Number(j.rest || 0) + Number(j.ratio ?? 1) * (get(lead, depth + 1) - Number(lead.rest || 0)) : Number(values[j.name] ?? j.rest ?? 0);
        out[j.name] = v;
        return v;
    };
    for (const j of joints) get(j);
    return out;
}

/**
 * Part name -> Matrix4 for joint values (joint name -> value). A part follows
 * the joint that moves it and every joint above it in the chain.
 */
export function jointPoses(joints = [], values = {}) {
    const byChild = new Map(joints.map((j) => [j.child, j]));
    values = drivenValues(joints, values);
    const memo = new Map();
    const pose = (name, depth = 0) => {
        if (memo.has(name)) return memo.get(name);
        const j = byChild.get(name);
        let m = new THREE.Matrix4();
        if (j && depth < 32) m = pose(j.parent, depth + 1).clone().multiply(jointMatrix(j, values[j.name] ?? j.rest ?? 0));
        memo.set(name, m);
        return m;
    };
    const out = new Map();
    for (const j of joints) {
        const m = pose(j.child);
        if (!m.equals(new THREE.Matrix4())) out.set(j.child, m);
    }
    return out;
}

/**
 * Exploded view: each printed part pushed out from the assembly's centre, by
 * amount (0..1) times the assembly's size. parts: [{ name, box: THREE.Box3 }].
 */
export function explodePoses(parts, amount) {
    const out = new Map();
    if (!amount || parts.length < 2) return out;
    const all = new THREE.Box3();
    for (const p of parts) all.union(p.box);
    const centre = all.getCenter(new THREE.Vector3());
    const size = all.getSize(new THREE.Vector3()).length();
    for (const p of parts) {
        const dir = p.box.getCenter(new THREE.Vector3()).sub(centre);
        // Nothing is pushed down through the bed: the lowest parts stay put
        // and the rest lift and spread away from them.
        dir.z = Math.max(dir.z, 0);
        if (dir.length() < size * 0.02) continue;
        dir.normalize().multiplyScalar(amount * size * 0.6);
        out.set(p.name, new THREE.Matrix4().makeTranslation(dir));
    }
    return out;
}

/** Joint poses and explode combined: explode moves each part after its joints have. */
export function combinePoses(joint, explode) {
    const out = new Map(joint);
    for (const [name, m] of explode) out.set(name, m.clone().multiply(out.get(name) || new THREE.Matrix4()));
    return out;
}

/** The clash (from motion_check) covering a joint value, if any. */
export function clashAt(joint, value) {
    return (joint.clashes || []).find((c) => value >= c.from - 1e-9 && value <= c.to + 1e-9) || null;
}
