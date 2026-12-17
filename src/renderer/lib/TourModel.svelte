<script>
    import { onMount } from "svelte";
    import * as T from "three";
    import { OrbitControls } from "three/addons/controls/OrbitControls.js";
    import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
    import { gearPair } from "./tour-gears.js";
    import { hardwareModel } from "./hardware-preview.js";
    import { palette } from "./simulation-view.js";
    import { RotateCcw } from "@lucide/svelte";

    let { sample, limit, mode, field, separation, angle, selected } = $props();
    let host, reset;
    let unavailable = $state(false);
    let gears = $state.raw(null);
    let scene = $state.raw(null);
    const colors = palette.map(c => new T.Color(c));

    function armGeometry(data, plot) {
        const geometry = new T.BufferGeometry();
        geometry.setAttribute("position", new T.Float32BufferAttribute(data.points, 3));
        geometry.setIndex(data.triangles);
        if (plot) {
            const values = data[plot];
            const rgb = values.flatMap(value => {
                const n = value / limit * (colors.length - 1);
                const i = Math.min(Math.floor(n), colors.length - 2);
                return colors[i].clone().lerp(colors[i + 1], n - i).toArray();
            });
            geometry.setAttribute("color", new T.Float32BufferAttribute(rgb, 3));
        }
        return geometry;
    }

    function dispose(root) {
        root.traverse(o => {
            o.geometry?.dispose();
            o.material?.dispose();
        });
    }

    onMount(() => {
        let renderer;
        try { renderer = new T.WebGLRenderer({ alpha: true, antialias: true }); }
        catch { unavailable = true; return; }
        renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
        host.append(renderer.domElement);
        const world = new T.Scene();
        const room = new RoomEnvironment();
        const pmrem = new T.PMREMGenerator(renderer);
        const env = pmrem.fromScene(room);
        world.environment = env.texture;
        room.dispose();
        pmrem.dispose();
        const sun = new T.DirectionalLight(0xffffff, 1.8);
        sun.position.set(-30, -50, 100);
        world.add(sun, new T.HemisphereLight(0xffffff, 0x9aa6c5, 1));
        const camera = new T.OrthographicCamera(-70, 70, 50, -50, 1, 1000);
        camera.up.set(0, 0, 1);
        const orbit = new OrbitControls(camera, renderer.domElement);
        orbit.enablePan = false;
        orbit.minZoom = 0.7;
        orbit.maxZoom = 3;
        const render = () => renderer.render(world, camera);
        orbit.addEventListener("change", render);
        const fit = () => {
            const w = host.clientWidth, h = host.clientHeight;
            if (!w || !h) return;
            renderer.setSize(w, h);
            camera.top = 70 * h / w;
            camera.bottom = -camera.top;
            camera.updateProjectionMatrix();
            render();
        };
        const observer = new ResizeObserver(fit);
        observer.observe(host);
        fit();
        reset = () => {
            const focus = mode === "research";
            orbit.target.set(focus ? 39 : 0, 0, mode === "hardware" || mode === "assembly" ? 9 : 0);
            camera.position.copy(orbit.target).add(new T.Vector3(-80, -160, 138));
            camera.zoom = focus ? 3 : mode === "motion" ? 0.92 : 1;
            camera.updateProjectionMatrix();
            orbit.update();
            render();
        };
        const bearing = hardwareModel({name:"608-2RS bearing", dimensions:{diameter:22, bore:8, width:7}});
        const screw = hardwareModel({name:"M4 socket screw", family:"screw.socket_head",
            dimensions:{thread:4, length:16, pitch:0.7, key:3, head:7, height:4}});
        // Hardware previews are normalized to unit radius. Restore millimetres for the assembly.
        bearing.scale.setScalar(1);
        screw.scale.setScalar(1);
        bearing.rotation.x = screw.rotation.x = Math.PI / 2;
        bearing.position.x = 39;
        const screws = new T.Group();
        for (const x of [-49, -36]) for (const y of [-10, 10]) {
            const copy = screw.clone();
            copy.position.set(x, y, -2);
            screws.add(copy);
        }
        world.add(bearing, screws);
        scene = { world, render, bearing, screws };
        return () => {
            observer.disconnect();
            orbit.dispose();
            dispose(world);
            env.dispose();
            renderer.dispose();
        };
    });

    $effect(() => {
        if (!scene) return;
        if (mode === "motion") {
            const pair = gearPair();
            scene.world.add(pair.pinion, pair.wheel);
            gears = pair;
            reset();
            return () => {
                scene.world.remove(pair.pinion, pair.wheel);
                dispose(pair.pinion);
                dispose(pair.wheel);
                gears = null;
            };
        }
        const plot = mode === "study" || mode === "history";
        const geometry = armGeometry(sample, plot && field);
        const material = plot
            ? new T.MeshBasicMaterial({ vertexColors: true, side: T.DoubleSide })
            : new T.MeshStandardMaterial({ color: 0x287a94, metalness: 0.52, roughness: 0.38, flatShading: true, side: T.DoubleSide });
        const part = new T.Mesh(geometry, material);
        part.add(new T.LineSegments(new T.EdgesGeometry(geometry, 32),
            new T.LineBasicMaterial({color:0x12324a, transparent:true, opacity:plot ? 0.38 : 0.58})));
        part.visible = mode !== "research";
        scene.world.add(part);
        reset();
        return () => { scene.world.remove(part); dispose(part); };
    });

    $effect(() => {
        if (!scene) return;
        const { bearing, screws, render } = scene;
        if (mode === "motion" && gears) {
            gears.pinion.rotation.z = angle * Math.PI / 180;
            gears.wheel.rotation.z = Math.PI / 40 - gears.pinion.rotation.z / 2;
        }
        const hardware = mode === "hardware";
        bearing.visible = ["welcome", "research", "assembly", "hardware"].includes(mode);
        screws.visible = bearing.visible && mode !== "research";
        bearing.position.z = mode === "assembly" ? separation : hardware && selected === "Bearing" ? 24 : 0;
        screws.position.z = mode === "assembly" ? separation : hardware && selected === "Screws" ? 26 : 0;
        render();
    });
</script>

<div class="viewport" bind:this={host}></div>
{#if unavailable}
    <p>3D preview unavailable. You can still explore the examples below.</p>
{:else}
    <button class="icon-btn" title="Reset view" aria-label="Reset view" onclick={() => reset()}><RotateCcw size={16}/></button>
{/if}

<style>
    .viewport { position:absolute; inset:0; cursor:grab; }
    .viewport:active { cursor:grabbing; }
    button { position:absolute; right:12px; top:12px; background:var(--surface); }
    p { position:absolute; top:30%; padding:24px; }
</style>
