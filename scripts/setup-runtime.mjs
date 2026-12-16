// Installs the Python CAD runtime into runtime/py on Linux, macOS and Windows.
// Needs uv (https://docs.astral.sh/uv/). Then installs the shell extras where they apply.
// Installed builds do the same from the home screen (src/main/runtime-setup.js).
import { spawnSync } from "node:child_process";
import path from "node:path";
import { installRuntime } from "../src/main/runtime-setup.js";

const win = process.platform === "win32";
try {
    await installRuntime({ pyDir: path.resolve("runtime", "py"), onLine: (line) => console.log(line) });
} catch (error) {
    console.error(`\n${error.message}`);
    if (/not found/.test(error.message)) console.error("Install uv first: https://docs.astral.sh/uv/getting-started/installation/");
    process.exit(1);
}
if (process.platform === "linux") {
    const r = spawnSync("bash", ["scripts/setup-shell.sh"], { stdio: "inherit" });
    if (r.status !== 0) process.exit(r.status || 1);
}
if (win) console.log("\nWindows: install Git for Windows so the agent has Git Bash: https://git-scm.com/download/win");
if (process.platform === "darwin") console.log("\nmacOS: commands run under the built-in sandbox-exec. No extra setup needed.");
