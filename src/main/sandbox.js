// Runs agent shell commands next to the project folder, isolated as far as the
// platform allows:
//   Linux    bubblewrap: the project is the only writable path (/work), the
//            system and CAD runtime are read-only, no network, own PID tree.
//   macOS    Seatbelt (sandbox-exec): writes only to the project and a private
//            temp folder, no network, no reads of the rest of the home folder.
//   Windows  no OS sandbox is available without admin rights: commands run in
//            Git Bash in the project folder and Python's sockets are disabled.
//            The Settings screen says so.
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const WIN_BASH = [
    process.env.PANDA_BASH,
    "C:\\Program Files\\Git\\bin\\bash.exe",
    "C:\\Program Files (x86)\\Git\\bin\\bash.exe",
    path.join(os.homedir(), "AppData", "Local", "Programs", "Git", "bin", "bash.exe"),
].filter(Boolean);

export class Sandbox {
    /**
     * runtimeDir holds the shipped pieces (lib, ble). pyDir is the Python venv,
     * runtimeDir/py by default; installed builds keep it in the user's app data
     * (src/main/runtime-setup.js). pythonDirs are extra folders the venv's
     * interpreter lives in, made readable inside the sandbox.
     */
    constructor({ runtimeDir, pyDir = path.join(runtimeDir, "py"), pythonDirs = [], setupHint = "Run npm run setup:runtime.", onOutput, platform = process.platform }) {
        this.runtimeDir = runtimeDir;
        this.pyDir = pyDir;
        this.pythonDirs = pythonDirs;
        this.setupHint = setupHint;
        this.onOutput = onOutput;
        this.platform = platform;
        this.running = new Set();
        this.mode = platform === "linux" ? "bwrap" : platform === "darwin" ? "seatbelt" : "direct";
    }

    // Host paths of the runtime pieces.
    get hostPython() {
        return this.platform === "win32" ? path.join(this.pyDir, "Scripts", "python.exe") : path.join(this.pyDir, "bin", "python");
    }
    get hostLib() {
        return path.join(this.runtimeDir, "lib");
    }
    get bash() {
        if (this.platform === "win32") return WIN_BASH.find((p) => fs.existsSync(p)) || null;
        return ["/usr/bin/bash", "/bin/bash"].find((p) => fs.existsSync(p)) || null;
    }

    /** What isolation commands get here, for the Settings screen. */
    describe() {
        return {
            mode: this.mode,
            isolated: this.mode !== "direct",
            note:
                this.mode === "bwrap"
                    ? "Commands run in a bubblewrap sandbox: project folder only, no network."
                    : this.mode === "seatbelt"
                      ? "Commands run in a macOS sandbox: writes only to the project folder, no network."
                      : "Windows has no sandbox here: commands run in Git Bash inside the project folder with Python networking disabled.",
        };
    }

    available() {
        if (!fs.existsSync(this.hostPython) || !this.bash) return false;
        if (this.mode === "bwrap") return fs.existsSync("/usr/bin/bwrap");
        if (this.mode === "seatbelt") return fs.existsSync("/usr/bin/sandbox-exec");
        return true;
    }

    /** Why available() is false, in words the user can act on. */
    problem() {
        if (!fs.existsSync(this.hostPython)) return `The CAD runtime is not installed. ${this.setupHint}`;
        if (!this.bash) return this.platform === "win32" ? "Install Git for Windows (it provides Git Bash), then restart Panda Build." : "Bash was not found.";
        if (this.mode === "bwrap" && !fs.existsSync("/usr/bin/bwrap")) return "Install bubblewrap (bwrap) for the sandbox, for example: sudo dnf install bubblewrap or sudo apt install bubblewrap.";
        if (this.mode === "seatbelt" && !fs.existsSync("/usr/bin/sandbox-exec")) return "macOS sandbox-exec was not found.";
        return "";
    }

    // ---- Linux: bubblewrap ------------------------------------------------

    bwrapArgs(workspace, network) {
        const ro = (p, target = p) => (fs.existsSync(p) ? ["--ro-bind", p, target] : []);
        return [
            ...ro("/usr"),
            "--symlink", "usr/lib64", "/lib64",
            "--symlink", "usr/lib", "/lib",
            "--symlink", "usr/bin", "/bin",
            "--symlink", "usr/sbin", "/sbin",
            ...ro("/etc/alternatives"),
            ...ro("/etc/fonts"),
            ...ro("/etc/ld.so.cache"),
            // The host's time zone, so dates written in the sandbox (drawing title blocks) are local.
            ...ro("/etc/localtime"),
            ...(network ? [...ro("/etc/resolv.conf"), ...ro("/etc/ssl"), ...ro("/etc/pki"), ...ro("/etc/hosts")] : []),
            ...ro(this.pyDir, "/opt/py"),
            ...ro(this.hostLib, "/opt/lib"),
            ...ro(path.join(this.runtimeDir, "ble"), "/opt/ble"),
            "--bind", workspace, "/work",
            "--chdir", "/work",
            "--proc", "/proc",
            "--dev", "/dev",
            "--tmpfs", "/tmp",
            // A uv-managed interpreter outside /usr, at its own path so the venv's links
            // resolve. After the /tmp mount, which would otherwise hide one kept there.
            ...this.interpreterDirs().filter((d) => !/^\/usr(\/|$)/.test(d)).flatMap((d) => ro(d)),
            "--unshare-all",
            ...(network ? ["--share-net"] : []),
            "--die-with-parent",
            "--new-session",
            "--clearenv",
            "--setenv", "HOME", "/work",
            "--setenv", "PATH", "/opt/py/bin:/usr/bin",
            "--setenv", "PYTHONPATH", "/opt/lib",
            "--setenv", "PYTHONDONTWRITEBYTECODE", "1",
            "--setenv", "MPLBACKEND", "Agg",
            "--setenv", "LANG", "C.UTF-8",
            "--setenv", "TERM", "xterm-256color",
            "--setenv", "PANDA_LIB", "/opt/lib",
            "--setenv", "PANDA_BLE", "/opt/ble",
            "--setenv", "PANDA_TMP", "/tmp",
            "--setenv", "PANDA_BASH", "/usr/bin/bash",
            ...(process.env.TZ ? ["--setenv", "TZ", process.env.TZ] : []),
        ];
    }

    // ---- macOS: Seatbelt ----------------------------------------------------

    // The venv's interpreter usually lives outside the runtime folder (uv keeps
    // Pythons in ~/.local/share/uv), so its install must stay readable.
    pythonHome() {
        try {
            const cfg = fs.readFileSync(path.join(this.pyDir, "pyvenv.cfg"), "utf8");
            const home = cfg.match(/^home\s*=\s*(.+)$/m)?.[1]?.trim();
            return home ? path.dirname(fs.realpathSync(home)) : null;
        } catch {
            return null;
        }
    }

    interpreterDirs() {
        return [...new Set([...this.pythonDirs, this.pythonHome()].filter(Boolean))];
    }

    seatbeltProfile(workspace, tmp, network) {
        const q = (p) => JSON.stringify(fs.existsSync(p) ? fs.realpathSync(p) : p);
        const readable = [workspace, this.runtimeDir, this.pyDir, ...this.interpreterDirs()];
        return [
            "(version 1)",
            "(allow default)",
            // Nothing in the user's home folder except what the design needs.
            `(deny file-read* (subpath ${q(os.homedir())}))`,
            ...readable.map((p) => `(allow file-read* (subpath ${q(p)}))`),
            "(deny file-write*)",
            `(allow file-write* (subpath ${q(workspace)}) (subpath ${q(tmp)}))`,
            '(allow file-write* (literal "/dev/null") (literal "/dev/tty") (regex #"^/dev/ttys[0-9]+$") (regex #"^/dev/fd/"))',
            ...(network ? [] : ["(deny network*)", "(allow network* (local unix))"]),
        ].join("\n");
    }

    // ---- shared -------------------------------------------------------------

    hostEnv(workspace, tmp) {
        const win = this.platform === "win32";
        const pyBin = path.dirname(this.hostPython);
        const gitUsr = win && this.bash ? path.join(path.dirname(path.dirname(this.bash)), "usr", "bin") : null;
        const sysPath = win ? [process.env.SystemRoot && path.join(process.env.SystemRoot, "System32")] : ["/usr/bin", "/bin", "/usr/sbin", "/sbin"];
        return {
            HOME: workspace,
            PATH: [pyBin, gitUsr, ...sysPath].filter(Boolean).join(win ? ";" : ":"),
            PYTHONPATH: this.hostLib,
            PYTHONDONTWRITEBYTECODE: "1",
            PYTHONUTF8: "1",
            MPLBACKEND: "Agg",
            LANG: "en_US.UTF-8",
            TERM: "xterm-256color",
            TMPDIR: tmp,
            TEMP: tmp,
            TMP: tmp,
            PANDA_LIB: this.hostLib,
            PANDA_BLE: path.join(this.runtimeDir, "ble"),
            PANDA_TMP: tmp,
            PANDA_BASH: this.bash || "",
            // Belt and braces where the OS cannot cut the network (runtime/lib/sitecustomize.py).
            PANDA_BLOCK_NET: "1",
            ...(win ? { SystemRoot: process.env.SystemRoot, MSYS: "winsymlinks:native" } : {}),
        };
    }

    tempDir(workspace) {
        const tmp = path.join(os.tmpdir(), "panda-build", Buffer.from(workspace).toString("hex").slice(-24));
        fs.mkdirSync(tmp, { recursive: true });
        return tmp;
    }

    /**
     * Spawn argv inside the sandbox. argv[0] may be "python" or "bash"; paths
     * under the runtime lib are given as "lib:<file>". Returns the child.
     */
    spawn(workspace, argv, { network = false, stdio = ["ignore", "pipe", "pipe"] } = {}) {
        const linux = this.mode === "bwrap";
        const map = (a) => {
            if (a === "python") return linux ? "/opt/py/bin/python" : this.hostPython;
            if (a === "bash") return linux ? "/usr/bin/bash" : this.bash;
            if (a.startsWith("lib:")) return linux ? `/opt/lib/${a.slice(4)}` : path.join(this.hostLib, a.slice(4));
            return a;
        };
        const args = argv.map(map);
        if (linux) return spawn("/usr/bin/bwrap", [...this.bwrapArgs(workspace, network), ...args], { stdio });
        const tmp = this.tempDir(workspace);
        const env = this.hostEnv(workspace, tmp);
        if (network) delete env.PANDA_BLOCK_NET;
        if (this.mode === "seatbelt")
            return spawn("/usr/bin/sandbox-exec", ["-p", this.seatbeltProfile(workspace, tmp, network), ...args], { cwd: workspace, env, stdio, detached: true });
        return spawn(args[0], args.slice(1), { cwd: workspace, env, stdio, windowsHide: true });
    }

    // Allocate the PTY inside the sandbox so no host terminal is exposed.
    openShell(workspace, { rows, cols, onData, onExit }) {
        if (this.platform === "win32") return this.lineShell(workspace, { onData, onExit });
        const child = this.spawn(workspace, ["python", "-I", "lib:terminal.py", String(rows), String(cols)], { stdio: ["pipe", "pipe", "pipe"] });
        for (const stream of [child.stdout, child.stderr]) {
            stream.setEncoding("utf8");
            stream.on("data", onData);
        }
        child.on("error", (error) => onData(error.message + "\r\n"));
        child.stdin.on("error", (error) => {
            if (error.code !== "EPIPE") onData(error.message + "\r\n");
        });
        child.once("close", onExit);
        return {
            send(event) {
                if (child.stdin.writable) child.stdin.write(JSON.stringify(event) + "\n");
            },
            close() {
                child.kill("SIGKILL");
            },
        };
    }

    // Windows has no forkpty: a small line editor that runs each command with run().
    lineShell(workspace, { onData, onExit }) {
        let line = "",
            busy = null,
            closed = false;
        const history = [];
        let cursor = 0;
        const prompt = () => onData("\x1b[1;34m" + path.basename(workspace) + "\x1b[0m \x1b[1;32m❯\x1b[0m ");
        onData("\x1b[2mWindows terminal: line mode (no interactive programs).\x1b[0m\r\n");
        prompt();
        const self = this;
        return {
            send(event) {
                if (closed || typeof event.data !== "string") return;
                for (const ch of event.data.replace(/\x1b\[[AB]/g, (m) => (m === "\x1b[A" ? "\x01UP" : "\x01DN")).split(/(\x01UP|\x01DN)|/)) {
                    if (!ch) continue;
                    if (ch === "\x03") {
                        if (busy) busy.abort();
                        else (onData("^C\r\n"), (line = ""), prompt());
                    } else if (busy) continue;
                    else if (ch === "\x01UP" || ch === "\x01DN") {
                        if (!history.length) continue;
                        cursor = Math.max(0, Math.min(history.length, cursor + (ch === "\x01UP" ? -1 : 1)));
                        onData("\r\x1b[2K");
                        prompt();
                        line = history[cursor] || "";
                        onData(line);
                    } else if (ch === "\r" || ch === "\n") {
                        onData("\r\n");
                        const cmd = line.trim();
                        line = "";
                        if (!cmd) {
                            prompt();
                            continue;
                        }
                        if (cmd === "exit") {
                            closed = true;
                            onExit();
                            return;
                        }
                        history.push(cmd);
                        cursor = history.length;
                        busy = new AbortController();
                        self.run(workspace, cmd, { signal: busy.signal, onOutput: (t) => onData(t), echo: false }).then(() => {
                            busy = null;
                            prompt();
                        });
                    } else if (ch === "\x7f" || ch === "\b") {
                        if (line) (line = line.slice(0, -1)), onData("\b \b");
                    } else if (ch >= " ") {
                        line += ch;
                        onData(ch);
                    }
                }
            },
            close() {
                closed = true;
                busy?.abort();
            },
        };
    }

    /** Run a command; resolves with {code, output, timedOut}. Output streams to the terminal panel. */
    run(workspace, command, { timeoutMs = 120000, network = false, signal, onOutput = this.onOutput, echo = true } = {}) {
        return new Promise((resolve) => {
            if (echo) onOutput?.(`\x1b[38;5;208m$\x1b[0m ${command.replace(/\n/g, "\r\n  ")}\r\n`);
            let child;
            try {
                // Login shells on macOS rerun path_helper, which puts system Pythons first.
                child = this.spawn(workspace, ["bash", this.mode === "bwrap" ? "-lc" : "-c", command], { network });
            } catch (error) {
                return resolve({ code: -1, output: String(error), timedOut: false });
            }
            this.running.add(child);
            let output = "",
                timedOut = false;
            const append = (chunk) => {
                const text = chunk.toString();
                output += text;
                if (output.length > 400000) output = output.slice(-200000);
                onOutput?.(text.replace(/\r?\n/g, "\r\n"));
            };
            child.stdout.on("data", append);
            child.stderr.on("data", append);
            const kill = () => this.kill(child);
            const timer = setTimeout(() => {
                timedOut = true;
                kill();
            }, timeoutMs);
            signal?.addEventListener("abort", kill, { once: true });
            child.on("close", (code) => {
                clearTimeout(timer);
                signal?.removeEventListener("abort", kill);
                this.running.delete(child);
                const status = timedOut ? `timed out after ${timeoutMs / 1000}s` : `exit ${code}`;
                onOutput?.(`\x1b[2m[${status}]\x1b[0m\r\n\r\n`);
                resolve({ code, output, timedOut });
            });
            child.on("error", (error) => {
                clearTimeout(timer);
                this.running.delete(child);
                resolve({ code: -1, output: String(error), timedOut: false });
            });
        });
    }

    // bwrap dies with its parent; elsewhere kill the whole process group/tree.
    kill(child) {
        try {
            if (this.platform === "win32") spawn("taskkill", ["/pid", String(child.pid), "/T", "/F"], { windowsHide: true });
            else if (this.mode === "seatbelt") process.kill(-child.pid, "SIGKILL");
            else child.kill("SIGKILL");
        } catch {
            child.kill("SIGKILL");
        }
    }

    /**
     * A long-lived Python helper in the sandbox that answers one JSON request
     * per line (see runtime/lib/pick.py). Keeps heavy imports and caches warm.
     * Returns { request(obj) -> Promise<obj>, close() }.
     */
    worker(workspace, script) {
        const child = this.spawn(workspace, ["python", "-u", `lib:${script}`], { stdio: ["pipe", "pipe", "pipe"] });
        const waiting = new Map();
        let buffer = "",
            errors = "",
            dead = false,
            seq = 0;
        const fail = (message) => {
            dead = true;
            for (const done of waiting.values()) done({ error: message });
            waiting.clear();
        };
        child.stdout.setEncoding("utf8");
        child.stdout.on("data", (chunk) => {
            buffer += chunk;
            let i;
            while ((i = buffer.indexOf("\n")) >= 0) {
                const line = buffer.slice(0, i);
                buffer = buffer.slice(i + 1);
                if (!line.trim()) continue;
                let reply;
                try {
                    reply = JSON.parse(line);
                } catch {
                    continue; // stray print from a library
                }
                const done = waiting.get(reply.id);
                waiting.delete(reply.id);
                done?.(reply);
            }
        });
        child.stderr.on("data", (d) => (errors = (errors + d).slice(-2000)));
        child.on("close", () => fail(errors.trim().split("\n").at(-1) || "helper exited"));
        child.on("error", (e) => fail(e.message));
        child.stdin.on("error", () => {});
        const self = this;
        return {
            get alive() {
                return !dead;
            },
            request(obj, timeoutMs = 30000) {
                if (dead) return Promise.resolve({ error: "helper exited" });
                const id = ++seq;
                return new Promise((resolve) => {
                    const timer = setTimeout(() => {
                        waiting.delete(id);
                        resolve({ error: "timed out" });
                    }, timeoutMs);
                    waiting.set(id, (v) => (clearTimeout(timer), resolve(v)));
                    child.stdin.write(JSON.stringify({ ...obj, id }) + "\n");
                });
            },
            close() {
                dead = true;
                self.kill(child);
            },
        };
    }

    killAll() {
        for (const child of this.running) this.kill(child);
    }
}
