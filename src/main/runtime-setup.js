// Installs the Python CAD runtime with uv (https://docs.astral.sh/uv/) on Linux,
// macOS and Windows. A dev checkout runs it from scripts/setup-runtime.mjs (uv
// from PATH, into runtime/py). An installed build runs it from the home screen
// on first launch, with the uv binary shipped in the app's resources, into the
// user's app data: uv-managed Python under runtime/python, the venv in runtime/py.
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

export const PYTHON = "3.13";
export const PACKAGES = ["build123d", "trimesh", "numpy", "scipy", "pillow", "opencv-python-headless", "matplotlib", "manifold3d", "pymupdf", "pypdf", "ezdxf", "gmsh==4.15.2", "scikit-fem==12.0.2", "pyamg==5.4.1", "mujoco==4.1.0", "rainflow==3.3.0", "bd-materials==0.2.6", "rtree==1.4.1",
    // Intel MKL PARDISO: ~10x faster sparse solves. No MKL build for ARM, so those fall back to SuperLU.
    "pypardiso==0.4.7; platform_machine == 'x86_64' or platform_machine == 'AMD64'"];

// Changes when the package list does, so an app update can ask for the new packages.
export const RUNTIME_VERSION = createHash("sha256").update(JSON.stringify([PYTHON, PACKAGES])).digest("hex").slice(0, 12);
const STAMP = ".panda-runtime";

export const venvPython = (pyDir, platform = process.platform) => path.join(pyDir, ...(platform === "win32" ? ["Scripts", "python.exe"] : ["bin", "python"]));

/** { installed, current }: current is false when the runtime predates this app's package list. */
export function runtimeState(pyDir) {
    const installed = fs.existsSync(venvPython(pyDir));
    let stamp = "";
    try {
        stamp = fs.readFileSync(path.join(pyDir, STAMP), "utf8").trim();
    } catch {}
    return { installed, current: installed && stamp === RUNTIME_VERSION };
}

/**
 * Creates or updates the venv and installs PACKAGES. pythonDir, when given, is
 * where uv keeps the interpreter it downloads (installed builds use only that
 * one, never a system Python). onLine(text, step) gets uv's output; step is
 * 1 (Python) or 2 (packages). Rejects with uv's last lines on failure.
 */
export async function installRuntime({ uv = "uv", pyDir, pythonDir = null, onLine = () => {}, signal } = {}) {
    // Installed builds keep their own cache next to the runtime and drop it afterwards.
    const cache = pythonDir ? path.join(path.dirname(pyDir), "uv-cache") : null;
    const env = { ...process.env, UV_NO_PROGRESS: "1" };
    if (pythonDir) Object.assign(env, { UV_PYTHON_INSTALL_DIR: pythonDir, UV_CACHE_DIR: cache, UV_NO_CONFIG: "1" });
    const run = (args, step) =>
        new Promise((resolve, reject) => {
            onLine(`$ uv ${args.join(" ")}`, step);
            const child = spawn(uv, args, { env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
            let tail = "";
            const read = (chunk) => {
                for (const line of chunk.toString().split(/\r?\n/)) {
                    if (!line.trim()) continue;
                    tail = (tail + "\n" + line).slice(-1500);
                    onLine(line, step);
                }
            };
            child.stdout.on("data", read);
            child.stderr.on("data", read);
            const abort = () => child.kill();
            signal?.addEventListener("abort", abort, { once: true });
            child.on("error", (error) => reject(error.code === "ENOENT" ? Error(`uv was not found (${uv}).`) : error));
            child.on("close", (code) => {
                signal?.removeEventListener("abort", abort);
                if (signal?.aborted) reject(Error("Cancelled."));
                else if (code === 0) resolve();
                else reject(Error(tail.trim() || `uv exited with ${code}`));
            });
        });
    fs.mkdirSync(path.dirname(pyDir), { recursive: true });
    const managed = pythonDir ? ["--python-preference", "only-managed"] : [];
    await run(["venv", "--allow-existing", "--python", PYTHON, ...managed, pyDir], 1);
    // Bytecode now: the sandbox mounts the venv read-only, so Python could never cache it
    // and would recompile numpy, scipy and build123d (about 2 s) on every run.
    await run(["pip", "install", "--compile-bytecode", "--python", venvPython(pyDir), ...PACKAGES], 2);
    fs.writeFileSync(path.join(pyDir, STAMP), RUNTIME_VERSION + "\n");
    fs.writeFileSync(path.join(pyDir, BYTECODE_STAMP), RUNTIME_VERSION + "\n");
    // The packages are linked or copied out of the cache; it is only needed again for updates.
    if (cache) fs.rmSync(cache, { recursive: true, force: true });
}

const BYTECODE_STAMP = ".panda-bytecode";

/**
 * Compiles the bytecode of a runtime installed before installRuntime did, and of the
 * shipped runtime/lib when it is writable (a dev checkout). The sandbox mounts both
 * read-only, so without this every Python run compiles numpy, scipy and build123d
 * from source again (about 2 s). Runs once per package list, at low priority.
 */
export function compileRuntime(pyDir, libDir) {
    const stamp = path.join(pyDir, BYTECODE_STAMP);
    try {
        if (fs.readFileSync(stamp, "utf8").trim() === RUNTIME_VERSION) return Promise.resolve(false);
    } catch {}
    const python = venvPython(pyDir);
    if (!fs.existsSync(python)) return Promise.resolve(false);
    const dirs = [pyDir];
    try {
        fs.accessSync(libDir, fs.constants.W_OK);
        dirs.push(libDir);
    } catch {}
    return new Promise((resolve) => {
        const child = spawn(python, ["-m", "compileall", "-q", "-j", "0", ...dirs], { stdio: "ignore", windowsHide: true });
        try {
            os.setPriority(child.pid, 15);
        } catch {}
        child.on("error", () => resolve(false));
        child.on("close", () => {
            // Some packages ship files that never compile (tests for other Pythons): not an error.
            try {
                fs.writeFileSync(stamp, RUNTIME_VERSION + "\n");
            } catch {}
            resolve(true);
        });
    });
}
