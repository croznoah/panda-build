// Shared UI state. Overlays hide the native browser view, which would
// otherwise draw over them.
export const ui = $state({ models: [], model: "", efforts: [], effort: "medium", settings: false, lightbox: null, dragging: false, menu: false, theme: localStorage.getItem("theme") || "system", dark: false, picks: { projectId: null, items: [] }, picking: false, shown: { projectId: null, parts: 0 } });

/** Faces and edges the user picked on the model, sent with their next message. */
export function addPick(projectId, item, append) {
    if (ui.picks.projectId !== projectId) ui.picks = { projectId, items: [] };
    const same = ui.picks.items.findIndex((p) => p.description === item.description);
    if (same >= 0) {
        // Clicking the same feature again deselects it.
        ui.picks.items = ui.picks.items.filter((_, i) => i !== same);
        return;
    }
    ui.picks.items = append ? [...ui.picks.items, item].slice(-12) : [item];
}
export function removePick(index) {
    ui.picks.items = ui.picks.items.filter((_, i) => i !== index);
}
export function clearPicks() {
    ui.picks = { projectId: ui.picks.projectId, items: [] };
}

export const overlayOpen = () => ui.settings || !!ui.lightbox || ui.menu;

const media = matchMedia("(prefers-color-scheme: dark)");
function apply() {
    ui.dark = ui.theme === "dark" || (ui.theme === "system" && media.matches);
    document.documentElement.dataset.theme = ui.dark ? "dark" : "light";
}
media.addEventListener("change", apply);
apply();

/** Switch theme: "system", "light" or "dark". Animated with a cross-fade where supported. */
export function setTheme(theme) {
    const change = () => {
        ui.theme = theme;
        localStorage.setItem("theme", theme);
        apply();
    };
    if (document.startViewTransition && !matchMedia("(prefers-reduced-motion: reduce)").matches) document.startViewTransition(change);
    else change();
    window.panda.settings.set({ theme });
}

/** Run a DOM update inside a view transition when available. */
export function transition(update) {
    if (!document.startViewTransition || matchMedia("(prefers-reduced-motion: reduce)").matches) return update();
    return document.startViewTransition(update).finished.catch(() => {});
}

/** Pick the reasoning effort for the next messages (saved as the default). */
export function setEffort(id) {
    ui.effort = id;
    window.panda.settings.set({ effort: id });
}

/** Pick the model for the next messages (saved as the default). */
export function setModel(id) {
    ui.model = id;
    window.panda.settings.set({ model: id });
}

/** The app window. macOS keeps its own traffic lights; other platforms draw controls in the header. */
export const appWindow = $state({ mac: window.panda.window.platform === "darwin", maximized: false, fullscreen: false });
const setWindow = (s) => {
    Object.assign(appWindow, s);
    // macOS hides the traffic lights in full screen, so headers drop the space kept for them.
    document.documentElement.classList.toggle("mac-lights", appWindow.mac && !appWindow.fullscreen);
};
setWindow({});
window.panda.window.state().then(setWindow);
window.panda.on.window(setWindow);
