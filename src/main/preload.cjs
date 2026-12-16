const { contextBridge, ipcRenderer } = require("electron");

const on = (channel) => (callback) => {
    const listener = (_e, payload) => callback(payload);
    ipcRenderer.on(channel, listener);
    return () => ipcRenderer.removeListener(channel, listener);
};

contextBridge.exposeInMainWorld("panda", {
    info: () => ipcRenderer.invoke("app:info"),
    window: {
        platform: process.platform,
        state: () => ipcRenderer.invoke("window:state"),
        close: () => ipcRenderer.send("window:control", "close"),
        minimize: () => ipcRenderer.send("window:control", "minimize"),
        toggleMaximize: () => ipcRenderer.send("window:control", "maximize"),
        // macOS: where the traffic lights' top edge sits, in px from the top of the window.
        lights: (y) => ipcRenderer.send("window:control", "lights", y),
    },
    settings: {
        get: () => ipcRenderer.invoke("settings:get"),
        set: (patch) => ipcRenderer.invoke("settings:set", patch),
    },
    projects: {
        list: () => ipcRenderer.invoke("projects:list"),
        create: () => ipcRenderer.invoke("projects:create"),
        import: (files) => ipcRenderer.invoke("projects:import", files),
        open: (id) => ipcRenderer.invoke("projects:open", id),
        rename: (id, title) => ipcRenderer.invoke("projects:rename", id, title),
        remove: (id) => ipcRenderer.invoke("projects:delete", id),
        reveal: (id, rel) => ipcRenderer.invoke("projects:reveal", id, rel),
        thumb: (id, data) => ipcRenderer.invoke("projects:thumb", id, data),
        star: (id, starred) => ipcRenderer.invoke("projects:star", id, starred),
        canvas: (id, canvas) => ipcRenderer.invoke("projects:canvas", id, canvas),
        theme: (id, theme) => ipcRenderer.invoke("projects:theme", id, theme),
        copy: (id, versionId) => ipcRenderer.invoke("projects:copy", id, versionId),
    },
    versions: {
        list: (id) => ipcRenderer.invoke("versions:list", id),
        restore: (id, versionId) => ipcRenderer.invoke("versions:restore", id, versionId),
        thumb: (id, versionId, data) => ipcRenderer.invoke("versions:thumb", id, versionId, data),
    },
    files: {
        list: (id) => ipcRenderer.invoke("files:list", id),
        read: (id, rel) => ipcRenderer.invoke("files:read", id, rel),
        binary: (id, rel) => ipcRenderer.invoke("files:binary", id, rel),
        exportAll: (id, kind) => ipcRenderer.invoke("files:export", id, kind),
        openExported: (target, mode) => ipcRenderer.invoke("files:openExported", target, mode),
    },
    drawings: (id) => ipcRenderer.invoke("drawings:make", id),
    bom: (id) => ipcRenderer.invoke("model:bom", id),
    params: {
        read: (id, mode) => ipcRenderer.invoke("params:read", id, mode),
        set: (id, edits, basis) => ipcRenderer.invoke("params:set", id, edits, basis),
        narrow: (id) => ipcRenderer.invoke("params:narrow", id),
        cancelProbe: (id) => ipcRenderer.send("params:cancel-probe", id),
        probe: (id, request) => ipcRenderer.invoke("params:probe", id, request),
    },
    simulation: (id, request) => ipcRenderer.invoke("simulation:request", id, request),
    pick: (id, request) => ipcRenderer.invoke("pick:query", id, request),
    features: (id) => ipcRenderer.invoke("model:features", id),
    saveMat: (paper) => ipcRenderer.invoke("mat:save", paper),
    threads: {
        list: (id) => ipcRenderer.invoke("threads:list", id),
        open: (id, threadId) => ipcRenderer.invoke("threads:open", id, threadId),
        create: (id) => ipcRenderer.invoke("threads:create", id),
        remove: (id, threadId) => ipcRenderer.invoke("threads:delete", id, threadId),
    },
    agent: {
        send: (payload) => ipcRenderer.invoke("agent:send", payload),
        stop: (id) => ipcRenderer.invoke("agent:stop", id),
    },
    browser: {
        setBounds: (bounds, visible) => ipcRenderer.send("browser:bounds", { bounds, visible }),
        navigate: (url) => ipcRenderer.invoke("browser:navigate", url),
        control: (action) => ipcRenderer.invoke("browser:control", action),
        state: () => ipcRenderer.invoke("browser:state"),
        adblock: (enabled) => ipcRenderer.invoke("browser:adblock", enabled),
    },
    terminal: {
        open: (projectId, id, cols, rows) => ipcRenderer.send("terminal:session", { action: "open", projectId, id, cols, rows }),
        input: (id, data) => ipcRenderer.send("terminal:session", { action: "input", id, data }),
        resize: (id, cols, rows) => ipcRenderer.send("terminal:session", { action: "resize", id, cols, rows }),
        close: (id) => ipcRenderer.send("terminal:session", { action: "close", id }),
    },
    runtime: {
        install: () => ipcRenderer.invoke("runtime:install"),
    },
    renderResult: (result) => ipcRenderer.send("render:result", result),
    on: {
        agent: on("agent:event"),
        model: on("model:changed"),
        simulation: on("simulation:changed"),
        files: on("files:changed"),
        progress: on("progress:changed"),
        sweep: on("params:sweep"),
        terminal: on("terminal:data"),
        browser: on("browser:state"),
        render: on("render:request"),
        window: on("window:state"),
        runtime: on("runtime:progress"),
    },
});
