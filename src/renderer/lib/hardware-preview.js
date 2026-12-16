import { catalogShape } from "./catalog-preview.js";
import * as T from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

const tau = 2 * Math.PI;

// Y is the shaft axis. Older assemblies only have the human-readable spec.
export function hardwareModel(row) {
    // Sizes and finishes come from the whole text. What the item is comes from its
    // name only, so a motor whose spec mentions its M3 screws is not drawn as a screw.
    const text = (row.name + " " + (row.spec || "")).toLowerCase().replaceAll("×", "x");
    const kind = row.name.toLowerCase();
    const size = row.dimensions;
    const metric = text.match(/\bm(\d+(?:\.\d+)?)(?:\s*x\s*(\d+(?:\.\d+)?))?(?:\s*x\s*(\d+(?:\.\d+)?))?/);
    const d = size.thread || +metric?.[1] || 3;
    const length = size.length || +metric?.[3] || +metric?.[2] || d * 4;
    const group = new T.Group();
    const material = (color, roughness = 0.32, metalness = 0.92) =>
        new T.MeshStandardMaterial({ color, roughness, metalness, side: T.DoubleSide });
    const steel = material(/black|oxide/.test(text) ? 0x45464c : /brass/.test(text) ? 0xedb754 : 0xbfc6d0);
    const dark = material(0x22242a, 0.49, 0.35);
    const add = (geometry, y = 0, mat = steel) => {
        const mesh = new T.Mesh(geometry, mat);
        mesh.position.y = y;
        group.add(mesh);
        return mesh;
    };
    function ring(outer, inner, height, y = 0, mat = steel, sides = 96) {
        const b = Math.min(height * 0.09, (outer - inner) * 0.14, outer * 0.045);
        const h = height / 2;
        const profile =
            inner === 0
                ? [
                      [0, -h],
                      [outer - b, -h],
                      [outer, -h + b],
                      [outer, h - b],
                      [outer - b, h],
                      [0, h],
                  ]
                : [
                      [inner, -h + b],
                      [inner + b, -h],
                      [outer - b, -h],
                      [outer, -h + b],
                      [outer, h - b],
                      [outer - b, h],
                      [inner + b, h],
                      [inner, h - b],
                      [inner, -h + b],
                  ];
        add(
            new T.LatheGeometry(
                profile.map(([x, y]) => new T.Vector2(x, y)),
                sides,
            ),
            y,
            mat,
        );
    }
    const family = row.family;
    const matches = (id, pattern) => (family ? family === id : pattern.test(kind));
    if (family && catalogShape(family, size, { add, ring, material, dark, steel })) {
        // The remaining generators also support free-text declarations.
    } else if (matches("bearing.radial", /bearing/)) {
        const r = (size.diameter || 22) / 2,
            b = (size.bore || r * 0.73) / 2,
            h = size.width || r * 0.64;
        const lip = (r - b) * 0.23;
        ring(r, r - lip, h);
        ring(b + lip, b, h);
        if (/rs|zz|shield|seal/.test(text)) ring(r - lip, b + lip, h * 0.89, 0, /rs|seal/.test(text) ? dark : steel);
        else {
            for (let i = 0; i < 8; i++) {
                const a = (tau * i) / 8,
                    radius = (r + b) / 2;
                add(new T.SphereGeometry(lip * 1.17, 32, 20)).position.set(radius * Math.cos(a), 0, radius * Math.sin(a));
            }
        }
    } else if (matches("washer.flat", /washer/) || family === "washer.fender") {
        ring((size.diameter || d * 2.3) / 2, (size.bore || d * 1.07) / 2, size.width || d * 0.17);
    } else if (matches("nut.hex", /\bnuts?\b/) || family === "nut.thin" || family === "nut.coupling") {
        const r = (size.flats || d * 1.8) / Math.sqrt(3);
        const shape = new T.Shape();
        for (let i = 0; i <= 6; i++) {
            const a = (tau * i) / 6;
            shape[i ? "lineTo" : "moveTo"](r * Math.cos(a), r * Math.sin(a));
        }
        const hole = new T.Path();
        hole.absarc(0, 0, d * 0.45, 0, tau, true);
        shape.holes.push(hole);
        const h = size.width || d * 0.8;
        add(
            new T.ExtrudeGeometry(shape, {
                depth: h * 0.9,
                bevelSize: d * 0.035,
                bevelThickness: h * 0.05,
                bevelSegments: 3,
                curveSegments: 32,
            }).rotateX(-Math.PI / 2),
            -h * 0.45,
        );
        for (let i = -2; i <= 2; i++) ring(d * 0.46, d * 0.41, h * 0.12, (h * i) / 6);
    } else if (matches("insert.heat_set", /insert/) || family === "insert.press_fit") {
        const brass = material(0xdca14c);
        const r = (size.diameter || d * 1.5) / 2,
            h = size.length || size.width || +metric?.[2] || d * 1.7;
        ring(r * 0.85, d * 0.43, h, 0, brass);
        for (const sign of [-1, 1]) {
            ring(r * 0.96, r * 0.84, h * 0.36, sign * h * 0.27, brass);
            for (let i = 0; i < 34; i++) {
                const ridge = new T.BoxGeometry(r * 0.105, h * 0.37, r * 0.09);
                ridge
                    .rotateZ(sign * 0.29)
                    .translate(0, 0, r * 0.96)
                    .rotateY((i * tau) / 34);
                add(ridge, sign * h * 0.27, brass);
            }
        }
    } else if (matches("magnet.disc", /magnet/) && (family || !/block|rectang|cube/.test(kind))) {
        const disc = text.match(/([\d.]+)\s*x\s*([\d.]+)/);
        ring((size.diameter || +disc?.[1] || 6) / 2, (size.bore || 0) / 2, size.width || +disc?.[2] || 3);
    } else if (family ? family.startsWith("screw.") || family === "bolt.hex" : /screw|bolt/.test(kind)) {
        const flat = family ? family === "screw.countersunk" : /countersunk|flat head|10642/.test(text);
        const hex = matches("bolt.hex", /hex (head|bolt)/);
        const set = matches("screw.set", /grub|set screw/);
        const shoulder = family === "screw.shoulder";
        const socketHead = size.key && ["screw.socket_head", "screw.low_head", "screw.flange"].includes(family);
        const r = (size.head || d * (flat ? 2 : 1.8)) / 2;
        const h = flat ? r - d / 2 : size.height || d;
        const shaft = shoulder ? size.stud : flat ? Math.max(d * 0.1, length - h) : length;
        const pitch = size.pitch || d / 6;
        const core = Math.max(d * 0.33, d / 2 - pitch * 0.55);
        ring(core, 0, shaft, -shaft / 2);
        // A helical triangular ridge, capped in complexity for very long screws.
        const turns = Math.min(100, Math.max(0.01, shaft / pitch - 0.9)),
            steps = Math.ceil(turns * 36);
        const vertices = [],
            indices = [];
        for (let i = 0; i <= steps; i++) {
            const a = (turns * tau * i) / steps;
            for (const offset of [-1, 0, 1]) {
                const radius = offset ? core : d / 2;
                vertices.push(
                    radius * Math.cos(a),
                    -Math.min(shaft, ((turns * i) / steps + 0.45 - offset * 0.45) * pitch),
                    radius * Math.sin(a),
                );
            }
            const j = i * 3;
            if (i) indices.push(j - 3, j, j - 2, j, j + 1, j - 2, j - 2, j + 1, j - 1, j + 1, j + 2, j - 1);
        }
        const thread = new T.BufferGeometry();
        thread.setAttribute("position", new T.Float32BufferAttribute(vertices, 3));
        thread.setIndex(indices);
        thread.computeVertexNormals();
        add(thread);
        if (shoulder) {
            for (const child of group.children) child.position.y -= length;
            ring(size.diameter / 2, 0, length, -length / 2);
        }
        if (family === "screw.flange") ring(size.flange / 2, 0, size.lip, size.lip / 2);
        if (family === "screw.thumb") {
            ring(r * 0.96, 0, h, h / 2);
            for (let i = 0; i < 48; i++)
                add(new T.BoxGeometry(r * 0.075, h * 0.88, r * 0.065).translate(0, 0, r * 0.965).rotateY((i * tau) / 48), h / 2);
        } else if (socketHead) {
            // Extrude an actual hex recess above a solid base.
            const outer = new T.Shape();
            outer.absarc(0, 0, r, 0, tau, false);
            const socket = new T.Path();
            for (let i = 0; i <= 6; i++) {
                const angle = (-i * tau) / 6;
                const radius = size.key / Math.sqrt(3);
                socket[i ? "lineTo" : "moveTo"](radius * Math.cos(angle), radius * Math.sin(angle));
            }
            outer.holes.push(socket);
            ring(r, 0, h * 0.47, h * 0.235);
            const top = new T.ExtrudeGeometry(outer, {
                depth: h * 0.5,
                bevelSize: h * 0.015,
                bevelThickness: h * 0.015,
                bevelSegments: 3,
                curveSegments: 48,
            });
            add(top.rotateX(-Math.PI / 2), h * 0.485);
            add(new T.CylinderGeometry(size.key / Math.sqrt(3), size.key / Math.sqrt(3), h * 0.01, 6).rotateY(Math.PI / 6), h * 0.47, dark);
        } else if (flat) add(new T.CylinderGeometry(r, d / 2, h, 96), h / 2);
        else if (family === "screw.button_head" || family === "screw.pan_head") {
            add(new T.SphereGeometry(r, 64, 24, 0, Math.PI * 2, 0, Math.PI / 2), h * 0.3).scale.y = (h * 0.7) / r;
            ring(r, 0, h * 0.3, h * 0.15);
        } else if (!set) ring(r, 0, h, h / 2, steel, hex ? 6 : 96);
        if (family === "screw.pan_head") {
            for (const angle of [0, Math.PI / 2]) add(new T.BoxGeometry(r, h * 0.2, r * 0.19).rotateY(angle), h * 0.91, dark);
        } else if (!hex && family !== "screw.thumb" && !socketHead) {
            const key = size.key || d * (set ? 0.52 : 0.82);
            add(new T.CylinderGeometry(key / Math.sqrt(3), key / 2, d * 0.01, 6), set ? 0 : h, dark);
        }
    } else return null;
    const bounds = new T.Box3().setFromObject(group);
    const centre = bounds.getCenter(new T.Vector3());
    for (const child of group.children) child.position.sub(centre);
    group.scale.setScalar(1 / bounds.getBoundingSphere(new T.Sphere()).radius);
    return group;
}

// One offscreen WebGL context per open list. Each card keeps just a 2D bitmap.
export function studio() {
    const renderer = new T.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setSize(640, 360);
    renderer.toneMapping = T.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 0.85;
    const scene = new T.Scene();
    const room = new RoomEnvironment();
    const pmrem = new T.PMREMGenerator(renderer);
    const env = pmrem.fromScene(room, 0.02);
    room.dispose();
    pmrem.dispose();
    scene.environment = env.texture;
    scene.environmentIntensity = 0.85;
    const light = new T.DirectionalLight(0xffffff, 1.2);
    light.position.set(-3, 5, 2);
    scene.add(light);
    const camera = new T.OrthographicCamera(-1.8, 1.8, 1.0125, -1.0125, 0.1, 10);
    camera.position.z = 4;
    return {
        draw(canvas, model) {
            scene.add(model);
            renderer.render(scene, camera);
            scene.remove(model);
            const ctx = canvas.getContext("2d");
            ctx.clearRect(0, 0, canvas.width, canvas.height);
            ctx.drawImage(renderer.domElement, 0, 0);
        },
        dispose() {
            env.dispose();
            renderer.dispose();
            renderer.forceContextLoss();
        },
    };
}
