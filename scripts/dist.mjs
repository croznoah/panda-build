// Builds the installers for this computer's OS into release/:
//   Linux    AppImage, .deb, .rpm      macOS   .dmg, .zip      Windows   .exe (NSIS)
// Each OS has to be built on that OS (native modules, macOS disk images), so
// GitHub Actions builds all three on a tag (.github/workflows/release.yml, started
// by npm run release). Run this one to try a build locally:
//   npm run dist                  this machine's OS and CPU
//   npm run dist -- --arch arm64  another CPU, where the OS can build it
//   npm run dist -- --publish     upload to the GitHub release draft (CI; needs GH_TOKEN)
// Nothing secret is packaged: package.json "build.files" lists exactly what goes in,
// and .env is never read by installed builds. Users paste their OpenRouter key in Settings.
import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const args = process.argv.slice(2);
const flag = (name) => {
    const i = args.indexOf(name);
    return i >= 0 ? args[i + 1] : undefined;
};
const platform = process.platform;
const arch = flag("--arch") || process.arch;
const publish = args.includes("--publish");

// uv installs Python and the CAD packages on the user's first launch
// (src/main/runtime-setup.js). Pinned, with the checksums from its GitHub release.
const UV_VERSION = "0.13.16";
const UV = {
    "linux-x64": ["x86_64-unknown-linux-musl.tar.gz", "c8fea3319e17287db480499fc84d24047001f5d556415e119101efefa16b1121"],
    "linux-arm64": ["aarch64-unknown-linux-musl.tar.gz", "c77507dc9736990c165d85d770dd71429145adbca18e26e08a0576d095521511"],
    "darwin-x64": ["x86_64-apple-darwin.tar.gz", "e76e05d64074f93886ea529d35cbadea6e416761c901912ccf2e921529b51ef2"],
    "darwin-arm64": ["aarch64-apple-darwin.tar.gz", "6705a3fdf9d789910aeb02bcd0b5aa865c62e7a524c5ef997599f263d98ec94c"],
    "win32-x64": ["x86_64-pc-windows-msvc.zip", "340717c4fb84fe07e4ffe8fa44c2108626992f7a0c8607dfe780ff7cb915c351"],
    "win32-arm64": ["aarch64-pc-windows-msvc.zip", "9d09bd370f43ddaeca5cafab8e4df35388ddd4997a93313c2e7bcb567f7af2c6"],
};

const run = (cmd, argv, opts = {}) => {
    console.log("$", cmd, argv.join(" "));
    const r = spawnSync(cmd, argv, { stdio: "inherit", cwd: ROOT, shell: platform === "win32", ...opts });
    if (r.status !== 0) process.exit(r.status || 1);
};

async function fetchUv() {
    const target = UV[`${platform}-${arch}`];
    if (!target) throw Error(`No uv build is pinned for ${platform}-${arch}.`);
    const [asset, sha] = target;
    const out = path.join(ROOT, "build", "uv");
    const exe = path.join(out, platform === "win32" ? "uv.exe" : "uv");
    const stamp = path.join(out, ".asset");
    if (fs.existsSync(exe) && fs.existsSync(stamp) && fs.readFileSync(stamp, "utf8") === `${UV_VERSION}/${asset}`) return;

    const url = `https://github.com/astral-sh/uv/releases/download/${UV_VERSION}/uv-${asset}`;
    console.log("Downloading", url);
    const res = await fetch(url);
    if (!res.ok) throw Error(`uv download failed: HTTP ${res.status}`);
    const bytes = Buffer.from(await res.arrayBuffer());
    const got = createHash("sha256").update(bytes).digest("hex");
    if (got !== sha) throw Error(`uv checksum mismatch for ${asset}: got ${got}`);

    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "panda-uv-"));
    try {
        const archive = path.join(tmp, `uv-${asset}`);
        fs.writeFileSync(archive, bytes);
        const unpacked = path.join(tmp, "x");
        fs.mkdirSync(unpacked);
        // bsdtar on Windows 10+ reads zip too.
        run("tar", ["-xf", archive, "-C", unpacked], { shell: false });
        const find = (dir) => {
            for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
                const p = path.join(dir, e.name);
                if (e.isDirectory()) {
                    const hit = find(p);
                    if (hit) return hit;
                } else if (e.name === path.basename(exe)) return p;
            }
        };
        const bin = find(unpacked);
        if (!bin) throw Error(`uv binary not found in ${asset}`);
        fs.rmSync(out, { recursive: true, force: true });
        fs.mkdirSync(out, { recursive: true });
        fs.copyFileSync(bin, exe);
        fs.chmodSync(exe, 0o755);
        fs.writeFileSync(stamp, `${UV_VERSION}/${asset}`);
    } finally {
        fs.rmSync(tmp, { recursive: true, force: true });
    }
}

await fetchUv();
// The terminal's line editor (ble.sh), pinned and checksummed by setup-shell.sh. Linux only, as in dev.
if (platform === "linux" && !fs.existsSync(path.join(ROOT, "runtime", "ble", "ble.sh"))) run("bash", ["scripts/setup-shell.sh"]);
run("npx", ["vite", "build"]);
const osFlag = { linux: "--linux", darwin: "--mac", win32: "--win" }[platform];
run("npx", ["electron-builder", osFlag, `--${arch}`, "--publish", publish ? "always" : "never"]);
console.log(`\nInstallers are in ${path.join(ROOT, "release")}`);
