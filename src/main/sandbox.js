// Runs agent shell commands in a bubblewrap sandbox. The project folder is the
// only writable path (/work). System files and the CAD runtime are read-only,
// there is no network by default, and the process tree dies with the app.
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

export class Sandbox {
    constructor({ runtimeDir, onOutput }) {
        this.runtimeDir = runtimeDir;
        this.onOutput = onOutput;
        this.running = new Set();
    }

    available() {
        return fs.existsSync("/usr/bin/bwrap") && fs.existsSync(path.join(this.runtimeDir, "py/bin/python"));
    }

    args(workspace, network) {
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
            ...(network ? [...ro("/etc/resolv.conf"), ...ro("/etc/ssl"), ...ro("/etc/pki"), ...ro("/etc/hosts")] : []),
            ...ro(path.join(this.runtimeDir, "py"), "/opt/py"),
            ...ro(path.join(this.runtimeDir, "lib"), "/opt/lib"),
            "--bind", workspace, "/work",
            "--chdir", "/work",
            "--proc", "/proc",
            "--dev", "/dev",
            "--tmpfs", "/tmp",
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
        ];
    }

    // Allocate the PTY inside the sandbox so no host terminal is exposed.
    openShell(workspace, { rows, cols, onData, onExit }) {
        const ble = path.join(this.runtimeDir, "ble");
        const child = spawn("/usr/bin/bwrap", [
            ...this.args(workspace, false),
            ...(fs.existsSync(ble) ? ["--ro-bind", ble, "/opt/ble"] : []),
            "/opt/py/bin/python", "-I", "/opt/lib/terminal.py", String(rows), String(cols),
        ]);
        for (const stream of [child.stdout, child.stderr]) {
            stream.setEncoding("utf8");
            stream.on("data", onData);
        }
        child.on("error", error => onData(error.message + "\r\n"));
        child.stdin.on("error", error => {
            if (error.code !== "EPIPE") onData(error.message + "\r\n");
        });
        child.once("close", onExit);
        return {
            send(event) {
                if (child.stdin.writable) child.stdin.write(JSON.stringify(event) + "\n");
            },
            close() { child.kill("SIGKILL"); },
        };
    }

    /** Run a command; resolves with {code, output, timedOut}. Output streams to the terminal panel. */
    run(workspace, command, { timeoutMs = 120000, network = false, signal, onOutput = this.onOutput } = {}) {
        return new Promise((resolve) => {
            onOutput?.(`\x1b[38;5;208m$\x1b[0m ${command.replace(/\n/g, "\r\n  ")}\r\n`);
            const child = spawn("/usr/bin/bwrap", [...this.args(workspace, network), "/usr/bin/bash", "-lc", command], {
                stdio: ["ignore", "pipe", "pipe"],
            });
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
            const kill = () => child.kill("SIGKILL");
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

    killAll() {
        for (const child of this.running) child.kill("SIGKILL");
    }
}
