// The agent's browser is a WebContentsView, which Playwright also lists as a
// page. Pick the app's own window, not the blank browser view.
export async function appWindow(app, timeout = 40000) {
    const deadline = Date.now() + timeout;
    while (Date.now() < deadline) {
        for (const page of app.windows()) if (/index\.html|localhost:5199/.test(page.url())) return page;
        await new Promise((r) => setTimeout(r, 200));
    }
    throw Error("App window did not open. Windows: " + app.windows().map((p) => p.url()).join(", "));
}
