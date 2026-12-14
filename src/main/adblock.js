// Ad and tracker blocking for the agent's browser, using Ghostery's open-source
// engine with its prebuilt EasyList/EasyPrivacy lists. The compiled engine is
// cached on disk and refreshed weekly; if the lists cannot be fetched, browsing
// carries on unblocked.
import fs from "node:fs";
import { ElectronBlocker } from "@ghostery/adblocker-electron";

const WEEK = 7 * 24 * 3600 * 1000;

export function createAdblock({ session, cacheFile, enabled = true, onBlocked }) {
    let blocker = null;
    let on = enabled;

    async function load() {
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

    const ready = load();

    return {
        ready,
        get enabled() {
            return on;
        },
        get loaded() {
            return !!blocker;
        },
        async setEnabled(value) {
            on = !!value;
            await ready;
            if (!blocker) return;
            const active = blocker.isBlockingEnabled(session);
            if (on && !active) blocker.enableBlockingInSession(session);
            if (!on && active) blocker.disableBlockingInSession(session);
        },
    };
}
