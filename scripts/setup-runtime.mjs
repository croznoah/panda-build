// Installs the Python CAD runtime into runtime/py on Linux, macOS and Windows.
// Needs uv (https://docs.astral.sh/uv/). Then installs the shell extras where they apply.
import { spawnSync } from "node:child_process";
import path from "node:path";

const PACKAGES = ["build123d", "trimesh", "numpy", "scipy", "pillow", "opencv-python-headless", "matplotlib", "manifold3d", "pymupdf", "pypdf", "ezdxf", "gmsh==4.15.2", "scikit-fem==12.0.2", "pyamg==5.4.1", "mujoco==4.1.0", "rainflow==3.3.0", "bd-materials==0.2.6",
    // Intel MKL PARDISO: ~10x faster sparse solves. No MKL build for ARM, so those fall back to SuperLU.
    "pypardiso==0.4.7; platform_machine == 'x86_64' or platform_machine == 'AMD64'"];
const win = process.platform === "win32";
const python = path.join("runtime", "py", win ? "Scripts/python.exe" : "bin/python");
const run = (cmd, args) => {
    console.log("$", cmd, args.join(" "));
    const r = spawnSync(cmd, args, { stdio: "inherit", shell: win });
    if (r.error?.code === "ENOENT") {
        console.error(`\n${cmd} was not found. Install uv first: https://docs.astral.sh/uv/getting-started/installation/`);
        process.exit(1);
    }
    if (r.status !== 0) process.exit(r.status || 1);
};
run("uv", ["venv", "--allow-existing", "--python", "3.13", path.join("runtime", "py")]);
run("uv", ["pip", "install", "--python", python, ...PACKAGES]);
if (process.platform === "linux") run("bash", ["scripts/setup-shell.sh"]);
if (win) console.log("\nWindows: install Git for Windows so the agent has Git Bash: https://git-scm.com/download/win");
if (process.platform === "darwin") console.log("\nmacOS: commands run under the built-in sandbox-exec. No extra setup needed.");
