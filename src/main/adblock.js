// Ad and tracker blocking for the agent's browser, using Ghostery's open-source
// engine with its prebuilt EasyList/EasyPrivacy lists. The compiled engine is
// cached on disk and refreshed weekly; if the lists cannot be fetched, browsing
// carries on unblocked. The engine (about 30 MB and 60 ms) loads only when the
// browser first opens a page: start() before the first load.
import fs from "node:fs";

const WEEK = 7 * 24 * 3600 * 1000;

export function createAdblock({ session, cacheFile, enabled = true, onBlocked }) {
    let blocker = null;
    let on = enabled;

    async function load() {
        const { ElectronBlocker } = await import("@ghostery/adblocker-electron");
        try {
            if (Date.now() - fs.statSync(cacheFile).mtimeMs > WEEK) fs.rmSync(cacheFile, { force: true });
        } catch {}
        const caching = {
            path: cacheFile,
            read: (p) => fs.promises.readFile(p),
            write: (p, buf) => fs.promises.writeFile(p, buf),
        };
        try {
            blocker = await ElectronBlocker.fromPrebuiltAdsAndTracking(fetch, caching);
        } catch (error) {
            // A corrupt cache: drop it and fetch fresh lists once.
            fs.rmSync(cacheFile, { force: true });
            blocker = await ElectronBlocker.fromPrebuiltAdsAndTracking(fetch, caching).catch((e) => {
                console.error("[adblock] could not load filter lists:", e.message);
                return null;
            });
        }
        if (!blocker) return;
        blocker.on("request-blocked", (request) => onBlocked?.(request));
        if (on) blocker.enableBlockingInSession(session);
    }

    let ready = null;
    const start = () =>
        (ready ??= load().catch((e) => {
            console.error("[adblock] could not start:", e.message);
        }));

    return {
        start,
        get enabled() {
            return on;
        },
        get loaded() {
            return !!blocker;
        },
        async setEnabled(value) {
            on = !!value;
            if (!ready && !on) return; // never started: nothing to turn off
            await start();
            if (!blocker) return;
            const active = blocker.isBlockingEnabled(session);
            if (on && !active) blocker.enableBlockingInSession(session);
            if (!on && active) blocker.disableBlockingInSession(session);
        },
    };
}
