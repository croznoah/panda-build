import { MathUtils, Spherical } from "three";

// Orbit around the moving target instead of cutting through it on opposite-face clicks.
// OrbitControls measures angles in Y-up space. Our Z-up viewers look forward along +Y.
export function viewOrbit(controls, target, direction, distance, animate) {
    const camera = controls.object;
    const origin = controls.target.clone();
    const start = new Spherical(controls.getDistance(), controls.getPolarAngle(), controls.getAzimuthalAngle());
    const end = new Spherical().setFromCartesianCoords(direction.x, direction.z, -direction.y).makeSafe();
    if (!direction.x && !direction.y) end.theta = 0;
    const delta = end.theta - start.theta;
    const turn = Math.atan2(Math.sin(delta), Math.cos(delta));
    const zoom = camera.zoom;
    const started = performance.now();
    const duration = animate && !matchMedia("(prefers-reduced-motion: reduce)").matches ? 480 : 0;

    return (now) => {
        const t = duration ? MathUtils.smoothstep(now, started, started + duration) : 1;
        const theta = start.theta + turn * t;
        const phi = MathUtils.lerp(start.phi, end.phi, t);
        const radius = MathUtils.lerp(start.radius, distance, t);
        controls.target.lerpVectors(origin, target, t);
        const horizontal = radius * Math.sin(phi);
        camera.position.set(horizontal * Math.sin(theta), -horizontal * Math.cos(theta), radius * Math.cos(phi)).add(controls.target);
        if (camera.isOrthographicCamera && zoom !== 1) {
            camera.zoom = MathUtils.lerp(zoom, 1, t);
            camera.updateProjectionMatrix();
        }
        return t === 1;
    };
}
