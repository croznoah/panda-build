import * as T from "three";
import { viewOrbit } from "./view-orbit.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";

export const palette = ["#2946bd", "#158dda", "#19bdad", "#e6ce42", "#f38234", "#cc3545"];
export const support = (kind) => ["fixed", "support", "pin", "temperature", "spring", "stop", "impact", "connector"].includes(kind);
const directions = { iso: [1, -1.6, 1], front: [0, -1, 0], back: [0, 1, 0], left: [-1, 0, 0], right: [1, 0, 0], top: [0, 0, 1], bottom: [0, 0, -1] };

export function range(field) {
    const min = Math.min(...field.values);
    const max = Math.max(...field.values);
    const limit = field.name === "Safety factor" ? Math.min(max, Math.max(5, min * 3)) : max;
    return { min, max: limit, capped: limit < max };
}

const label = (x) => Number.isFinite(x) ? String(+x.toPrecision(3)) : "—";

function dispose(group) {
    group.traverse((obj) => {
        obj.geometry?.dispose();
        obj.material?.dispose();
    });
    group.clear();
}

function axis(value) {
    if (Array.isArray(value)) return new T.Vector3(...value).normalize();
    return new T.Vector3().setComponent("XYZ".indexOf(value.at(-1)), value.startsWith("-") ? -1 : 1);
}

export class SimulationView {
    constructor(host, pick) {
        this.host = host;
        this.scene = new T.Scene();
        this.camera = new T.OrthographicCamera();
        this.camera.up.set(0, 0, 1);
        this.renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
        this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
        this.renderer.localClippingEnabled = true;
        this.plane = new T.Plane(new T.Vector3(-1, 0, 0), 0);
        this.section = null;
        const canvas = this.renderer.domElement;
        host.append(canvas);
        this.controls = new OrbitControls(this.camera, canvas);
        this.controls.cursorStyle = "grab";
        this.controls.minZoom = 0.2;
        this.controls.maxZoom = 40;
        this.controls.addEventListener("start", () => (this.tween = null));
        this.controls.addEventListener("change", () => this.render());
        this.scene.add(new T.HemisphereLight(0xffffff, 0xc4ccdd, 1.6));
        const sun = new T.DirectionalLight(0xffffff, 2.2);
        sun.position.set(-2, -4, 6);
        this.scene.add(sun);
        this.objects = new T.Group();
        this.scene.add(this.objects);
        this.resize = new ResizeObserver(() => this.fit());
        this.resize.observe(host);
        const hit = (e) => {
            if (!this.solid) return;
            const b = canvas.getBoundingClientRect();
            const ray = new T.Raycaster();
            ray.setFromCamera({ x: 2 * (e.clientX - b.left) / b.width - 1, y: 1 - 2 * (e.clientY - b.top) / b.height }, this.camera);
            return ray.intersectObject(this.solid, false)[0];
        };
        // Overlay for result pins and the hover readout (styled by the Svelte panel).
        this.overlay = document.createElement("div");
        this.overlay.className = "sim-overlay";
        host.append(this.overlay);
        this.tip = document.createElement("div");
        this.tip.className = "sim-tip";
        this.overlay.append(this.tip);
        this.pins = [];
        let start, queued = null;
        canvas.onpointerdown = (e) => start = [e.clientX, e.clientY];
        canvas.onpointermove = (e) => {
            if (e.buttons) return this.readout();
            if (!this.field) return this.hover(hit(e)?.faceIndex);
            // Throttle value readout to one raycast per frame.
            if (queued) { queued = e; return; }
            queued = e;
            requestAnimationFrame(() => {
                const ev = queued;
                queued = null;
                const h = hit(ev);
                const b = canvas.getBoundingClientRect();
                this.readout(h && { x: ev.clientX - b.left, y: ev.clientY - b.top, value: this.sample(h) });
            });
        };
        canvas.onpointerleave = () => { this.hover(); this.readout(); };
        canvas.onclick = (e) => {
            if (!start || Math.hypot(e.clientX - start[0], e.clientY - start[1]) > 5) return;
            const h = hit(e);
            if (!h) return pick(null);
            const offset = h.faceIndex * 3;
            const indices = this.data.triangles.slice(offset, offset + 3);
            const xyz = new T.Vector3();
            indices.forEach((idx, j) => xyz.addScaledVector(new T.Vector3().fromArray(this.data.points, idx * 3), h.barycoord.getComponent(j)));
            pick({ id: this.data.tags[h.faceIndex], point: xyz.toArray(), value: this.field ? this.sample(h) : 0 });
        };
    }

    sample(h) {
        const offset = h.faceIndex * 3;
        let value = 0;
        for (let j = 0; j < 3; j++) value += this.field.values[this.data.triangles[offset + j]] * h.barycoord.getComponent(j);
        return value;
    }

    readout(at) {
        if (!at || !this.field) return this.tip.classList.remove("on");
        this.tip.textContent = `${label(at.value)} ${this.field.unit}`;
        this.tip.style.transform = `translate(${Math.round(at.x + 14)}px, ${Math.round(at.y - 34)}px)`;
        this.tip.classList.add("on");
    }

    setPins(field, peak) {
        for (const pin of this.pins) pin.el.remove();
        this.pins = [];
        if (!field || !this.data) return;
        // One pin at the governing point: the reported peak if given, else the field's extreme.
        let best = 0;
        if (peak?.point) {
            let d = Infinity;
            for (let i = 0; i < this.data.points.length / 3; i++) {
                const e = (this.data.points[3*i] - peak.point[0])**2 + (this.data.points[3*i+1] - peak.point[1])**2 + (this.data.points[3*i+2] - peak.point[2])**2;
                if (e < d) { d = e; best = i; }
            }
        } else field.values.forEach((v, i) => { if (field.reverse ? v < field.values[best] : v > field.values[best]) best = i; });
        const value = peak?.value ?? field.values[best];
        const el = document.createElement("div");
        el.className = "sim-pin";
        el.innerHTML = `<span>${peak?.label || (field.reverse ? "Min" : "Max")} <b></b></span><i></i>`;
        el.querySelector("b").textContent = `${label(value)} ${peak?.unit ?? field.unit}`;
        this.overlay.append(el);
        this.pins.push({ el, index: best });
    }

    placePins() {
        if (!this.pins.length || !this.solid) return;
        const w = this.host.clientWidth, h = this.host.clientHeight;
        const ray = new T.Raycaster();
        for (const pin of this.pins) {
            const p = new T.Vector3().fromArray(this.data.points, pin.index * 3);
            if (this.field?.vector && this.pinScale) p.addScaledVector(new T.Vector3().fromArray(this.field.vector, pin.index * 3), this.pinScale);
            p.applyMatrix4(this.objects.matrixWorld);
            const clipped = this.section && this.plane.distanceToPoint(p) < 0;
            const ndc = p.clone().project(this.camera);
            // Dim the pin when the point is hidden behind the part.
            ray.setFromCamera({ x: ndc.x, y: ndc.y }, this.camera);
            ray.params.Mesh = {};
            const first = ray.intersectObject(this.solid, false).find((x) => !this.section || this.plane.distanceToPoint(x.point) >= 0);
            const hidden = first && first.point.distanceTo(p) > this.radius * 0.02 && first.distance < ray.ray.origin.distanceTo(p);
            pin.el.style.transform = `translate(${Math.round((ndc.x + 1) / 2 * w)}px, ${Math.round((1 - ndc.y) / 2 * h)}px)`;
            pin.el.classList.toggle("hidden", !!hidden);
            pin.el.style.display = clipped ? "none" : "";
        }
    }

    hover(index) {
        const tag = this.data?.tags[index];
        if (!this.solid || this.field || tag === this.hovered) return;
        this.hovered = tag;
        const a = this.solid.geometry.attributes.color;
        a.array.set(this.baseColors);
        if (tag) {
            const color = new T.Color("#67bcff");
            this.data.tags.forEach((id, i) => {
                if (id === tag) for (let j = 0; j < 3; j++) color.toArray(a.array, i * 9 + j * 3);
            });
        }
        a.needsUpdate = true;
        this.render();
    }

    fit(legendHeight = this.legendHeight || 0) {
        this.legendHeight = legendHeight;
        const w = this.host.clientWidth, h = this.host.clientHeight;
        if (!w || !h || !this.radius) return;
        // Frame the part above playback while keeping the whole canvas available for orbiting.
        const inset = Math.min(legendHeight, h * 0.48);
        const unit = this.radius * 1.24 / Math.min(w, h * 0.74, h - inset - Math.min(95, h * 0.24));
        this.renderer.setSize(w, h);
        Object.assign(this.camera, { left: -w * unit, right: w * unit, top: h * unit, bottom: -h * unit, near: this.radius / 1000, far: this.radius * 30 });
        this.camera.setViewOffset(w, h, 0, inset / 2, w, h);
        this.render();
    }

    view(name, animate = true) {
        if (!this.center) return;
        cancelAnimationFrame(this.orbitFrame);
        this.tween = viewOrbit(this.controls, this.center, new T.Vector3(...directions[name]), this.radius * 5, animate);
        const step = (now) => {
            if (!this.tween) return;
            const done = this.tween(now);
            if (!this.controls.update()) this.render();
            if (done) this.tween = null;
            else this.orbitFrame = requestAnimationFrame(step);
        };
        step(performance.now());
        if (!animate) this.fit();
    }

    // Keep one outgoing frame while replacing the mesh, including across different runs.
    fadePrevious() {
        this.previous?.remove();
        if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
        const canvas = this.renderer.domElement;
        const frame = document.createElement("canvas");
        frame.width = canvas.width;
        frame.height = canvas.height;
        frame.style.cssText = "position:absolute;inset:0;pointer-events:none;background:var(--viewer-bg)";
        // WebGL clears its drawing buffer after presentation.
        this.renderer.render(this.scene, this.camera);
        frame.getContext("2d").drawImage(canvas, 0, 0);
        canvas.after(frame);
        this.previous = frame;
        frame.animate([{opacity:1}, {opacity:0}], {duration:260, easing:"ease-in-out"}).onfinish = () => {
            frame.remove();
            if (this.previous === frame) this.previous = null;
        };
    }

    show(data, conditions, selected, field, wire, theme, deform, marker, progress) {
        this.seek = null;
        const reset = this.data?.revision !== data?.revision;
        this.data = data;
        this.shell = !!data?.shell;
        this.field = field;
        this.hovered = null;
        dispose(this.objects);
        this.solid = null;
        this.pinScale = 0;
        this.readout();
        if (!data) return this.render();
        const g = new T.BufferGeometry();
        const coords = new Float32Array(data.triangles.length * 3);
        const colors = new Float32Array(coords.length);
        const ramp = palette.map((c) => new T.Color(c));
        if (field?.reverse) ramp.reverse();
        const limits = field && range(field);
        const paint = new Map(conditions.map((c) => [c.face, new T.Color(support(c.kind) ? "#1baf83" : "#f38b38")]));
        if (selected) paint.set(selected, new T.Color("#46adff"));
        const base = new T.Color(theme || "#7d8fae").lerp(new T.Color("#dce5f0"), 0.45);
        let peak = 0;
        data.triangles.forEach((idx, i) => {
            for (let j = 0; j < 3; j++) coords[3*i+j] = data.points[3*idx+j];
            let color = paint.get(data.tags[Math.floor(i/3)]) || base;
            if (field) {
                const t = Math.min(1, (field.values[idx] - limits.min) / (limits.max - limits.min || 1)) * (ramp.length - 1);
                const k = Math.min(ramp.length - 2, Math.floor(t));
                color = ramp[k].clone().lerp(ramp[k+1], t-k);
                if (field.vector) peak = Math.max(peak, Math.hypot(...field.vector.slice(3*idx, 3*idx+3)));
            }
            color.toArray(colors, i*3);
        });
        this.baseColors = colors.slice();
        g.setAttribute("position", new T.BufferAttribute(coords.slice(), 3));
        g.setAttribute("color", new T.BufferAttribute(colors, 3));
        g.computeVertexNormals();
        g.computeBoundingSphere();
        this.center = g.boundingSphere.center.clone();
        this.radius = g.boundingSphere.radius;
        // CAD face boundaries stay visible even if adjacent faces have near-identical values.
        const sides = new Map();
        const uses = new Map();
        const edges = [];
        for (let i = 0; i < data.triangles.length; i++) {
            const a = data.triangles[i], b = data.triangles[i % 3 === 2 ? i - 2 : i + 1];
            const key = Math.min(a,b) * data.points.length + Math.max(a,b);
            const id = data.tags[Math.floor(i / 3)];
            if (sides.has(key) && sides.get(key) !== id) edges.push(a, b);
            else sides.set(key, id);
            if (data.shell) uses.set(key, uses.has(key) ? null : [a, b]);
        }
        // Thin-wall shells: outline the free edges too, they are the part's silhouette.
        for (const pair of uses.values()) if (pair) edges.push(...pair);
        const outline = new T.BufferGeometry();
        outline.setAttribute("position", new T.Float32BufferAttribute(data.points, 3));
        outline.setIndex(edges);
        this.objects.add(new T.LineSegments(outline, new T.LineBasicMaterial({color: "#162243", transparent: true, opacity: 0.62})));
        const Material = field ? T.MeshLambertMaterial : T.MeshStandardMaterial;
        this.scene.children[0].intensity = field ? 2.65 : 1.6;
        this.scene.children[1].intensity = field ? 1.1 : 2.2;
        this.solid = new T.Mesh(g, new Material({ vertexColors: true, side: T.DoubleSide, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 }));
        this.objects.add(this.solid);
        // Cut faces show the inside of the shell in a flat neutral tone.
        this.cap = new T.Mesh(g, new T.MeshBasicMaterial({ color: "#8d97aa", side: T.BackSide }));
        this.objects.add(this.cap);
        if (wire) this.objects.add(new T.Mesh(g, new T.MeshBasicMaterial({ wireframe: true, transparent: true, opacity: 0.24, color: "#16203f" })));
        if (deform && (field?.vector || field?.mechanism)) {
            // Undeformed ghost behind the exaggerated or moving shape.
            const ghost = new T.BufferGeometry();
            ghost.setAttribute("position", new T.BufferAttribute(coords.slice(), 3));
            this.objects.add(new T.Mesh(ghost, new T.MeshBasicMaterial({ color: "#7d8fae", transparent: true, opacity: 0.13, depthWrite: false, side: T.DoubleSide })));
            const edges0 = new T.BufferGeometry();
            edges0.setAttribute("position", new T.Float32BufferAttribute(data.points.slice(), 3));
            edges0.setIndex(edges);
            this.objects.add(new T.LineSegments(edges0, new T.LineBasicMaterial({ color: "#162243", transparent: true, opacity: 0.16 })));
        }
        this.clip();
        this.setPins(field, marker);
        if (!field) {

            for (const c of conditions) {
                const face = data.faces.find((f) => f.id === c.face);
                if (support(c.kind) || ["heat", "convection", "radiation"].includes(c.kind) || (!face && c.kind !== "gravity")) continue;
                if (c.kind === "mass") {
                    // A carried object: a ball at its centre of mass, tied to the face that holds it.
                    const at = new T.Vector3(...(c.center || face.center));
                    const ball = new T.Mesh(new T.SphereGeometry(this.radius * 0.07, 24, 16),
                        new T.MeshStandardMaterial({ color: "#ef7225", roughness: 0.45, transparent: true, opacity: 0.85 }));
                    ball.position.copy(at);
                    this.objects.add(ball);
                    const tie = new T.BufferGeometry().setFromPoints([at, new T.Vector3(...face.center)]);
                    const line = new T.Line(tie, new T.LineDashedMaterial({ color: "#ef7225", dashSize: this.radius * 0.03, gapSize: this.radius * 0.02 }));
                    line.computeLineDistances();
                    this.objects.add(line);
                    continue;
                }
                if (c.kind !== "pressure" && c.axis == null) continue;
                const dir = c.kind === "pressure" ? new T.Vector3(...face.normal).negate() : axis(c.axis);
                if (c.value < 0) dir.negate();
                const tip = face ? new T.Vector3(...face.center) : this.center.clone().addScaledVector(dir, -this.radius);
                const len = this.radius * 0.48;
                if (c.kind === "torque") {
                    const ring = new T.Mesh(new T.TorusGeometry(len*0.55, len*0.023, 8, 48, Math.PI*1.6), new T.MeshBasicMaterial({ color: "#ef7225" }));
                    ring.position.copy(tip);
                    ring.quaternion.setFromUnitVectors(new T.Vector3(0, 0, 1), dir);
                    this.objects.add(ring);
                }
                const start = face && dir.dot(new T.Vector3(...face.normal)) > 0 ? tip : tip.addScaledVector(dir, -len);
                this.objects.add(new T.ArrowHelper(dir, start, len, 0xef7225, len*0.3, len*0.17));
            }
        }
        if (reset) this.view("iso", false);
        this.objects.position.set(0,0,0);
        this.objects.quaternion.identity();
        // Reuse geometry while scrubbing. Only the pose and vertex buffers change.
        this.seek = (fraction) => {
            if (field?.motion && deform) {
                const { axis, pivot, angles } = field.motion;
                const sample = fraction * (angles.length - 1);
                const index = Math.floor(sample);
                const angle = T.MathUtils.lerp(angles[index], angles[Math.ceil(sample)], sample - index);
                const center = new T.Vector3(...pivot);
                this.objects.quaternion.setFromAxisAngle(new T.Vector3(...axis), angle);
                this.objects.position.copy(center).sub(center.clone().applyQuaternion(this.objects.quaternion));
            }
            if (field?.mechanism && deform) {
                // Rigid-body poses per sampled time: each body has a 3x4 [R|t] in mm.
                const { nodes, frames } = field.mechanism;
                const duration = frames.at(-1).time || 1;
                const t = fraction * duration;
                const pose = frames.find((f) => f.time >= t)?.pose || frames.at(-1).pose;
                const move = (src, dst, n, i) => {
                    const [r0, r1, r2] = pose[nodes[n]];
                    const x = src[3*n], y = src[3*n+1], z = src[3*n+2];
                    dst[i] = r0[0]*x + r0[1]*y + r0[2]*z + r0[3];
                    dst[i+1] = r1[0]*x + r1[1]*y + r1[2]*z + r1[3];
                    dst[i+2] = r2[0]*x + r2[1]*y + r2[2]*z + r2[3];
                };
                const pos = g.attributes.position;
                data.triangles.forEach((n, i) => move(data.points, pos.array, n, 3*i));
                const lines = outline.attributes.position;
                for (let n = 0; n < data.points.length / 3; n++) move(data.points, lines.array, n, 3*n);
                pos.needsUpdate = lines.needsUpdate = true;
                g.computeBoundingSphere();
            }
            if (field?.vector && deform && peak) {
                const scale = this.radius * 0.18 / peak * fraction;
                this.pinScale = scale;
                const pos = g.attributes.position;
                for (let i = 0; i < coords.length; i++) pos.array[i] = coords[i] + field.vector[data.triangles[Math.floor(i/3)]*3 + i%3] * scale;
                const lines = outline.attributes.position;
                for (let i = 0; i < data.points.length; i++) lines.array[i] = data.points[i] + field.vector[i] * scale;
                lines.needsUpdate = true;
                pos.needsUpdate = true;
                g.computeBoundingSphere();
            }
            this.render();
        };
        this.seek(progress);
    }

    /** Section plane normal to axis ("X", "Y", "Z" or null) at fraction t of the part's extent. */
    setSection(axisName, t = 0.5) {
        this.section = axisName ? { axis: axisName, t } : null;
        this.clip();
        this.render();
    }

    clip() {
        let planes = [];
        if (this.section && this.solid) {
            const i = "XYZ".indexOf(this.section.axis);
            const box = new T.Box3().setFromBufferAttribute(this.solid.geometry.attributes.position);
            const at = box.min.getComponent(i) + (box.max.getComponent(i) - box.min.getComponent(i)) * this.section.t;
            // Remove the half facing the camera so the cut face is visible.
            const side = this.camera.position.getComponent(i) > at ? -1 : 1;
            this.plane.normal.set(0, 0, 0).setComponent(i, side);
            this.plane.constant = -side * at;
            planes = [this.plane];
        }
        if (this.cap) {
            // Shells have no inside: keep both sides lit and skip the cut-face cap.
            this.cap.visible = planes.length > 0 && !this.shell;
            this.solid.material.side = planes.length && !this.shell ? T.FrontSide : T.DoubleSide;
        }
        this.objects.traverse((obj) => {
            if (obj.material && !(obj instanceof T.ArrowHelper) && obj.parent === this.objects) {
                obj.material.clippingPlanes = planes;
                obj.material.needsUpdate = true;
            }
        });
    }

    render() {
        this.renderer.render(this.scene, this.camera);
        this.placePins();
    }

    dispose() {
        cancelAnimationFrame(this.orbitFrame);
        this.seek = null;
        this.previous?.remove();
        this.resize.disconnect();
        this.controls.dispose();
        dispose(this.scene);
        this.renderer.dispose();
        this.renderer.domElement.remove();
        this.overlay.remove();
    }
}
