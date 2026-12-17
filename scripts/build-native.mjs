// Builds the Rust simulation kernels (native/simkern) for the Python runtime and
// copies the library to runtime/lib/native/, where runtime/lib/native.py loads it.
//   node scripts/build-native.mjs              this machine
//   node scripts/build-native.mjs --arch arm64 another CPU (needs that Rust target)
// Without cargo it warns and exits 0: the runtime then uses its numpy code.
// The viewer's mesh.wasm is committed and rebuilt separately (npm run build:wasm).
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
const i = args.indexOf("--arch");
const arch = i >= 0 ? args[i + 1] : process.arch;
const platform = process.platform;

const TRIPLES = {
    "linux-x64": "x86_64-unknown-linux-gnu",
    "linux-arm64": "aarch64-unknown-linux-gnu",
    "darwin-x64": "x86_64-apple-darwin",
    "darwin-arm64": "aarch64-apple-darwin",
    "win32-x64": "x86_64-pc-windows-msvc",
    "win32-arm64": "aarch64-pc-windows-msvc",
};
const FILE = { linux: "libpanda_simkern.so", darwin: "libpanda_simkern.dylib", win32: "panda_simkern.dll" }[platform];
const triple = TRIPLES[`${platform}-${arch}`];

if (spawnSync("cargo", ["--version"], { shell: platform === "win32" }).status !== 0) {
    console.warn("cargo not found: skipping the native simulation kernels (the runtime falls back to numpy).");
    process.exit(0);
}
if (!triple || !FILE) {
    console.warn(`No native kernel target for ${platform}-${arch}: skipping.`);
    process.exit(0);
}
const manifest = path.join(ROOT, "native", "simkern", "Cargo.toml");
const r = spawnSync("cargo", ["build", "--release", "--manifest-path", manifest, "--target", triple], { stdio: "inherit", shell: platform === "win32" });
if (r.status !== 0) {
    console.warn(`Building the native kernels for ${triple} failed: skipping (the runtime falls back to numpy).`);
    process.exit(0);
}
const built = path.join(ROOT, "native", "simkern", "target", triple, "release", FILE);
const dest = path.join(ROOT, "runtime", "lib", "native");
fs.rmSync(dest, { recursive: true, force: true });
fs.mkdirSync(dest, { recursive: true });
fs.copyFileSync(built, path.join(dest, FILE));
console.log(`Native kernels: ${path.relative(ROOT, path.join(dest, FILE))}`);
