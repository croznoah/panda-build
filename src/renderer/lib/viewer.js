// three.js viewer for the Model panel, plus an offscreen renderer that draws
// labeled view sheets for the agent. Z is up, units are mm, as in build123d.
import * as THREE from "three";
import { pickColorFor, pickInk } from "./pick-color.js";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";
import { viewOrbit } from "./view-orbit.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

THREE.Object3D.DEFAULT_UP.set(0, 0, 1);
const loader = new STLLoader();
export const PALETTE = ["#6b9cf5", "#f2a65a", "#6cc79a", "#b48cf0", "#f27b8f", "#4cc4c0", "#e3c35a", "#9aa3b2"];

export function parseParts(parts) {
    return parts.map((p, i) => {
        const geometry = loader.parse(p.buffer);
        geometry.computeVertexNormals();
        geometry.computeBoundingBox();
        return { name: p.name, geometry, color: p.color || PALETTE[i % PALETTE.length] };
    });
}

let meshWorker = null;
let meshSeq = 0;
const meshJobs = new Map();

/**
 * parseParts in a worker: the same result, plus each part's outline edges
 * (p.edges) so showing it again needs no edge pass. Falls back to the main
 * thread if the worker can't start.
 */
export async function parsePartsAsync(parts) {
    if (!parts.length) return [];
    if (!meshWorker && typeof Worker !== "undefined") {
        try {
            meshWorker = new Worker(new URL("./mesh.worker.js", import.meta.url), { type: "module" });
            meshWorker.onmessage = ({ data }) => {
                meshJobs.get(data.id)?.(data.parts);
                meshJobs.delete(data.id);
            };
            meshWorker.onerror = () => {
                for (const done of meshJobs.values()) done(null);
                meshJobs.clear();
                meshWorker = null;
            };
        } catch {
            meshWorker = null;
        }
    }
    if (!meshWorker) return parseParts(parts);
    const id = ++meshSeq;
    // Same file twice (an instanced part) is parsed once.
    const buffers = parts.map((p) => p.buffer.slice(0));
    const result = await new Promise((resolve) => {
        meshJobs.set(id, resolve);
        meshWorker.postMessage({ id, buffers }, buffers);
    });
    if (!result) return parseParts(parts);
    return parts.map((p, i) => {
        const r = result[i];
        if (!r || r.error) return parseParts([p])[0];
        const geometry = new THREE.BufferGeometry();
        geometry.setAttribute("position", new THREE.BufferAttribute(r.position, 3));
        geometry.setAttribute("normal", new THREE.BufferAttribute(r.normal, 3));
        geometry.computeBoundingBox();
        const edges = new THREE.BufferGeometry();
        edges.setAttribute("position", new THREE.BufferAttribute(r.edges, 3));
        return { name: p.name, geometry, edges, color: p.color || PALETTE[i % PALETTE.length] };
    });
}

// Pack the print STLs without changing their scale or which face rests on the bed.
// Try the corners beside each placed footprint and allow quarter turns around Z.
export function layoutPrint(parsed, canvas = { w: 220, d: 220 }, gap = 8) {
    const sizes = parsed.map((p, index) => {
        const { x, y } = p.geometry.boundingBox.getSize(new THREE.Vector3());
        return { index, x, y };
    });
    const placed = [];
    const corners = [[0, 0]];
    let width = 0, depth = 0;
    for (const part of sizes.sort((a, b) => Math.max(b.x, b.y) - Math.max(a.x, a.y))) {
        let best;
        for (const [x, y] of corners) {
            for (const rotate of [false, true]) {
                const w = rotate ? part.y : part.x;
                const d = rotate ? part.x : part.y;
                if (placed.some((r) => x < r.x + r.w + gap && x + w + gap > r.x && y < r.y + r.d + gap && y + d + gap > r.y)) continue;
                const W = Math.max(width, x + w), D = Math.max(depth, y + d);
                const span = Math.max(W / canvas.w, D / canvas.d);
                if (!best || span < best.span || (span === best.span && W * D < best.W * best.D))
                    best = { index: part.index, x, y, w, d, W, D, rotate, span };
            }
        }
        placed.push(best);
        width = best.W;
        depth = best.D;
        corners.push([best.x + best.w + gap, best.y], [best.x, best.y + best.d + gap]);
    }
    const result = [];
    for (const { index, x, y, rotate } of placed) {
        const p = parsed[index];
        const b = p.geometry.boundingBox;
        const offset = new THREE.Vector3(x - width / 2 - (rotate ? -b.max.y : b.min.x),
            y - depth / 2 - (rotate ? b.min.x : b.min.y), -b.min.z);
        result[index] = { ...p, offset, rotation: rotate ? Math.PI / 2 : 0,
            overflow: width > canvas.w || depth > canvas.d || b.max.z - b.min.z > canvas.h };
    }
    return result;
}

function buildMeshes(parsed, { edges = true, clipping = null, monochrome = false } = {}) {
    const group = new THREE.Group();
    for (const p of parsed) {
        // A ghost is another version drawn over this one when comparing them.
        const see = p.reference || p.ghost;
        const color = new THREE.Color(p.ghost ? p.color : p.reference ? "#9aa0aa" : monochrome ? "#e8823a" : p.color);
        const front = new THREE.MeshStandardMaterial({
            color,
            roughness: 0.55,
            metalness: 0.05,
            transparent: !!see,
            opacity: p.ghost ? 0.16 : p.reference ? 0.28 : 1,
            depthWrite: !see,
            side: THREE.FrontSide,
            clippingPlanes: clipping,
            polygonOffset: true,
            polygonOffsetFactor: 1,
            polygonOffsetUnits: 1,
        });
        const mesh = new THREE.Mesh(p.geometry, front);
        if (p.offset) mesh.position.copy(p.offset);
        mesh.rotation.z = p.rotation || 0;
        mesh.name = p.name;
        group.add(mesh);
        if (see) {
            mesh.renderOrder = p.ghost ? 3 : 2;
            // A ghost's outline shows where its shape departs from the solid one.
            if (p.ghost) {
                const lines = new THREE.LineSegments(
                    p.edges || new THREE.EdgesGeometry(p.geometry, 28),
                    new THREE.LineBasicMaterial({ color: p.color, transparent: true, opacity: 0.85, depthWrite: false }),
                );
                lines.renderOrder = 4;
                lines.name = p.name;
                group.add(lines);
            }
            continue;
        }
        if (clipping) {
            // Interior exposed by a section cut shows as gray.
            const back = new THREE.MeshBasicMaterial({ color: "#8a8f98", side: THREE.BackSide, clippingPlanes: clipping });
            const inner = new THREE.Mesh(p.geometry, back);
            inner.position.copy(mesh.position);
            inner.rotation.copy(mesh.rotation);
            inner.name = p.name;
            group.add(inner);
        }
        if (edges) {
            const lines = new THREE.LineSegments(
                p.edges || new THREE.EdgesGeometry(p.geometry, 28),
                new THREE.LineBasicMaterial({ color: "#1a1410", transparent: true, opacity: 0.55, clippingPlanes: clipping }),
            );
            lines.position.copy(mesh.position);
            lines.rotation.copy(mesh.rotation);
            lines.name = p.name;
            group.add(lines);
        }
    }
    return group;
}

function lights(scene) {
    scene.add(new THREE.HemisphereLight("#ffffff", "#444a55", 1.6));
    const key = new THREE.DirectionalLight("#ffffff", 2.2);
    key.position.set(1, -1.4, 2);
    scene.add(key);
    const fill = new THREE.DirectionalLight("#ffffff", 0.7);
    fill.position.set(-1.5, 1, 0.6);
    scene.add(fill);
}

function bedGrid(box, { dark = true } = {}) {
    const size = box.getSize(new THREE.Vector3());
    const span = Math.max(40, Math.ceil((Math.max(size.x, size.y) * 1.6) / 10) * 10);
    const grid = new THREE.GridHelper(span, span / 10, dark ? "#3a3d44" : "#c9ccd2", dark ? "#25272c" : "#e3e5e9");
    grid.rotation.x = Math.PI / 2;
    const c = box.getCenter(new THREE.Vector3());
    grid.position.set(c.x, c.y, box.min.z - 0.01);
    return grid;
}

/** The design's canvas: a w x d bed with a 10 mm grid and the build volume outline. */
function disposeTree(root) {
    root.traverse((o) => {
        o.geometry?.dispose();
        o.material?.map?.dispose();
        o.material?.dispose();
    });
}

// A rounded name tag that keeps its size on screen, for a planned part.
function plannedLabel(text, dark) {
    const scale = 2;
    const font = `600 ${12 * scale}px Inter, system-ui, sans-serif`;
    const c = document.createElement("canvas");
    const ctx = c.getContext("2d");
    ctx.font = font;
    const pad = 9 * scale;
    const h = 22 * scale;
    c.width = Math.ceil(ctx.measureText(text).width + pad * 2);
    c.height = h;
    ctx.font = font;
    ctx.fillStyle = dark ? "rgba(30,33,40,0.9)" : "rgba(255,255,255,0.94)";
    ctx.beginPath();
    ctx.roundRect(0.5, 0.5, c.width - 1, h - 1, h / 2);
    ctx.fill();
    ctx.strokeStyle = dark ? "rgba(255,255,255,0.14)" : "rgba(0,0,0,0.12)";
    ctx.lineWidth = scale;
    ctx.stroke();
    ctx.fillStyle = dark ? "#e7e9ee" : "#2a2e36";
    ctx.textBaseline = "middle";
    ctx.fillText(text, pad, h / 2 + scale);
    const texture = new THREE.CanvasTexture(c);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = 4;
    const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map: texture, sizeAttenuation: false, depthTest: false, transparent: true }));
    // Without size attenuation a scale of 1 spans the view's height at distance 1 (fov 32°).
    const px = 0.000818;
    sprite.scale.set((c.width / scale) * px, (h / scale) * px, 1);
    sprite.center.set(0.5, 0);
    sprite.renderOrder = 10;
    return sprite;
}

function plannedBoxes(items, dark) {
    const group = new THREE.Group();
    group.name = "planned";
    for (const p of items) {
        const [x, y, z] = p.size;
        const color = new THREE.Color(p.reference ? (dark ? "#8a909c" : "#9aa0aa") : dark ? "#8fb0ec" : "#4f74c4");
        const geo = new THREE.BoxGeometry(x, y, z);
        const fill = new THREE.Mesh(geo, new THREE.MeshBasicMaterial({ color, transparent: true, opacity: p.reference ? 0.05 : 0.09, depthWrite: false }));
        const edges = new THREE.LineSegments(new THREE.EdgesGeometry(geo), new THREE.LineDashedMaterial({ color, dashSize: 3, gapSize: 2.2, transparent: true, opacity: 0.85 }));
        edges.computeLineDistances();
        const label = plannedLabel(p.label || p.name, dark);
        label.position.set(0, 0, z / 2 + 2);
        const part = new THREE.Group();
        part.position.set(...p.center);
        part.add(fill, edges, label);
        group.add(part);
    }
    return group;
}

function canvasBed({ w, d, h }, { dark = true, center = new THREE.Vector3(), z = 0, volume = true } = {}) {
    const group = new THREE.Group();
    const minor = [],
        major = [];
    for (let x = -w / 2; x <= w / 2 + 0.01; x += 10) (Math.abs(x % 50) < 0.01 ? major : minor).push(x, -d / 2, 0, x, d / 2, 0);
    for (let y = -d / 2; y <= d / 2 + 0.01; y += 10) (Math.abs(y % 50) < 0.01 ? major : minor).push(-w / 2, y, 0, w / 2, y, 0);
    const lines = (pts, color, opacity) => {
        const g = new THREE.BufferGeometry();
        g.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
        return new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color, transparent: true, opacity }));
    };
    const plate = new THREE.Mesh(
        new THREE.PlaneGeometry(w, d),
        new THREE.MeshBasicMaterial({ color: dark ? "#18181b" : "#ffffff", transparent: true, opacity: dark ? 0.9 : 0.95, side: THREE.DoubleSide }),
    );
    plate.position.z = -0.05;
    group.add(plate);
    group.add(lines(minor, dark ? "#2c2c31" : "#e6e7ea", 1));
    group.add(lines(major, dark ? "#3a3a40" : "#d3d4d9", 1));
    const edge = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(w, d, h)), new THREE.LineBasicMaterial({ color: dark ? "#55555d" : "#b9bac1", transparent: true, opacity: 0.35 }));
    edge.position.z = h / 2;
    if (volume) group.add(edge);
    group.add(lines([-w / 2, -d / 2, 0, w / 2, -d / 2, 0, w / 2, -d / 2, 0, w / 2, d / 2, 0, w / 2, d / 2, 0, -w / 2, d / 2, 0, -w / 2, d / 2, 0, -w / 2, -d / 2, 0], dark ? "#6a6a73" : "#a9aab1", 0.9));
    group.position.set(center.x, center.y, z);
    return group;
}

const DIRS = {
    iso: [1, -1, 0.8],
    iso_back: [-1, 1, 0.8],
    front: [0, -1, 0],
    back: [0, 1, 0],
    left: [-1, 0, 0],
    right: [1, 0, 0],
    top: [0, 0, 1],
    bottom: [0, 0, -1],
};

// Edges of a triangle set that belong to one triangle only: the face's outline.
function boundarySegments(tris) {
    const key = (p) => p.map((v) => Math.round(v * 1000)).join(",");
    const count = new Map();
    for (let i = 0; i + 2 < tris.length; i += 3) {
        for (const [p, q] of [[tris[i], tris[i + 1]], [tris[i + 1], tris[i + 2]], [tris[i + 2], tris[i]]]) {
            const kp = key(p), kq = key(q);
            const k = kp < kq ? kp + "|" + kq : kq + "|" + kp;
            const e = count.get(k);
            if (e) e.n++;
            else count.set(k, { n: 1, p, q });
        }
    }
    return [...count.values()].filter((e) => e.n === 1).map((e) => [e.p, e.q]);
}

// Thick lines as one instanced mesh of cylinders, one per segment.
function segmentTubes(segments, radius, material) {
    const geo = new THREE.CylinderGeometry(radius, radius, 1, 6, 1, true);
    const mesh = new THREE.InstancedMesh(geo, material, segments.length);
    const m = new THREE.Matrix4(), up = new THREE.Vector3(0, 1, 0), quat = new THREE.Quaternion();
    const a = new THREE.Vector3(), b = new THREE.Vector3(), dir = new THREE.Vector3(), mid = new THREE.Vector3();
    segments.forEach(([p, q], i) => {
        a.set(...p);
        b.set(...q);
        dir.subVectors(b, a);
        const len = dir.length() || 1e-6;
        quat.setFromUnitVectors(up, dir.normalize());
        m.compose(mid.addVectors(a, b).multiplyScalar(0.5), quat, new THREE.Vector3(1, len, 1));
        mesh.setMatrixAt(i, m);
    });
    mesh.frustumCulled = false;
    return mesh;
}

// The overlay for one picked face (triangles) or edge (polyline), in the
// part's own coordinates, coloured to contrast with the part. A face gets a
// strong fill plus a solid outline; an edge gets a tube with a dark or light
// rim. Returns a group with matrixAutoUpdate off, or null.
/** A canvas's picture cut to what is drawn on it, with a small margin. */
function trimmed(canvas) {
    const { width: w, height: h } = canvas;
    const flat = document.createElement("canvas");
    flat.width = w;
    flat.height = h;
    const ctx = flat.getContext("2d");
    ctx.drawImage(canvas, 0, 0);
    const alpha = ctx.getImageData(0, 0, w, h).data;
    let x0 = w, y0 = h, x1 = -1, y1 = -1;
    for (let y = 0; y < h; y++)
        for (let x = 0; x < w; x++)
            if (alpha[(y * w + x) * 4 + 3] > 8) {
                if (x < x0) x0 = x;
                if (x > x1) x1 = x;
                if (y < y0) y0 = y;
                if (y > y1) y1 = y;
            }
    if (x1 < 0) return canvas.toDataURL("image/png");
    const pad = Math.round(Math.max(x1 - x0, y1 - y0) * 0.06);
    x0 = Math.max(0, x0 - pad), y0 = Math.max(0, y0 - pad), x1 = Math.min(w - 1, x1 + pad), y1 = Math.min(h - 1, y1 + pad);
    const out = document.createElement("canvas");
    out.width = x1 - x0 + 1;
    out.height = y1 - y0 + 1;
    out.getContext("2d").drawImage(flat, x0, y0, out.width, out.height, 0, 0, out.width, out.height);
    return out.toDataURL("image/png");
}

function highlightMesh(highlight, tube, { color = "#1f6bff", opacity = 0.72 } = {}) {
    const rim = pickInk(color);
    const group = new THREE.Group();
    if (highlight?.triangles?.length) {
        const g = new THREE.BufferGeometry();
        g.setAttribute("position", new THREE.Float32BufferAttribute(highlight.triangles.flat(), 3));
        group.add(new THREE.Mesh(g, new THREE.MeshBasicMaterial({
            color, transparent: true, opacity, side: THREE.DoubleSide, depthWrite: false,
            polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -4,
        })));
        const outline = boundarySegments(highlight.triangles);
        if (outline.length) {
            group.add(segmentTubes(outline, tube * 0.7, new THREE.MeshBasicMaterial({ color })));
            // A wider back-face copy draws a dark or light rim, so a pick
            // nested inside another (a hole in a picked face) stays separate.
            group.add(segmentTubes(outline, tube * 1.15, new THREE.MeshBasicMaterial({ color: rim, side: THREE.BackSide })));
        }
    } else if (highlight?.polyline?.length > 1) {
        const curve = new THREE.CatmullRomCurve3(highlight.polyline.map((p) => new THREE.Vector3(...p)), false, "centripetal");
        const steps = Math.min(200, highlight.polyline.length * 2);
        group.add(new THREE.Mesh(new THREE.TubeGeometry(curve, steps, tube, 8, false), new THREE.MeshBasicMaterial({ color })));
        // A slightly wider back-face tube draws a rim around it.
        group.add(new THREE.Mesh(new THREE.TubeGeometry(curve, steps, tube * 1.6, 8, false), new THREE.MeshBasicMaterial({ color: rim, side: THREE.BackSide })));
    }
    if (!group.children.length) return null;
    group.traverse((o) => (o.renderOrder = 5));
    group.matrixAutoUpdate = false;
    group.userData.color = color;
    return group;
}

const VIEW_FOV = 32;
const HALF_FOV = THREE.MathUtils.degToRad(VIEW_FOV / 2);

/** Interactive viewer bound to a container element. */
export class Viewer {
    constructor(container, { dark = true, canvas = { w: 220, d: 220, h: 250 } } = {}) {
        this.container = container;
        this.dark = dark;
        this.canvas = canvas;
        this.parsed = [];
        this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
        this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
        this.renderer.localClippingEnabled = true;
        container.appendChild(this.renderer.domElement);
        this.scene = new THREE.Scene();
        lights(this.scene);
        this.camera = new THREE.PerspectiveCamera(VIEW_FOV, 1, 0.5, 20000);
        // Parts are Z-up: orbit around the vertical axis like a CAD viewer.
        this.camera.up.set(0, 0, 1);
        this.camera.position.set(260, -330, 250);
        this.controls = new OrbitControls(this.camera, this.renderer.domElement);
        this.controls.cursorStyle = "grab";
        this.controls.enableDamping = true;
        this.controls.dampingFactor = 0.09;
        this.controls.screenSpacePanning = true;
        this.controls.minDistance = 10;
        this.controls.maxDistance = 4000;
        this.controls.addEventListener("start", () => (this.tween = null));
        this.group = null;
        this.grid = null;
        // Resizing WebGL clears its buffer. Do it inside the draw loop so
        // a ResizeObserver callback cannot blank an already rendered frame.
        this.needsFit = true;
        this.resize = new ResizeObserver(() => this.fit());
        this.resize.observe(container);
        const loop = () => {
            this.frame = requestAnimationFrame(loop);
            if (this.needsFit) this.resizeCanvas();
            if (this.tween?.(performance.now())) this.tween = null;
            if (this.morph) this.stepMorph();
            if (this.highlightFades?.length) this.stepHighlightFades();
            if (this.focusing) this.stepFocus();
            this.controls.update();
            this.renderer.render(this.scene, this.camera);
            this.onFrame?.();
        };
        loop();
    }

    fit() {
        this.needsFit = true;
    }

    resizeCanvas() {
        this.needsFit = false;
        const { clientWidth: w, clientHeight: h } = this.container;
        if (!w || !h) return;
        if (w === this.width && h === this.height) return;
        this.width = w;
        this.height = h;
        this.renderer.setSize(w, h, false);
        this.camera.aspect = w / h;
        // Keep the shorter dimension in frame when the inspector narrows the viewport.
        this.camera.fov = THREE.MathUtils.radToDeg(2 * Math.atan(Math.tan(HALF_FOV) / Math.min(1, this.camera.aspect)));
        this.camera.updateProjectionMatrix();
    }

    /**
     * from: optional Map of part name -> Matrix4 where that part's new mesh
     * starts; such parts glide to their place, the rest cross-fade.
     */
    show(parsed, { hidden = new Set(), edges = true, from = null } = {}) {
        const first = !this.group;
        const old = this.group;
        this.finishMorph();

        if (old) this.scene.remove(old);
        this.lastShow = { parsed, hidden, edges };
        this.group = buildMeshes(parsed, { edges, clipping: this.sectionOn ? [this.sectionPlane] : null });
        this.setHidden(hidden);
        // Each part's exported place, before any morph moves it: joints and explode pose from here.
        for (const child of this.group.children) {
            child.updateMatrix();
            child.userData.base = child.matrix.clone();
        }
        this.scene.add(this.group);
        const box = this.contentBox();
        const oldBed = this.grid?.position.clone();
        this.drawCanvas(box);
        if (from && old) this.startMorph(old, from, oldBed);
        // Frame the part the first time one appears (a new design starts on the empty canvas).
        const hadParts = this.hadParts;
        this.hadParts = !box.isEmpty();
        if (first || this.autoFrame || (this.hadParts && !hadParts)) this.frameAll(box, DIRS.iso, { animate: !first });
        this.autoFrame = false;
        if (this.poses) this.setPoses(this.poses);
        if (this.focus) this.setFocus(this.focus, { instant: true });
        if (this.highlights?.length) this.setHighlights(this.highlights);
    }

    /**
     * Fade every part not in names (a Set) so the parts a parameter shapes stand
     * out; null brings them all back.
     */
    setFocus(names, { instant = matchMedia("(prefers-reduced-motion: reduce)").matches } = {}) {
        this.focus = names?.size ? names : null;
        if (!this.group) return;
        for (const child of this.group.children) {
            const m = child.material;
            if (!m) continue;
            child.userData.opacity ??= m.opacity;
            child.userData.transparent ??= m.transparent;
            child.userData.depthWrite ??= m.depthWrite;
            child.userData.renderOrder ??= child.renderOrder;
            const dim = this.focus && !this.focus.has(child.name);
            child.userData.targetOpacity = dim ? child.userData.opacity * (child.isLineSegments ? 0.15 : 0.12) : child.userData.opacity;
            m.transparent = true;
            if (instant) m.opacity = child.userData.targetOpacity;
        }
        this.focusing = true;
        if (instant) this.stepFocus(1);
    }

    stepFocus(k = 0.22) {
        let moving = false;
        for (const child of this.group?.children || []) {
            const m = child.material;
            const target = child.userData.targetOpacity;
            if (!m || target == null) continue;
            const next = m.opacity + (target - m.opacity) * k;
            m.opacity = Math.abs(next - target) < 0.005 ? target : next;
            if (m.opacity !== target) moving = true;
            const resting = m.opacity === child.userData.opacity;
            // Faded parts stop hiding what is behind them; restored ones are solid again.
            m.depthWrite = resting ? child.userData.depthWrite : false;
            m.transparent = resting ? child.userData.transparent : true;
            child.renderOrder = resting ? (child.userData.renderOrder ?? child.renderOrder) : 5;
        }
        this.focusing = moving;
    }

    /**
     * Move parts away from where they were exported: poses is a Map of part
     * name -> Matrix4 applied on top of its exported place (joints, exploded view);
     * null puts everything back.
     */
    setPoses(poses) {
        this.poses = poses?.size ? poses : null;
        if (!this.group) return;
        for (const child of this.group.children) {
            const base = child.userData.base;
            if (!base) continue;
            const pose = this.poses?.get(child.name);
            if (!this.poses) {
                child.matrixAutoUpdate = true;
                child.updateMatrix();
                continue;
            }
            child.matrixAutoUpdate = false;
            child.matrix.copy(pose ? new THREE.Matrix4().multiplyMatrices(pose, base) : base);
            child.matrixWorldNeedsUpdate = true;
        }
        if (this.highlights?.length) this.setHighlights(this.highlights);
    }

    startMorph(old, from, oldBed) {
        const moves = [];
        const fades = [];
        const target = new THREE.Matrix4();
        for (const obj of this.group.children) {
            const start = from.get(obj.name);
            if (start) {
                // Start from where this part sat in the old layout.
                const end = { pos: obj.position.clone(), quat: obj.quaternion.clone() };
                target.compose(end.pos, end.quat, new THREE.Vector3(1, 1, 1));
                const pos = new THREE.Vector3(), quat = new THREE.Quaternion(), scale = new THREE.Vector3();
                start.decompose(pos, quat, scale);
                obj.position.copy(pos);
                obj.quaternion.copy(quat);
                moves.push({ obj, from: { pos, quat }, to: end });
            } else fades.push({ obj, dir: 1 });
        }
        // Old parts that have no gliding twin fade out in place.
        const leaving = old.children.filter((o) => !from.has(o.name) && o.visible);
        if (leaving.length) {
            const ghost = new THREE.Group();
            for (const o of leaving) ghost.add(o);
            this.scene.add(ghost);
            for (const o of leaving) fades.push({ obj: o, dir: -1 });
            this.morphGhost = ghost;
        }
        for (const f of fades) {
            const m = f.obj.material;
            f.base = { opacity: m.opacity, transparent: m.transparent, depthWrite: m.depthWrite };
            m.transparent = true;
            m.depthWrite = false;
            m.opacity = f.dir > 0 ? 0 : f.base.opacity;
        }
        const bed = oldBed && this.grid ? { from: oldBed, to: this.grid.position.clone() } : null;
        if (bed) this.grid.position.copy(bed.from);
        this.morph = { moves, fades, bed, t0: performance.now(), dur: 650 };
    }

    stepMorph(force = false) {
        const mo = this.morph;
        const k = force ? 1 : Math.min(1, (performance.now() - mo.t0) / mo.dur);
        const e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
        for (const { obj, from, to } of mo.moves) {
            obj.position.lerpVectors(from.pos, to.pos, e);
            obj.quaternion.slerpQuaternions(from.quat, to.quat, e);
        }
        for (const f of mo.fades) f.obj.material.opacity = f.base.opacity * (f.dir > 0 ? e : 1 - e);
        if (mo.bed && this.grid) this.grid.position.lerpVectors(mo.bed.from, mo.bed.to, e);
        if (k < 1) return;
        for (const f of mo.fades) Object.assign(f.obj.material, f.base);
        if (this.morphGhost) {
            this.scene.remove(this.morphGhost);
            this.morphGhost = null;
        }
        this.morph = null;
    }

    finishMorph() {
        if (this.morph) this.stepMorph(true);
    }

    setHidden(hidden) {
        if (this.lastShow) this.lastShow.hidden = hidden;
        // Keep hidden parts in the scene bounds so the bed and orbit target stay fixed.
        for (const child of this.group.children) child.visible = !hidden.has(child.name);
    }

    /** What is on the bed: the parts and the boxes of parts still to be built. */
    contentBox() {
        const box = this.group ? new THREE.Box3().setFromObject(this.group) : new THREE.Box3();
        if (this.plannedBox) box.union(this.plannedBox);
        return box;
    }

    /**
     * Parts Panda has planned but not built yet: [{ name, label, size, center, reference }],
     * drawn as dashed boxes with their names. The first plan on an empty canvas is framed.
     */
    setPlanned(items = []) {
        const key = JSON.stringify(items);
        if (key === this.plannedKey) return;
        this.plannedKey = key;
        this.plannedItems = items;
        if (this.planned) {
            this.scene.remove(this.planned);
            disposeTree(this.planned);
        }
        this.planned = items.length ? plannedBoxes(items, this.dark) : null;
        this.plannedBox = null;
        if (this.planned) {
            this.scene.add(this.planned);
            this.plannedBox = new THREE.Box3();
            for (const p of items) {
                const half = new THREE.Vector3(...p.size).multiplyScalar(0.5);
                const c = new THREE.Vector3(...p.center);
                this.plannedBox.union(new THREE.Box3(c.clone().sub(half), c.clone().add(half)));
            }
        }
        const box = this.contentBox();
        this.drawCanvas(box);
        const had = this.hadParts;
        this.hadParts = !box.isEmpty();
        if (this.hadParts && !had) this.frameAll(box, DIRS.iso, { animate: true });
    }

    canvasBox() {
        const { w, d, h } = this.canvas;
        return new THREE.Box3(new THREE.Vector3(-w / 2, -d / 2, 0), new THREE.Vector3(w / 2, d / 2, h));
    }

    // The bed sits under the parts, centered on them.
    drawCanvas(box = this.contentBox()) {
        if (this.grid) this.scene.remove(this.grid);
        const empty = !box || box.isEmpty();
        const c = empty ? new THREE.Vector3() : box.getCenter(new THREE.Vector3());
        this.grid = canvasBed(this.canvas, { dark: this.dark, center: c, z: empty ? 0 : box.min.z - 0.02, volume: empty });
        this.scene.add(this.grid);
    }

    setCanvas(canvas) {
        this.canvas = canvas;
        this.drawCanvas();
    }

    setTheme(dark) {
        if (this.dark === dark) return;
        this.dark = dark;
        this.drawCanvas();
        if (this.plannedItems?.length) {
            const items = this.plannedItems;
            this.plannedKey = null;
            this.setPlanned(items);
        }
    }

    frameAll(box = this.contentBox(), dir = DIRS.iso, { animate = false } = {}) {
        const empty = !box || box.isEmpty();
        if (empty) box = this.canvasBox();
        const bedView = empty && dir === DIRS.iso;
        const center = box.getCenter(new THREE.Vector3());
        const radius = Math.max(box.getSize(new THREE.Vector3()).length() / 2, 15);
        // Aim the empty 3D view at the plate so wheel zoom converges on its center.
        if (bedView) center.z = 0;
        const d = bedView ? new THREE.Vector3(1, -1, 1.8) : new THREE.Vector3(...dir);
        d.normalize();
        const halfFov = THREE.MathUtils.degToRad(this.camera.fov / 2);
        let dist = (radius / Math.sin(HALF_FOV)) * 1.18;
        if (bedView) {
            // Fit the off-center volume by projecting its corners onto the camera axes.
            const right = new THREE.Vector3().crossVectors(this.camera.up, d).normalize();
            const up = new THREE.Vector3().crossVectors(d, right);
            const slope = Math.tan(halfFov);
            dist = 0;
            for (const x of [box.min.x, box.max.x]) {
                for (const y of [box.min.y, box.max.y]) {
                    for (const z of [box.min.z, box.max.z]) {
                        const corner = new THREE.Vector3(x, y, z).sub(center);
                        const extent = Math.max(Math.abs(corner.dot(right)) / this.camera.aspect, Math.abs(corner.dot(up)));
                        dist = Math.max(dist, corner.dot(d) + (extent * 1.25) / slope);
                    }
                }
            }
        }
        this.controls.maxDistance = Math.max(4000, dist * 6);
        this.tween = viewOrbit(this.controls, center, d, dist, animate);
        if (this.tween(performance.now())) {
            this.tween = null;
            this.controls.update();
        }
    }

    view(name) {
        this.frameAll(undefined, DIRS[name] || DIRS.iso, { animate: true });
    }

    // Share a single offscreen context across the parts list, even on recolor.
    partPreview(part) {
        this.previewRenderer ??= new THREE.WebGLRenderer({ antialias: true, alpha: true });
        const color = part.reference ? "#9aa0aa" : part.color;
        return renderThumb([{ geometry: part.geometry, color }], {
            size: 128, margin: 0.05, renderer: this.previewRenderer, edges: false,
        });
    }

    /**
     * Pick mode: a click (not an orbit drag) on a part calls onPick with the
     * part name, the hit point in the part's own (model) coordinates, a
     * tolerance in mm of about 8 screen pixels at that depth, and shift.
     */
    setPicking(on, onPick) {
        const el = this.renderer.domElement;
        if (this.pickHandlers) {
            el.removeEventListener("pointerdown", this.pickHandlers.down);
            el.removeEventListener("pointerup", this.pickHandlers.up);
            this.pickHandlers = null;
        }
        this.controls.cursorStyle = on ? "crosshair" : "grab";
        el.style.cursor = on ? "crosshair" : "";
        if (!on) return;
        let start = null;
        const down = (e) => (start = e.button === 0 ? { x: e.clientX, y: e.clientY } : null);
        const up = (e) => {
            if (!start || Math.hypot(e.clientX - start.x, e.clientY - start.y) > 5 || !this.group) return;
            start = null;
            const rect = el.getBoundingClientRect();
            const ndc = new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
            const ray = new THREE.Raycaster();
            ray.setFromCamera(ndc, this.camera);
            const meshes = this.group.children.filter((o) => o.isMesh && o.visible && o.material.side !== THREE.BackSide);
            const hit = ray.intersectObjects(meshes, false)[0];
            if (!hit) return;
            const local = hit.object.worldToLocal(hit.point.clone());
            const dist = hit.distance;
            const perPx = (2 * dist * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2))) / rect.height;
            onPick({ part: hit.object.name, point: [local.x, local.y, local.z], tol: Math.max(0.15, perPx * 8), shift: e.shiftKey || e.ctrlKey || e.metaKey });
        };
        el.addEventListener("pointerdown", down);
        el.addEventListener("pointerup", up);
        this.pickHandlers = { down, up };
    }

    /**
     * Section view: cut every part with a plane across axis ("x", "y" or "z") at
     * `at` mm, keeping the side below it (or above it with flip). null removes it.
     * Moving the plane only updates it; turning it on or off rebuilds the meshes.
     */
    setSection(section) {
        this.sectionPlane ??= new THREE.Plane();
        const on = !!section;
        if (on) {
            const n = { x: [1, 0, 0], y: [0, 1, 0], z: [0, 0, 1] }[section.axis];
            const sign = section.flip ? 1 : -1;
            this.sectionPlane.normal.set(n[0] * sign, n[1] * sign, n[2] * sign);
            this.sectionPlane.constant = -sign * section.at;
        }
        if (on !== !!this.sectionOn) {
            this.sectionOn = on;
            if (this.lastShow && this.group) {
                const keep = this.autoFrame;
                this.autoFrame = false;
                this.show(this.lastShow.parsed, { hidden: this.lastShow.hidden, edges: this.lastShow.edges });
                this.autoFrame = keep;
            }
        }
    }

    /** Where a world point lands on screen, in CSS pixels of the canvas, or null behind the camera. */
    toScreen(point) {
        const v = new THREE.Vector3(...point).project(this.camera);
        if (v.z > 1) return null;
        const el = this.renderer.domElement;
        return { x: ((v.x + 1) / 2) * el.clientWidth, y: ((1 - v.y) / 2) * el.clientHeight };
    }

    /**
     * Measure mode: a click (not a drag) on a part calls onHit with the point
     * (snapped to a nearby mesh corner), the face normal, and the wall thickness
     * straight through the part from there. All in world (= model) millimetres.
     */
    setMeasuring(on, onHit) {
        const el = this.renderer.domElement;
        if (this.measureHandlers) {
            el.removeEventListener("pointerdown", this.measureHandlers.down);
            el.removeEventListener("pointerup", this.measureHandlers.up);
            this.measureHandlers = null;
        }
        if (!this.pickHandlers) {
            this.controls.cursorStyle = on ? "crosshair" : "grab";
            el.style.cursor = on ? "crosshair" : "";
        }
        if (!on) return;
        let start = null;
        const down = (e) => (start = e.button === 0 ? { x: e.clientX, y: e.clientY } : null);
        const up = (e) => {
            if (!start || Math.hypot(e.clientX - start.x, e.clientY - start.y) > 5 || !this.group) return;
            start = null;
            const rect = el.getBoundingClientRect();
            const ndc = new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1, -((e.clientY - rect.top) / rect.height) * 2 + 1);
            const ray = new THREE.Raycaster();
            ray.setFromCamera(ndc, this.camera);
            const meshes = this.group.children.filter((o) => o.isMesh && o.visible && o.material.side !== THREE.BackSide && o.material.opacity > 0.5);
            const hit = ray.intersectObjects(meshes, false).find((h) => !this.sectionOn || this.sectionPlane.distanceToPoint(h.point) >= 0);
            if (!hit) return onHit(null);
            const mesh = hit.object;
            const normal = hit.face.normal.clone().transformDirection(mesh.matrixWorld).normalize();
            let point = hit.point.clone();
            // Snap to a corner of the hit triangle within about 10 pixels.
            const pos = mesh.geometry.attributes.position;
            let best = null;
            for (const i of [hit.face.a, hit.face.b, hit.face.c]) {
                const w = new THREE.Vector3().fromBufferAttribute(pos, i).applyMatrix4(mesh.matrixWorld);
                const s = this.toScreen(w.toArray());
                const d = s ? Math.hypot(s.x - (e.clientX - rect.left), s.y - (e.clientY - rect.top)) : Infinity;
                if (d < 10 && (!best || d < best.d)) best = { w, d };
            }
            if (best) point = best.w;
            const perPx = (2 * hit.distance * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2))) / rect.height;
            const local = mesh.worldToLocal(hit.point.clone());
            onHit({
                part: mesh.name,
                point: point.toArray(),
                surface: hit.point.toArray(),
                local: local.toArray(),
                normal: normal.toArray(),
                snapped: !!best,
                wall: this.wallAt(mesh, hit.point, normal),
                tol: Math.max(0.15, perPx * 8),
                shift: e.shiftKey,
            });
        };
        el.addEventListener("pointerdown", down);
        el.addEventListener("pointerup", up);
        this.measureHandlers = { down, up };
    }

    // Raycast locally. Only linked planes get a handle and a translucent
    // preview. Selecting an unknown face never executes the model.
    setDragging(on, handlers = {}) {
        const el = this.renderer.domElement;
        this.dragHandlers?.abort();
        this.cancelDrag?.();
        this.cancelDrag = null;
        this.dragHandlers = null;
        el.style.cursor = this.pickHandlers || this.measureHandlers ? "crosshair" : "";
        if (!on) return;
        this.dragHandlers = new AbortController();
        const { signal } = this.dragHandlers;
        let state = null;
        let hoverFrame;
        const hitAt = (e) => {
            if (!this.group) return null;
            const rect = el.getBoundingClientRect();
            const ray = new THREE.Raycaster();
            ray.setFromCamera(new THREE.Vector2(((e.clientX - rect.left) / rect.width) * 2 - 1,
                1 - ((e.clientY - rect.top) / rect.height) * 2), this.camera);
            const meshes = this.group.children.filter((o) => o.isMesh && o.visible && o.material.side !== THREE.BackSide && o.material.opacity > 0.5);
            const hit = ray.intersectObjects(meshes, false).find((h) => !this.sectionOn || this.sectionPlane.distanceToPoint(h.point) >= 0);
            if (!hit) return null;
            const mesh = hit.object;
            const local = mesh.worldToLocal(hit.point.clone());
            const normal = hit.face.normal.clone().transformDirection(mesh.matrixWorld);
            const face = handlers.lookup({ part: mesh.name, local: local.toArray(), normal: hit.face.normal.toArray() });
            return { mesh, point: hit.point, normal, local, plane: hit.face.normal, face };
        };
        const highlight = (hit) => {
            const linked = !!hit?.face?.candidates.length;
            el.style.cursor = linked ? "grab" : hit ? "pointer" : "";
            if (linked && this.dragFace?.key === hit.face.key) {
                this.dragFace.point = hit.point;
                return;
            }
            this.clearDragFace();
            if (!linked) return;
            // The STL loader emits flat, non-indexed triangles. Copy only the
            // coplanar ones once per hover, then translate the overlay on drag.
            const { position, normal } = hit.mesh.geometry.attributes;
            const points = [];
            const v = new THREE.Vector3();
            const offset = hit.plane.dot(hit.local);
            for (let i = 0; i < position.count; i += 3) {
                if (v.fromBufferAttribute(normal, i).dot(hit.plane) < 0.9999999 ||
                    Math.abs(v.fromBufferAttribute(position, i).dot(hit.plane) - offset) > 0.001) continue;
                for (let j = i; j < i + 3; j++) points.push(position.getX(j), position.getY(j), position.getZ(j));
            }
            const geometry = new THREE.BufferGeometry();
            geometry.setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
            geometry.applyMatrix4(hit.mesh.matrixWorld);
            const overlay = new THREE.Mesh(geometry, new THREE.MeshBasicMaterial({
                color: "#ff9a44", transparent: true, opacity: 0.52, depthWrite: false,
                polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2,
                clippingPlanes: hit.mesh.material.clippingPlanes,
            }));
            overlay.renderOrder = 30;
            this.scene.add(overlay);
            this.dragFace = { key: hit.face.key, overlay, normal: hit.normal, point: hit.point };
        };
        this.cancelDrag = () => {
            cancelAnimationFrame(hoverFrame);
            if (state && el.hasPointerCapture(state.pointerId)) el.releasePointerCapture(state.pointerId);
            state = null;
            this.controls.enabled = true;
            this.clearDragFace();
            el.style.cursor = "";
        };
        el.addEventListener("pointerdown", (e) => {
            if (e.button !== 0 || state) return;
            cancelAnimationFrame(hoverFrame);
            const hit = hitAt(e);
            if (!hit?.face) return;
            this.controls.enabled = false;
            el.setPointerCapture(e.pointerId);
            highlight(hit);
            state = { x: e.clientX, y: e.clientY, pointerId: e.pointerId, ...hit };
            if (hit.face.candidates.length) el.style.cursor = "grabbing";
            handlers.grab(hit.face);
        }, { capture: true, signal });
        el.addEventListener("pointermove", (e) => {
            if (!state) {
                // At most one mesh raycast per frame, even on high-rate mice.
                cancelAnimationFrame(hoverFrame);
                if (!e.buttons) hoverFrame = requestAnimationFrame(() => highlight(hitAt(e)));
                return;
            }
            if (e.pointerId !== state.pointerId || !state.face?.candidates.length) return;
            const x = e.clientX - state.x, y = e.clientY - state.y;
            const a = this.toScreen(state.point.toArray());
            const b = this.toScreen(state.point.clone().addScaledVector(state.normal, 10).toArray());
            const dx = b && a ? b.x - a.x : 0, dy = b && a ? b.y - a.y : 0;
            const px2 = dx * dx + dy * dy;
            const perPx = (2 * this.camera.position.distanceTo(state.point) * Math.tan(THREE.MathUtils.degToRad(this.camera.fov / 2))) / el.clientHeight;
            const mm = px2 > 16 ? (x * dx + y * dy) / px2 * 10 : -y * perPx;
            handlers.move(Math.hypot(x, y) < 4 ? 0 : mm, e.shiftKey);
        }, { signal });
        el.addEventListener("pointerleave", () => {
            cancelAnimationFrame(hoverFrame);
            if (!state) highlight(null);
        }, { signal });
        const finish = (e) => {
            if (e.pointerId !== state?.pointerId) return;
            this.cancelDrag();
            if (e.type === "pointerup") handlers.release();
            else handlers.cancel();
        };
        for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) el.addEventListener(type, finish, { signal });
    }

    previewDrag(mm) {
        const face = this.dragFace;
        if (!face) return;
        face.overlay.position.copy(face.normal).multiplyScalar(mm);
        face.overlay.material.depthTest = mm === 0;
        this.setDragArrow(mm ? face.point : null, face.normal, mm);
    }

    clearDragFace() {
        this.setDragArrow(null);
        if (!this.dragFace) return;
        const { overlay } = this.dragFace;
        this.scene.remove(overlay);
        overlay.geometry.dispose();
        overlay.material.dispose();
        this.dragFace = null;
    }

    /** An arrow from a grabbed face along its normal, as long as the drag (null hides it). */
    setDragArrow(point, normal, mm) {
        const length = point ? Math.abs(mm) : 0;
        const head = Math.min(4, length * 0.35);
        const width = Math.min(2.6, length * 0.22);
        if (this.dragArrow && point) {
            this.dragArrow.setDirection(normal.clone().multiplyScalar(mm < 0 ? -1 : 1));
            this.dragArrow.setLength(length, head, width);
            return;
        }
        if (this.dragArrow) {
            this.scene.remove(this.dragArrow);
            this.dragArrow.traverse((o) => {
                o.geometry?.dispose();
                o.material?.dispose();
            });
            this.dragArrow = null;
        }
        if (!point) return;
        const dir = normal.clone().multiplyScalar(mm < 0 ? -1 : 1);
        const arrow = new THREE.ArrowHelper(dir, point, length, "#e8823a", head, width);
        arrow.traverse((o) => {
            if (o.material) {
                o.material.depthTest = false;
                o.material.transparent = true;
            }
            o.renderOrder = 31;
        });
        this.dragArrow = arrow;
        this.scene.add(arrow);
    }

    /** Distance straight into a part from a point on its surface until the ray leaves it. */
    wallAt(mesh, point, normal) {
        const side = mesh.material.side;
        mesh.material.side = THREE.DoubleSide;
        const dir = new THREE.Vector3(...normal).negate();
        const ray = new THREE.Raycaster(new THREE.Vector3(...point).addScaledVector(dir, 0.002), dir);
        const hit = ray.intersectObject(mesh, false).find((h) => h.distance > 0.005);
        mesh.material.side = side;
        return hit ? hit.distance + 0.002 : null;
    }

    /** Draw measurement points and the line between the first two. */
    setMeasureMarks(points = []) {
        if (this.measureGroup) {
            this.scene.remove(this.measureGroup);
            this.measureGroup.traverse((o) => {
                o.geometry?.dispose();
                o.material?.dispose();
            });
            this.measureGroup = null;
        }
        if (!points.length) return;
        const group = new THREE.Group();
        const color = "#e8823a";
        const dots = new THREE.Points(
            new THREE.BufferGeometry().setFromPoints(points.map((p) => new THREE.Vector3(...p))),
            new THREE.PointsMaterial({ color, size: 9, sizeAttenuation: false, depthTest: false, transparent: true }),
        );
        dots.renderOrder = 30;
        group.add(dots);
        if (points.length >= 2) {
            const line = new THREE.Line(
                new THREE.BufferGeometry().setFromPoints(points.slice(0, 2).map((p) => new THREE.Vector3(...p))),
                new THREE.LineBasicMaterial({ color, depthTest: false, transparent: true }),
            );
            line.renderOrder = 30;
            group.add(line);
        }
        this.measureGroup = group;
        this.scene.add(group);
    }

    /**
     * Draw picked faces (triangles) and edges (polylines) over their parts.
     * A highlight that stays is kept as is; new ones fade in and removed ones fade out.
     */
    setHighlights(items = []) {
        this.highlights = items;
        if (!this.highlightGroup) {
            this.highlightGroup = new THREE.Group();
            this.scene.add(this.highlightGroup);
        }
        const old = this.highlightObjects || new Map();
        const kept = new Map();
        const tube = this.group ? Math.max(0.15, new THREE.Box3().setFromObject(this.group).getSize(new THREE.Vector3()).length() / 320) : 0;
        for (const item of this.group ? items : []) {
            const host = this.group.children.find((o) => o.isMesh && o.name === item.part);
            if (!host) continue;
            const color = item.color || this.pickColor(item.part);
            const key = `${item.part}\n${item.description}\n${color}`;
            let obj = old.get(key);
            if (obj) old.delete(key);
            else {
                obj = highlightMesh(item.highlight, tube, { color });
                if (!obj) continue;
                this.highlightGroup.add(obj);
                this.fadeHighlight(obj, 1);
            }
            host.updateMatrixWorld();
            obj.matrix.copy(host.matrixWorld);
            kept.set(key, obj);
        }
        for (const obj of old.values()) this.fadeHighlight(obj, -1);
        this.highlightObjects = kept;
    }

    /** Start fading one highlight in (dir 1) or out (dir -1), from wherever it is now. */
    fadeHighlight(obj, dir) {
        this.highlightFades ??= [];
        let fade = this.highlightFades.find((f) => f.obj === obj);
        if (!fade) {
            const mats = [];
            obj.traverse((o) => o.material && mats.push({ material: o.material, opacity: o.material.opacity, transparent: o.material.transparent }));
            for (const { material } of mats) {
                material.transparent = true;
                material.needsUpdate = true;
            }
            fade = { obj, mats, shown: dir > 0 ? 0 : 1 };
            this.highlightFades.push(fade);
        }
        fade.dir = dir;
        fade.at = performance.now();
        this.stepHighlightFades();
    }

    stepHighlightFades() {
        const now = performance.now();
        const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
        this.highlightFades = this.highlightFades.filter((f) => {
            f.shown = reduce ? (f.dir > 0 ? 1 : 0) : Math.min(1, Math.max(0, f.shown + (f.dir * (now - f.at)) / 220));
            f.at = now;
            const e = f.shown * f.shown * (3 - 2 * f.shown);
            for (const m of f.mats) m.material.opacity = m.opacity * e;
            if (f.dir > 0 && f.shown >= 1) {
                for (const m of f.mats) {
                    Object.assign(m.material, { opacity: m.opacity, transparent: m.transparent });
                    m.material.needsUpdate = true;
                }
                return false;
            }
            if (f.dir < 0 && f.shown <= 0) {
                f.obj.parent?.remove(f.obj);
                f.obj.traverse((o) => (o.geometry?.dispose(), o.material?.dispose()));
                return false;
            }
            return true;
        });
    }

    /**
     * A small transparent picture of one pick: its part seen from the current
     * view direction, framed on the picked feature with the part around it,
     * the feature in the highlight colour. Returns a PNG data URL.
     */
    /** The highlight colour for the nth pick on this part. */
    pickColor(partName, n = 0) {
        const host = this.group?.children.find((o) => o.isMesh && o.name === partName);
        return pickColorFor(host ? "#" + host.material.color.getHexString() : null, n);
    }

    pickThumb(item, size = 192) {
        const host = this.group?.children.find((o) => o.isMesh && o.name === item.part);
        if (!host) return null;
        this.previewRenderer ??= new THREE.WebGLRenderer({ antialias: true, alpha: true });
        const r = this.previewRenderer;
        r.setPixelRatio(1);
        r.setSize(size, size);
        r.setClearColor(0x000000, 0);
        host.updateMatrixWorld();
        const scene = new THREE.Scene();
        lights(scene);
        const mesh = new THREE.Mesh(host.geometry, new THREE.MeshStandardMaterial({
            color: host.material.color.clone(), roughness: 0.55, metalness: 0.05,
            polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1,
        }));
        mesh.matrixAutoUpdate = false;
        mesh.matrix.copy(host.matrixWorld);
        scene.add(mesh);
        const edges = new THREE.LineSegments(new THREE.EdgesGeometry(host.geometry, 28), new THREE.LineBasicMaterial({ color: "#1a1410", transparent: true, opacity: 0.35 }));
        edges.matrixAutoUpdate = false;
        edges.matrix.copy(host.matrixWorld);
        scene.add(edges);
        const partBox = new THREE.Box3().setFromObject(mesh);
        const partCenter = partBox.getCenter(new THREE.Vector3());
        const partRadius = Math.max(1, partBox.getSize(new THREE.Vector3()).length() / 2);
        const glow = highlightMesh(item.highlight, Math.max(0.2, partRadius / 70), { color: item.color || this.pickColor(item.part), opacity: 0.8 });
        let center = partCenter, radius = partRadius;
        if (glow) {
            glow.matrix.copy(host.matrixWorld);
            scene.add(glow);
            glow.updateMatrixWorld(true);
            glow.traverse((o) => o.isInstancedMesh && o.computeBoundingBox());
            const fb = new THREE.Box3().setFromObject(glow);
            const fc = fb.getCenter(new THREE.Vector3());
            const fr = Math.max(0.5, fb.getSize(new THREE.Vector3()).length() / 2);
            // Zoom toward a small feature, but keep enough of the part to read where it is.
            radius = Math.min(partRadius, Math.max(fr * 2.2, partRadius * 0.32));
            center = fc.clone().lerp(partCenter, Math.min(1, radius / partRadius) ** 2);
        }
        const dir = this.camera.position.clone().sub(this.controls.target).normalize();
        // item.facing: turn toward the lit faces, so a change on the underside or
        // the back still shows (keeping some of the current view's angle).
        if (item.facing && item.highlight?.triangles?.length) {
            dir.copy(this.clearestView(host, item.highlight, dir));
            r.setClearColor(0x000000, 0);
        }
        const cam = new THREE.OrthographicCamera(-radius * 1.08, radius * 1.08, radius * 1.08, -radius * 1.08, 0.1, partRadius * 40 + radius * 10);
        cam.up.copy(this.camera.up);
        if (Math.abs(cam.up.dot(dir)) > 0.97) cam.up.set(0, 1, 0).applyQuaternion(this.camera.quaternion);
        cam.position.copy(center).addScaledVector(dir, partRadius * 10 + radius * 4);
        cam.lookAt(center);
        cam.updateProjectionMatrix();
        if (item.facing) {
            // The view may come from below, where the scene's lights don't reach.
            const fill = new THREE.DirectionalLight(0xffffff, 2);
            fill.position.copy(cam.position);
            fill.target.position.copy(center);
            scene.add(fill, fill.target);
        }
        r.render(scene, cam);
        const url = item.facing ? trimmed(r.domElement) : r.domElement.toDataURL("image/png");
        mesh.material.dispose();
        edges.geometry.dispose();
        edges.material.dispose();
        glow?.traverse((o) => (o.geometry?.dispose(), o.material?.dispose()));
        return url;
    }

    /**
     * The direction from which the most of a highlight shows on its part: the
     * current view or one of the eight corner views, each drawn small with the
     * part hiding what it covers, the lit pixels counted. The current view wins ties.
     */
    clearestView(host, highlight, current) {
        const r = this.previewRenderer, size = 72;
        const target = new THREE.WebGLRenderTarget(size, size);
        const scene = new THREE.Scene();
        const body = new THREE.Mesh(host.geometry, new THREE.MeshBasicMaterial({ color: 0x000000, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }));
        const g = new THREE.BufferGeometry();
        g.setAttribute("position", new THREE.Float32BufferAttribute(highlight.triangles.flat(), 3));
        const lit = new THREE.Mesh(g, new THREE.MeshBasicMaterial({ color: 0xff0000, side: THREE.DoubleSide, polygonOffset: true, polygonOffsetFactor: -4, polygonOffsetUnits: -4 }));
        for (const o of [body, lit]) {
            o.matrixAutoUpdate = false;
            o.matrix.copy(host.matrixWorld);
            scene.add(o);
        }
        scene.updateMatrixWorld(true);
        const box = new THREE.Box3().setFromObject(body);
        const center = box.getCenter(new THREE.Vector3());
        const radius = Math.max(1, box.getSize(new THREE.Vector3()).length() / 2);
        const cam = new THREE.OrthographicCamera(-radius, radius, radius, -radius, 0.1, radius * 40);
        const pixels = new Uint8Array(size * size * 4);
        const dirs = [current.clone()];
        for (const x of [-1, 1]) for (const y of [-1, 1]) for (const z of [-1, 1]) dirs.push(new THREE.Vector3(x, y, z).normalize());
        let best = dirs[0], most = -1;
        r.setClearColor(0xffffff, 1);
        for (const [i, d] of dirs.entries()) {
            cam.up.copy(this.camera.up);
            if (Math.abs(cam.up.dot(d)) > 0.97) cam.up.set(0, 1, 0);
            cam.position.copy(center).addScaledVector(d, radius * 10);
            cam.lookAt(center);
            cam.updateProjectionMatrix();
            r.setRenderTarget(target);
            r.clear();
            r.render(scene, cam);
            r.readRenderTargetPixels(target, 0, 0, size, size, pixels);
            let n = 0;
            for (let k = 0; k < pixels.length; k += 4) if (pixels[k] > 180 && pixels[k + 1] < 80) n++;
            if (i === 0) n *= 1.3;
            if (n > most) (most = n), (best = d);
        }
        r.setRenderTarget(null);
        target.dispose();
        g.dispose();
        body.material.dispose();
        lit.material.dispose();
        return best;
    }

    snapshot() {
        this.renderer.render(this.scene, this.camera);
        return this.renderer.domElement.toDataURL("image/png");
    }

    dispose() {
        this.setDragging(false);
        cancelAnimationFrame(this.frame);
        if (this.planned) disposeTree(this.planned);
        this.resize.disconnect();
        this.controls.dispose();
        this.previewRenderer?.dispose();
        this.renderer.dispose();
        this.renderer.domElement.remove();
    }
}

/** Transparent iso thumbnail for Drive cards, cropped to the model's outline. Returns a PNG data URL. */
export function renderThumb(parsed, { size = 720, margin = 0.03, renderer, edges = true } = {}) {
    const scene = new THREE.Scene();
    lights(scene);
    const group = buildMeshes(parsed, { edges });
    scene.add(group);
    group.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(group);
    const center = box.getCenter(new THREE.Vector3());
    const radius = box.getSize(new THREE.Vector3()).length() / 2 || 1;
    const cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.1, radius * 20);
    cam.up.set(0, 0, 1);
    cam.position.copy(center).addScaledVector(new THREE.Vector3(...DIRS.iso).normalize(), radius * 6);
    cam.lookAt(center);
    cam.updateMatrixWorld(true);

    // Project every vertex into the camera's view plane to find the model's
    // true on-screen outline (a bounding box would leave gaps around round parts).
    const toView = new THREE.Matrix4();
    const v = new THREE.Vector3();
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const mesh of group.children) {
        if (!mesh.isMesh) continue;
        toView.multiplyMatrices(cam.matrixWorldInverse, mesh.matrixWorld);
        const pos = mesh.geometry.attributes.position;
        const step = Math.max(1, Math.floor(pos.count / 300000));
        for (let i = 0; i < pos.count; i += step) {
            v.fromBufferAttribute(pos, i).applyMatrix4(toView);
            if (v.x < minX) minX = v.x;
            if (v.x > maxX) maxX = v.x;
            if (v.y < minY) minY = v.y;
            if (v.y > maxY) maxY = v.y;
        }
    }
    if (!Number.isFinite(minX)) [minX, maxX, minY, maxY] = [-radius, radius, -radius, radius];
    const pad = Math.max(maxX - minX, maxY - minY) * margin;
    cam.left = minX - pad;
    cam.right = maxX + pad;
    cam.bottom = minY - pad;
    cam.top = maxY + pad;
    cam.updateProjectionMatrix();

    // The image takes the model's own proportions, longest side `size` px.
    const aspect = (cam.right - cam.left) / (cam.top - cam.bottom);
    const width = Math.max(1, Math.round(aspect >= 1 ? size : size * aspect));
    const height = Math.max(1, Math.round(aspect >= 1 ? size / aspect : size));
    const r = renderer ?? new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, alpha: true });
    r.setSize(width, height);
    r.setPixelRatio(1);
    r.setClearColor(0x000000, 0);
    r.render(scene, cam);
    const data = r.domElement.toDataURL("image/png");
    if (!renderer) r.dispose();
    for (const o of group.children) {
        o.material?.dispose();
        if (o.isLineSegments) o.geometry.dispose();
    }
    return data;
}

/** Offscreen labeled view sheet for the agent. Returns a JPEG data URL. */
export async function renderSheet(parsed, { views, section, reference, title, focus }) {
    const cell = 560;
    const r = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, alpha: false });
    r.setSize(cell, cell);
    r.setPixelRatio(1);
    r.localClippingEnabled = true;
    r.setClearColor("#ffffff");
    let clipping = null;
    if (section) {
        const axis = { x: [-1, 0, 0], y: [0, -1, 0], z: [0, 0, -1] }[section.axis];
        clipping = [new THREE.Plane(new THREE.Vector3(...axis), section.at)];
    }
    const scene = new THREE.Scene();
    lights(scene);
    const group = buildMeshes(parsed, { edges: true, clipping });
    scene.add(group);
    const box = new THREE.Box3().setFromObject(group);
    const grid = bedGrid(box, { dark: false });
    scene.add(grid);
    let center = box.getCenter(new THREE.Vector3());
    let radius = box.getSize(new THREE.Vector3()).length() / 2;
    // Zoom onto one region (a joint, a hole) instead of framing everything.
    if (focus && Array.isArray(focus.at) && focus.at.length === 3) {
        center = new THREE.Vector3(...focus.at.map(Number));
        radius = Math.max(1, Number(focus.size) || 20) / 2;
    }
    // Keep the camera outside the whole model even when zoomed in.
    const reach = box.getSize(new THREE.Vector3()).length() / 2 + center.distanceTo(box.getCenter(new THREE.Vector3())) + radius;

    const cols = views.length > 1 ? 2 : 1;
    const rows = Math.ceil(views.length / cols);
    const refWidth = reference ? cell : 0;
    const canvas = document.createElement("canvas");
    canvas.width = cols * cell + refWidth;
    canvas.height = rows * cell + 34;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = "#222";
    ctx.font = "600 17px system-ui, sans-serif";
    ctx.fillText(title || "", 12, 23);

    if (reference) {
        const img = new Image();
        img.src = reference;
        await img.decode();
        const s = Math.min(cell / img.width, (rows * cell) / img.height);
        ctx.drawImage(img, (cell - img.width * s) / 2, 34 + (rows * cell - img.height * s) / 2, img.width * s, img.height * s);
        ctx.fillStyle = "#555";
        ctx.font = "13px system-ui, sans-serif";
        ctx.fillText("REFERENCE", 10, 52);
        ctx.strokeStyle = "#ddd";
        ctx.beginPath();
        ctx.moveTo(cell + 0.5, 34);
        ctx.lineTo(cell + 0.5, canvas.height);
        ctx.stroke();
    }
    views.forEach((name, i) => {
        const dir = new THREE.Vector3(...(DIRS[name] || DIRS.iso)).normalize();
        const cam = new THREE.OrthographicCamera(-radius * 1.12, radius * 1.12, radius * 1.12, -radius * 1.12, 0.1, reach * 8);
        cam.up.set(0, 0, 1);
        if (name === "top" || name === "bottom") cam.up.set(0, 1, 0);
        cam.position.copy(center).addScaledVector(dir, reach * 3);
        cam.lookAt(center);
        cam.updateProjectionMatrix();
        grid.visible = name !== "bottom";
        r.render(scene, cam);
        const x = refWidth + (i % cols) * cell,
            y = 34 + Math.floor(i / cols) * cell;
        ctx.drawImage(r.domElement, x, y);
        ctx.strokeStyle = "#e4e4e4";
        ctx.strokeRect(x + 0.5, y + 0.5, cell - 1, cell - 1);
        ctx.fillStyle = "#333";
        ctx.font = "600 14px system-ui, sans-serif";
        ctx.fillText(name.toUpperCase(), x + 10, y + 20);
        // Scale bar: 10 mm grid squares, with the ortho scale in px/mm.
        const pxPerMm = cell / (radius * 2.24);
        const bar = [1, 2, 5, 10, 20, 50, 100, 200].find((v) => v * pxPerMm > 60) || 200;
        ctx.fillStyle = "#333";
        ctx.fillRect(x + 12, y + cell - 18, bar * pxPerMm, 3);
        ctx.font = "12px system-ui, sans-serif";
        ctx.fillText(`${bar} mm`, x + 16 + bar * pxPerMm, y + cell - 13);
    });
    r.dispose();
    for (const o of group.children) {
        o.material?.dispose();
        if (o.isLineSegments) o.geometry.dispose();
    }
    const size = box.getSize(new THREE.Vector3());
    return {
        data: canvas.toDataURL("image/jpeg", 0.88),
        size: [size.x, size.y, size.z],
    };
}

// The 24 rotations that map the axes onto themselves (quarter turns).
const QUARTER_TURNS = (() => {
    const out = [];
    const perms = [[0, 1, 2], [0, 2, 1], [1, 0, 2], [1, 2, 0], [2, 0, 1], [2, 1, 0]];
    for (const p of perms)
        for (let sx = -1; sx <= 1; sx += 2)
            for (let sy = -1; sy <= 1; sy += 2)
                for (let sz = -1; sz <= 1; sz += 2) {
                    const m = new THREE.Matrix3();
                    const e = Array(9).fill(0);
                    [sx, sy, sz].forEach((sign, row) => (e[row * 3 + p[row]] = sign));
                    m.set(...e);
                    if (m.determinant() > 0) out.push(m);
                }
    return out;
})();

/**
 * The rigid move taking a part's assembled mesh onto its print mesh, as a
 * Matrix4. Uses the matrix the export recorded; for older exports, tries the
 * quarter turns the print pose usually is. Returns null if neither fits.
 */
export function printMove(assembled, printed, info) {
    const m = info?.print_matrix;
    if (Array.isArray(m) && m.length === 16) return new THREE.Matrix4().set(...m);
    const A = assembled.attributes.position, B = printed.attributes.position;
    const key = (x, y, z) => `${Math.round(x * 50)},${Math.round(y * 50)},${Math.round(z * 50)}`;
    const targets = new Set();
    for (let i = 0; i < B.count; i++) targets.add(key(B.getX(i), B.getY(i), B.getZ(i)));
    assembled.computeBoundingBox();
    const box = assembled.boundingBox;
    const n = Math.min(240, A.count);
    const sample = Array.from({ length: n }, (_, i) => new THREE.Vector3().fromBufferAttribute(A, Math.floor((i * (A.count - 1)) / Math.max(1, n - 1))));
    const corners = [];
    for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) corners.push(new THREE.Vector3(x, y, z));
    let best = { hits: 0, move: null };
    const v = new THREE.Vector3();
    for (const R of QUARTER_TURNS) {
        // The print mesh is centered in X/Y and rests on z = 0.
        const turned = new THREE.Box3().setFromPoints(corners.map((c) => c.clone().applyMatrix3(R)));
        const t = new THREE.Vector3(-(turned.min.x + turned.max.x) / 2, -(turned.min.y + turned.max.y) / 2, -turned.min.z);
        let hits = 0;
        for (const p of sample) {
            v.copy(p).applyMatrix3(R).add(t);
            if (targets.has(key(v.x, v.y, v.z))) hits++;
        }
        if (hits > best.hits) {
            const move = new THREE.Matrix4().setFromMatrix3(R);
            move.setPosition(t);
            best = { hits, move };
        }
    }
    return best.hits >= n * 0.6 ? best.move : null;
}

/** Where a parsed part's mesh sits in its layout (identity when assembled). */
export function placement(part) {
    const m = new THREE.Matrix4().makeRotationZ(part.rotation || 0);
    if (part.offset) m.setPosition(part.offset);
    return m;
}

/**
 * Draw the model over a straight-on reference image (a drawing or a square-on
 * photo) at the image's own scale, so every mismatch shows as an offset line.
 * points: two or more { px: [x, y] in image pixels, at: [x, y, z] model mm }
 * pairs that mark the same feature in both. Scale and offset are fitted from
 * them (least squares, no rotation); the residuals say how well they agree.
 */
export async function renderOverlay(parsed, { view = "front", image, points, title }) {
    const img = new Image();
    img.src = image;
    await img.decode();
    const W = img.width, H = img.height;
    const dir = new THREE.Vector3(...(DIRS[view] || DIRS.front)).normalize();
    const up0 = view === "top" || view === "bottom" ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(0, 0, 1);
    const fwd = dir.clone().negate();
    const right = new THREE.Vector3().crossVectors(fwd, up0).normalize();
    const up = new THREE.Vector3().crossVectors(right, fwd).normalize();

    const pairs = (points || []).filter((p) => p?.px?.length === 2 && p?.at?.length === 3);
    if (pairs.length < 2) throw Error("compare needs at least two points: { px: [x, y], at: [x, y, z] }");
    const P = pairs.map((p) => [Number(p.px[0]), -Number(p.px[1])]); // image y points down
    const Q = pairs.map((p) => { const v = new THREE.Vector3(...p.at.map(Number)); return [v.dot(right), v.dot(up)]; });
    const mean = (A) => [A.reduce((s, a) => s + a[0], 0) / A.length, A.reduce((s, a) => s + a[1], 0) / A.length];
    const [pm, qm] = [mean(P), mean(Q)];
    let num = 0, den = 0, cross = 0;
    P.forEach((p, i) => {
        const a = [p[0] - pm[0], p[1] - pm[1]], b = [Q[i][0] - qm[0], Q[i][1] - qm[1]];
        num += a[0] * b[0] + a[1] * b[1];
        cross += b[0] * a[1] - b[1] * a[0];
        den += b[0] * b[0] + b[1] * b[1];
    });
    if (den < 1e-9) throw Error("compare: the model points coincide in this view; pick points that are apart in the view plane");
    const s = num / den; // px per mm
    if (s <= 0) throw Error("compare: points are mirrored between image and model; check the view or point order");
    const rotation = (Math.atan2(cross, num) * 180) / Math.PI;
    const ox = pm[0] - s * qm[0], oy = pm[1] - s * qm[1];
    const residuals = P.map((p, i) => Math.hypot(s * Q[i][0] + ox - p[0], s * Q[i][1] + oy - p[1]));

    const r = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, alpha: true });
    r.setSize(W, H);
    r.setPixelRatio(1);
    r.setClearColor("#000000", 0);
    const scene = new THREE.Scene();
    lights(scene);
    const group = buildMeshes(parsed, { edges: true, monochrome: true });
    scene.add(group);
    const box = new THREE.Box3().setFromObject(group);
    const center = box.getCenter(new THREE.Vector3());
    const reach = box.getSize(new THREE.Vector3()).length() + 10;
    const hc = center.dot(right), vc = center.dot(up);
    const cam = new THREE.OrthographicCamera((0 - ox) / s - hc, (W - ox) / s - hc, (0 - oy) / s - vc, (-H - oy) / s - vc, 0.1, reach * 4);
    cam.up.copy(up);
    cam.position.copy(center).addScaledVector(dir, reach * 2);
    cam.lookAt(center);
    cam.updateProjectionMatrix();

    const canvas = document.createElement("canvas");
    canvas.width = W;
    canvas.height = H + 34;
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(img, 0, 34);
    ctx.fillStyle = "rgba(255,255,255,0.35)";
    ctx.fillRect(0, 34, W, H);
    // Pass 1: translucent model fill.
    const lines = group.children.filter((o) => o.isLineSegments);
    lines.forEach((o) => (o.visible = false));
    r.render(scene, cam);
    ctx.globalAlpha = 0.4;
    ctx.drawImage(r.domElement, 0, 34);
    ctx.globalAlpha = 1;
    // Pass 2: visible model edges in red over everything.
    lines.forEach((o) => {
        o.visible = true;
        o.material.color.set("#e0102a");
        o.material.opacity = 1;
    });
    group.children.filter((o) => o.isMesh).forEach((o) => (o.material.colorWrite = false));
    r.render(scene, cam);
    // WebGL lines are 1 px; stamp them a few times so they read over the image's own lines.
    const w = Math.max(2, Math.round(Math.max(W, H) / 450));
    for (let dx = 0; dx < w; dx++) for (let dy = 0; dy < w; dy++) ctx.drawImage(r.domElement, dx - (w >> 1), 34 + dy - (w >> 1));
    // Calibration points: blue = picked on the image, red ring = where the model puts them.
    pairs.forEach((p, i) => {
        const [x, y] = [Number(p.px[0]), Number(p.px[1]) + 34];
        ctx.strokeStyle = "#1565ff";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.moveTo(x - 7, y); ctx.lineTo(x + 7, y); ctx.moveTo(x, y - 7); ctx.lineTo(x, y + 7);
        ctx.stroke();
        ctx.strokeStyle = "#e0102a";
        ctx.beginPath();
        ctx.arc(s * Q[i][0] + ox, -(s * Q[i][1] + oy) + 34, 5, 0, Math.PI * 2);
        ctx.stroke();
    });
    ctx.fillStyle = "#222";
    ctx.font = "600 15px system-ui, sans-serif";
    ctx.fillText(title || `Overlay · ${view} · red = model edges`, 10, 22);
    r.dispose();
    for (const o of group.children) {
        o.material?.dispose();
        if (o.isLineSegments) o.geometry.dispose();
    }
    return { data: canvas.toDataURL("image/jpeg", 0.9), scale: s, rotation, residuals };
}
