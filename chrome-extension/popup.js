const app = "http://localhost:7000/design/";
const byId = (id) => document.getElementById(id);
const status = byId("status"),
    target = byId("target"),
    send = byId("send");

// Runs in Chrome's isolated world in the source tab. Only return visible
// measurements and image positions, never HTML, cookies or form fields.
export function readProduct() {
    const clean = (s) => (s || "").trim().replace(/\s+/g, " ");
    const ref = {
        type: "panda-reference",
        title: document.title.slice(0, 200),
        url: location.origin + location.pathname,
        specs: [],
        dimLines: [],
    };
    const root = document.querySelector("main") || document.body;
    for (const row of root.querySelectorAll("tr,dt")) {
        if (!row.getClientRects().length) continue;
        const cells = row.matches("tr") ? [...row.cells] : [row, row.nextElementSibling];
        if (cells.length !== 2) continue;
        const [a, b] = cells.map((el) => clean(el?.innerText));
        if (a && b && a.length < 60 && b.length < 120) ref.specs.push(a + " · " + b);
        if (ref.specs.length >= 40) break;
    }
    ref.dimLines = [
        ...new Set(
            root.innerText
                .split("\n")
                .map(clean)
                .filter((s) => s.length < 150 && /\d\s*(?:mm|cm|in\b|inch|ft\b|gauge|["”°])/i.test(s)),
        ),
    ].slice(0, 30);
    // Gallery links, including offscreen thumbnails, so Panda can load drawings
    // the user did not scroll to. Same-product images (shared file stem and
    // host as the largest photo) come first. Known CDN thumbnails are upsized.
    const full = (src) =>
        /(^|\.)thdstatic\.com$/.test(new URL(src).hostname) ? src.replace(/_\d+\.(jpe?g|webp)$/i, "_600.$1") : src;
    const stem = (src) => new URL(src).pathname.split("/").pop().replace(/[-_][^-_]*$/, "").replace(/[-_][^-_]*$/, "");
    const found = [];
    for (const img of root.querySelectorAll("img")) {
        const src = img.currentSrc || img.src;
        if (!/^https?:\/\//.test(src) || /\.(svg|gif)(\?|$)/i.test(src)) continue;
        if (img.naturalWidth && img.naturalWidth < 40) continue;
        const { width, height } = img.getBoundingClientRect();
        found.push({ src: full(src), area: width * height });
    }
    const main = found.reduce((a, b) => (b.area > (a?.area || 0) ? b : a), null);
    const rank = (src) =>
        !main ? 1 : new URL(src).host !== new URL(main.src).host ? 2 : stem(src) === stem(main.src) ? 0 : 1;
    ref.images = [...new Set(found.map((f) => f.src))].sort((a, b) => rank(a) - rank(b)).slice(0, 6);
    const boxes = [];
    for (const img of document.images) {
        const { left, top, right, bottom, width, height } = img.getBoundingClientRect();
        if (width < 140 || height < 120 || left < 0 || top < 0 || right > innerWidth || bottom > innerHeight) continue;
        if (getComputedStyle(img).visibility !== "visible" || !img.naturalWidth) continue;
        if (boxes.some((b) => Math.abs(b.x * innerWidth - left) < 5 && Math.abs(b.y * innerHeight - top) < 5)) continue;
        boxes.push({ x: left / innerWidth, y: top / innerHeight, w: width / innerWidth, h: height / innerHeight });
    }
    return { ref, boxes: boxes.sort((a, b) => b.w * b.h - a.w * a.h).slice(0, 3) };
}

// The receiving tab must still be the local editor when the script runs.
export async function deliver(packet) {
    if (location.origin !== "http://localhost:7000" || !/^\/design\/?$/.test(location.pathname)) return "";
    return new Promise((resolve) => {
        const done = (e) => {
            if (e.source === window && e.origin === location.origin && e.data?.ack === packet.requestId)
                finish(e.data.result);
        };
        function finish(value) {
            clearTimeout(timeout);
            removeEventListener("message", done);
            resolve(value);
        }
        const timeout = setTimeout(() => finish(""), 500);
        addEventListener("message", done);
        window.postMessage(packet, location.origin);
    });
}

// Panda accepts JPEG data URLs up to 4 MB and four images per draft.
const MAX_IMAGES = 4;
function toJpeg(canvas) {
    let image = canvas.toDataURL("image/jpeg", 0.93);
    for (let quality = 0.83; image.length > 4_000_000 && quality > 0.2; quality -= 0.1)
        image = canvas.toDataURL("image/jpeg", quality);
    return image;
}

// Download a gallery image in the user's own browser (no cookies), so sites
// that block Panda's server-side browser still provide their drawings.
async function download(url) {
    const response = await fetch(url, { credentials: "omit", referrerPolicy: "no-referrer" });
    const type = response.headers.get("content-type") || "";
    if (!response.ok || !type.startsWith("image/") || /svg/.test(type)) throw Error("Not an image");
    const blob = await response.blob();
    if (blob.size > 20_000_000) throw Error("Image too large");
    const bitmap = await createImageBitmap(blob);
    const scale = Math.min(1, 2000 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    const context = canvas.getContext("2d");
    context.fillStyle = "white"; // transparent product shots stay readable as JPEG
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return toJpeg(canvas);
}

// Panda Build, the desktop app, listens on a loopback port.
const STUDIO = "http://localhost:7101/capture";
async function studioRunning() {
    try {
        const r = await fetch(STUDIO, { signal: AbortSignal.timeout(600) });
        return r.ok && /^Panda (Build|Studio)$/.test((await r.json()).app);
    } catch {
        return false;
    }
}

async function openPanda(packet) {
    if (target.value === "studio") {
        const r = await fetch(STUDIO, {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-Panda-Capture": "1" },
            body: JSON.stringify(packet),
        }).catch(() => null);
        if (!r?.ok) throw Error("Panda Build didn’t respond. Make sure the app is open and try again.");
        window.close();
        return;
    }
    const tab = target.value
        ? await chrome.tabs.get(Number(target.value))
        : await chrome.tabs.create({ url: app, active: false });
    if (!target.value) {
        target.add(new Option("New design · Tab " + (tab.index + 1), String(tab.id)));
        target.value = String(tab.id);
    }
    for (let i = 0; i < 16; i++) {
        if (!target.value || Number(target.value) !== tab.id) throw Error("Destination changed. Try again.");
        const [response] = await chrome.scripting
            .executeScript({ target: { tabId: tab.id }, func: deliver, args: [packet] })
            .catch(() => []);
        if (response?.result) {
            if (response.result !== "ok") throw Error(response.result);
            await chrome.tabs.update(tab.id, { active: true });
            window.close();
            return;
        }
        await new Promise((resolve) => setTimeout(resolve, 200));
    }
    throw Error("Open localhost:7000/design/ and try again. The local editor didn’t respond.");
}

async function preview() {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!/^https?:\/\//.test(tab?.url || "") || tab.url.startsWith(app))
        throw Error("Open a product or drawing in a web tab, then click Send to Panda.");
    const [
        {
            result: { ref, boxes },
        },
    ] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: readProduct });
    const source = new Image();
    source.src = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "png" });
    await source.decode();
    const [current] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (current.id !== tab.id || current.url !== tab.url) throw Error("The tab changed. Reopen Send to Panda.");
    status.textContent = ref.title;
    const details = [...new Set([...ref.specs, ...ref.dimLines])];
    byId("summary").textContent =
        "Page link, " + details.length + " detail" + (details.length === 1 ? "" : "s") + " and " + ref.images.length + " gallery image link" + (ref.images.length === 1 ? "" : "s");
    byId("details").textContent = [ref.url, ...details, ...ref.images].join("\n");
    const choices = byId("choices");
    boxes.push({ x: 0, y: 0, w: 1, h: 1 });
    boxes.forEach(({ x, y, w, h }, i) => {
        const button = document.createElement("button");
        button.textContent = i === boxes.length - 1 ? "Visible tab" : "Image " + (i + 1);
        choices.append(button);
        button.onclick = () => {
            for (const b of choices.children) b.setAttribute("aria-pressed", String(b === button));
            const canvas = document.createElement("canvas");
            const width = w * source.width,
                height = h * source.height,
                scale = Math.min(1, 2000 / Math.max(width, height));
            canvas.width = Math.round(width * scale);
            canvas.height = Math.round(height * scale);
            canvas
                .getContext("2d")
                .drawImage(source, x * source.width, y * source.height, width, height, 0, 0, canvas.width, canvas.height);
            byId("photo").src = toJpeg(canvas);
        };
    });
    choices.firstChild.click();
    // Gallery: the same-product images are preselected, up to the draft limit.
    const gallery = byId("gallery");
    const picked = new Set(ref.images.slice(0, MAX_IMAGES - 1));
    const counter = () => {
        byId("gallery-count").textContent = picked.size
            ? picked.size + " of " + ref.images.length + " will be downloaded and attached"
            : "None selected";
    };
    for (const url of ref.images) {
        const button = document.createElement("button");
        button.title = url;
        button.setAttribute("aria-pressed", String(picked.has(url)));
        const thumb = new Image();
        thumb.alt = "Product image";
        thumb.referrerPolicy = "no-referrer";
        thumb.src = url;
        thumb.onerror = () => button.remove();
        button.append(thumb);
        button.onclick = () => {
            if (picked.has(url)) picked.delete(url);
            else if (picked.size < MAX_IMAGES - 1) picked.add(url);
            button.setAttribute("aria-pressed", String(picked.has(url)));
            counter();
        };
        gallery.append(button);
    }
    byId("gallery-section").hidden = !ref.images.length;
    counter();
    if (await studioRunning()) target.add(new Option("Panda Build (desktop app)", "studio"));
    const tabs = await chrome.tabs.query({ currentWindow: true, url: "http://localhost/*" });
    for (const t of tabs.sort((a, b) => b.lastAccessed - a.lastAccessed)) {
        const u = new URL(t.url);
        if (u.origin !== new URL(app).origin || !/^\/design\/?$/.test(u.pathname) || !u.searchParams.has("edit")) continue;
        target.add(new Option(t.title + " · Tab " + (t.index + 1), String(t.id)));
    }
    target.add(new Option("New design", ""));
    send.onclick = async () => {
        const chosen = ref.images.filter((url) => picked.has(url));
        // Ask for image hosts other than this tab's while the click still counts
        // as a user gesture. Declining sends links only; Panda then tries itself.
        const hosts = [...new Set(chosen.map((url) => new URL(url).origin))]
            .filter((origin) => origin !== new URL(tab.url).origin)
            .map((origin) => origin + "/*");
        const allowed = hosts.length ? chrome.permissions.request({ origins: hosts }).catch(() => false) : true;
        send.disabled = target.disabled = true;
        send.textContent = chosen.length ? "Downloading images…" : "Attaching…";
        try {
            const downloaded = [],
                missed = [];
            const sameOrigin = (url) => new URL(url).origin === new URL(tab.url).origin;
            const granted = await allowed;
            for (const url of chosen) {
                if (!granted && !sameOrigin(url)) {
                    missed.push(url);
                    continue;
                }
                try {
                    downloaded.push(await download(url));
                } catch {
                    missed.push(url);
                }
            }
            send.textContent = "Attaching…";
            const details = byId("include").checked ? ref : { ...ref, specs: [], dimLines: [] };
            await openPanda({
                type: "panda-capture",
                requestId: crypto.randomUUID(),
                // Downloaded images travel as attachments; only failures stay as links.
                ref: { ...details, images: missed, galleryAttached: downloaded.length > 0 },
                image: byId("photo").src,
                images: downloaded,
            });
        } catch (error) {
            status.textContent = error.message;
            send.disabled = target.disabled = false;
            send.textContent = "Attach to design ↗";
        }
    };
    document.querySelector("main").hidden = false;
}
preview().catch((error) => {
    status.textContent = error.message;
});
