const { contextBridge, ipcRenderer } = require("electron");

const on = (channel) => (callback) => {
    const listener = (_e, payload) => callback(payload);
    ipcRenderer.on(channel, listener);
    return () => ipcRenderer.removeListener(channel, listener);
};

contextBridge.exposeInMainWorld("panda", {
    info: () => ipcRenderer.invoke("app:info"),
    settings: {
        get: () => ipcRenderer.invoke("settings:get"),
        set: (patch) => ipcRenderer.invoke("settings:set", patch),
    },
    projects: {
        list: () => ipcRenderer.invoke("projects:list"),
        create: () => ipcRenderer.invoke("projects:create"),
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
    },
    files: {
        list: (id) => ipcRenderer.invoke("files:list", id),
        read: (id, rel) => ipcRenderer.invoke("files:read", id, rel),
        binary: (id, rel) => ipcRenderer.invoke("files:binary", id, rel),
        exportDir: (id, kind) => ipcRenderer.invoke("files:exportDir", id, kind),
        exportAll: (id, kind, dir) => ipcRenderer.invoke("files:export", id, kind, dir),
        openExported: (target, mode) => ipcRenderer.invoke("files:openExported", target, mode),
    },
    params: {
        get: (id) => ipcRenderer.invoke("params:get", id),
        set: (id, changes) => ipcRenderer.invoke("params:set", id, changes),
        derived: (id) => ipcRenderer.invoke("params:derived", id),
    },
    variants: {
        list: (id) => ipcRenderer.invoke("variants:list", id),
        save: (id, name) => ipcRenderer.invoke("variants:save", id, name),
        apply: (id, name) => ipcRenderer.invoke("variants:apply", id, name),
        remove: (id, name) => ipcRenderer.invoke("variants:delete", id, name),
    },
    requirements: (id) => ipcRenderer.invoke("requirements:get", id),
    drawings: (id) => ipcRenderer.invoke("drawings:make", id),
    simulation: (id, request) => ipcRenderer.invoke("simulation:request", id, request),
    pick: (id, request) => ipcRenderer.invoke("pick:query", id, request),
    saveMat: (paper) => ipcRenderer.invoke("mat:save", paper),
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
    renderResult: (result) => ipcRenderer.send("render:result", result),
    on: {
        agent: on("agent:event"),
        model: on("model:changed"),
        simulation: on("simulation:changed"),
        files: on("files:changed"),
        terminal: on("terminal:data"),
        browser: on("browser:state"),
        render: on("render:request"),
        capture: on("capture:received"),
    },
});
