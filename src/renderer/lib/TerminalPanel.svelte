<script>
    import { onMount } from "svelte";
    import { Terminal } from "@xterm/xterm";
    import { FitAddon } from "@xterm/addon-fit";
    import Segmented from "./Segmented.svelte";
    import { ui } from "./ui.svelte.js";

    const THEMES = {
        dark: {
            background: "#0e0e10", foreground: "#d8d8dd", cursor: "#dadce2", selectionBackground: "#ffffff33",
            black: "#1b1b1e", brightBlack: "#5f5f68", red: "#ff6b6b", green: "#6fd08c", yellow: "#e8c25a",
            blue: "#6ea8ff", magenta: "#c49bf5", cyan: "#4fd1c5", white: "#d8d8dd",
        },
        light: {
            background: "#ffffff", foreground: "#2a2a2f", cursor: "#282930", selectionBackground: "#11111322",
            black: "#2a2a2f", brightBlack: "#8b8c94", red: "#c93636", green: "#1d8a52", yellow: "#a06a10",
            brightBlue: "#265dc0", brightGreen: "#137443", brightCyan: "#006e80", brightMagenta: "#8144bc",
            brightRed: "#c42137", brightYellow: "#895500", brightWhite: "#414149",
            blue: "#2f63d1", magenta: "#8a4fd0", cyan: "#14837c", white: "#6b6c74",
        },
    };

    let { projectId, active } = $props();
    let host, logHost;
    let shell, log, fit, fitLog;
    let session = null;
    let page = $state("shell");
    let hasLog = $state(false);
    let exited = false;
    const pages = [{ id: "shell", label: "Shell" }, { id: "agent", label: "Agent output" }];

    function createTerminal(container, interactive) {
        const term = new Terminal({
            fontFamily: "'JetBrains Mono Variable', 'JetBrains Mono', ui-monospace, monospace",
            fontSize: 13,
            lineHeight: 1.3,
            minimumContrastRatio: 4.5,
            cursorBlink: interactive,
            cursorStyle: "bar",
            cursorInactiveStyle: "none",
            disableStdin: !interactive,
            scrollback: 5000,
            theme: THEMES[ui.dark ? "dark" : "light"],
        });
        const addon = new FitAddon();
        term.loadAddon(addon);
        term.open(container);
        term.attachCustomKeyEventHandler(e => {
            if (e.type !== "keydown") return true;
            if (e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "c") {
                e.preventDefault();
                if (term.hasSelection()) navigator.clipboard.writeText(term.getSelection());
                return false;
            }
            if (interactive && e.ctrlKey && e.shiftKey && e.key.toLowerCase() === "v") {
                e.preventDefault();
                navigator.clipboard.readText().then(text => term.paste(text));
                return false;
            }
            return true;
        });
        return [term, addon];
    }

    function start() {
        session = crypto.randomUUID();
        exited = false;
        window.panda.terminal.open(projectId, session, shell.cols, shell.rows);
    }

    onMount(() => {
        [shell, fit] = createTerminal(host, true);
        shell.onData(data => {
            if (exited) {
                if (data === "\r") {
                    shell.reset();
                    start();
                }
            } else if (session) window.panda.terminal.input(session, data);
        });
        shell.onResize(({ cols, rows }) => {
            if (session) window.panda.terminal.resize(session, cols, rows);
        });
        const off = window.panda.on.terminal(event => {
            if (event.projectId !== projectId) return;
            if (!event.id) {
                // Keep the agent's noninteractive output away from the shell's
                // input stream and any full-screen program running in it.
                if (!log) {
                    [log, fitLog] = createTerminal(logHost, false);
                    hasLog = true;
                    fitLog.fit();
                    if (!session) page = "agent";
                }
                log.write(event.data);
                return;
            }
            if (event.id !== session) return;
            if (event.data) shell.write(event.data);
            if (event.exited) {
                exited = true;
                session = null;
                shell.writeln("\r\n\x1b[2mShell closed. Press Enter to restart.\x1b[0m");
            }
        });
        const ro = new ResizeObserver(() => {
            if (active) {
                fit.fit();
                fitLog?.fit();
            }
        });
        ro.observe(host);
        return () => {
            if (session) window.panda.terminal.close(session);
            off();
            ro.disconnect();
            shell.dispose();
            log?.dispose();
        };
    });

    $effect(() => {
        if (!active || page !== "shell") return;
        const frame = requestAnimationFrame(() => {
            fit.fit();
            if (!session && !exited) start();
            shell.focus();
        });
        return () => cancelAnimationFrame(frame);
    });

    $effect(() => {
        const theme = THEMES[ui.dark ? "dark" : "light"];
        if (shell) shell.options.theme = theme;
        if (log) log.options.theme = theme;
    });
</script>

<div class="term">
    {#if hasLog}
        <div class="sessions"><Segmented size="sm" options={pages} bind:value={page} /></div>
    {/if}
    <div class="screen">
        <div class="xterm-host" inert={page !== "shell" || !active} class:hidden={page !== "shell"} bind:this={host}></div>
        <div class="xterm-host" inert={page !== "agent" || !active} class:hidden={page !== "agent"} bind:this={logHost}></div>
    </div>
</div>

<style>
    .term {
        flex: 1;
        display: flex;
        flex-direction: column;
        min-height: 0;
        background: var(--bg);
    }
    .sessions {
        padding: 10px 14px 0;
    }
    .screen {
        flex: 1;
        position: relative;
        min-height: 0;
    }
    .xterm-host {
        position: absolute;
        inset: 0;
        padding: 12px 0 8px 14px;
        user-select: text;
        overflow: hidden;
    }
    .hidden { visibility: hidden; }
    .xterm-host :global(textarea:focus-visible) { outline: none; }
</style>
