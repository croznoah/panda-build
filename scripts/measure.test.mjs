import test from "node:test";
import assert from "node:assert/strict";
import * as THREE from "three";
import { Viewer } from "../src/renderer/lib/viewer.js";
import { formatLength, lengthUnits, measureBetween } from "../src/renderer/lib/measure.js";

test("measurement previews use click snapping and clear on misses, drags and exit", () => {
    const el = Object.assign(new EventTarget(), {
        style: {}, clientWidth: 200, clientHeight: 200,
        getBoundingClientRect: () => ({ left: 0, top: 0, width: 200, height: 200 }),
    });
    const camera = new THREE.PerspectiveCamera(90, 1, 1, 500);
    camera.position.z = 100;
    camera.updateMatrixWorld();
    const group = new THREE.Group();
    group.add(new THREE.Mesh(new THREE.PlaneGeometry(100, 100)));
    const view = Object.assign(Object.create(Viewer.prototype), {
        camera, group, renderer: { domElement: el }, controls: new THREE.EventDispatcher(),
    });
    const clicks = [];
    let hover;
    view.setMeasuring(true, (hit) => clicks.push(hit), (hit) => (hover = hit));
    const pointer = (type, x, y) => {
        el.dispatchEvent(Object.assign(new Event("pointer" + type), { clientX: x, clientY: y, button: 0 }));
        view.measureHandlers?.update();
    };
    pointer("move", 100, 100);
    assert.equal(hover.snapped, false);
    pointer("down", 100, 100);
    pointer("up", 100, 100);
    pointer("move", 146, 54);
    assert.equal(hover.snapped, true);
    assert.deepEqual(hover.point, [50, 50, 0]);
    assert.ok(!("wall" in hover));
    const preview = measureBetween(clicks[0], hover);
    pointer("down", 146, 54);
    pointer("up", 146, 54);
    assert.deepEqual(measureBetween(...clicks), preview);

    pointer("move", 1, 1);
    assert.equal(hover, null);
    pointer("down", 100, 100);
    pointer("up", 120, 120);
    assert.equal(clicks.length, 2);
    assert.ok(hover);
    pointer("leave");
    assert.equal(hover, null);
    view.setMeasuring(false);
    pointer("down", 100, 100);
    pointer("up", 100, 100);
    assert.equal(clicks.length, 2);
});

test("length units convert directly from model millimetres", () => {
    const formatted = (distance) => Object.fromEntries(lengthUnits.map((u) => [u.symbol, formatLength(distance, u)]));
    assert.deepEqual(formatted(304.8), { mm: "304.8", cm: "30.48", m: "0.3048", in: "12", ft: "1" });
    assert.deepEqual(formatted(47.65), { mm: "47.65", cm: "4.765", m: "0.04765", in: "1.876", ft: "0.1563" });
});
