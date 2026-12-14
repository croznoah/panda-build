// Shared UI state. Overlays hide the native browser view, which would
// otherwise draw over them.
export const ui = $state({ models: [], model: "", efforts: [], effort: "medium", settings: false, lightbox: null, dragging: false, menu: false, theme: localStorage.getItem("theme") || "system", dark: false });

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
