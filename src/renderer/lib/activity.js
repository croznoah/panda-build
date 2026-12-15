// Keep the last useful view while the agent thinks or inspects internal data.
export function agentView(tool) {
    switch (tool.name) {
        case "web_search":
        case "browser_open":
        case "browser_read":
        case "browser_action":
        case "download":
            return { panel: "browser", action: "Browsing the web" };
        case "write_file":
        case "edit_file": {
            const path = String(tool.detail || "").replace(/^(?:\/work\/|\.\/)+/, "");
            return { panel: "files", path, action: tool.label + " " + path.split("/").pop() };
        }
        case "bash":
            if (/\b(simulate|simulation)\b/.test(tool.detail || "")) return { panel: "simulation", action: "Analyzing the model" };
            return { panel: "terminal", action: "Running a command" };
        case "compare":
            return { panel: "model", action: "Comparing with the reference" };
        case "render":
            return { panel: "model", action: "Rendering model" };
        default:
            return null;
    }
}
