// The agent's own browser: a WebContentsView in the app window, on its own
// persistent session. The agent drives it with real input events (no CDP or
// webdriver flags), and the user can watch or take over in the Browser panel.
import fs from "node:fs";
import path from "node:path";
import sharp from "sharp";

const BLOCK_PATTERNS =
    /access denied|verify (?:that )?you are (?:a )?human|are you a robot|unusual traffic|captcha|press (?:&|and) hold|request blocked|attention required|pardon our interruption|bot detection/i;

// Runs in the page. Indexes clickable elements with data-panda-id and returns a
// structured digest. Reads visible content only: no form values or cookies.
const EXTRACT = String.raw`(() => {
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  document.querySelectorAll("[data-panda-id]").forEach((e) => e.removeAttribute("data-panda-id"));
  const root = document.querySelector("main") || document.body;
  const shown = (el) => {
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && cs.visibility !== "hidden" && cs.display !== "none";
  };
  let product = null;
  for (const s of document.querySelectorAll('script[type="application/ld+json"]')) {
    try {
      const walk = (o) => {
        if (!o || typeof o !== "object") return;
        if (Array.isArray(o)) return o.forEach(walk);
        const t = [].concat(o["@type"] || []);
        if (t.includes("Product") && !product)
          product = {
            name: o.name, brand: o.brand?.name || o.brand, model: o.model || o.mpn, sku: o.sku,
            description: clean(o.description).slice(0, 800),
            images: [].concat(o.image || []).slice(0, 12).map((i) => (typeof i === "string" ? i : i?.url)).filter(Boolean),
          };
        Object.values(o).forEach(walk);
      };
      walk(JSON.parse(s.textContent));
    } catch {}
  }
  const specs = [];
  for (const row of document.querySelectorAll("tr, dt")) {
    const cells = row.matches("tr") ? [...row.cells] : [row, row.nextElementSibling];
    if (cells.length !== 2) continue;
    const [a, b] = cells.map((el) => clean(el?.innerText));
    if (a && b && a.length < 80 && b.length < 160) specs.push(a + ": " + b);
    if (specs.length >= 80) break;
  }
  const lines = (root.innerText || "").split("\n").map(clean).filter(Boolean);
  const dims = [...new Set(lines.filter((s) => s.length < 180 && /\d\s*(?:mm|cm|in\b|inch|ft\b|"|”|°|gauge|lb)/i.test(s)))].slice(0, 50);
  const best = (img) => {
    const set = img.getAttribute("srcset") || img.getAttribute("data-srcset") || "";
    let top = img.currentSrc || img.src || img.getAttribute("data-src") || "", w = 0;
    for (const part of set.split(",")) {
      const [u, d] = part.trim().split(/\s+/);
      const n = parseFloat(d) || 0;
      if (u && n > w) { w = n; top = new URL(u, location.href).href; }
    }
    return top;
  };
  const seen = new Set(), images = [];
  for (const img of document.querySelectorAll("img")) {
    const src = best(img);
    if (!/^https?:/.test(src) || /\.svg(\?|$)/i.test(src) || seen.has(src)) continue;
    const r = img.getBoundingClientRect();
    if ((img.naturalWidth && img.naturalWidth < 50) || (r.width && r.width < 30)) continue;
    seen.add(src);
    images.push({ src, alt: clean(img.alt).slice(0, 100), w: img.naturalWidth, h: img.naturalHeight, shown: Math.round(r.width) + "x" + Math.round(r.height) });
    if (images.length >= 40) break;
  }
  for (const u of product?.images || []) if (!seen.has(u)) { seen.add(u); images.push({ src: u, alt: "product data", w: 0, h: 0, shown: "-" }); }
  const links = [], pdfs = [], hrefs = new Set();
  for (const a of document.querySelectorAll("a[href]")) {
    const href = a.href;
    if (!/^https?:/.test(href) || hrefs.has(href)) continue;
    hrefs.add(href);
    const text = clean(a.innerText || a.getAttribute("aria-label")).slice(0, 90);
    if (/\.pdf(\?|#|$)/i.test(href)) pdfs.push({ text, href });
    else if (text && shown(a) && links.length < 60) links.push({ text, href });
  }
  const clickables = [];
  const sel = 'button, [role="button"], [role="tab"], summary, a[href], input:not([type="hidden"]), textarea, select, [onclick]';
  for (const el of document.querySelectorAll(sel)) {
    if (!shown(el)) continue;
    const label = clean(el.innerText || el.getAttribute("aria-label") || el.getAttribute("placeholder") || el.getAttribute("title") || el.value || "").slice(0, 70);
    const typeable = el.matches("input, textarea") && !/^(submit|button|checkbox|radio|file|image|reset)$/i.test(el.type || "");
    if (!label && !typeable) continue;
    const id = clickables.length;
    el.setAttribute("data-panda-id", String(id));
    clickables.push({ id, tag: el.tagName.toLowerCase(), label: label || "(text field)", typeable });
    if (clickables.length >= 90) break;
  }
  return {
    url: location.href, title: document.title, product, specs, dims, images, links, pdfs, clickables,
    text: lines.join("\n").slice(0, 9000),
    scroll: { y: Math.round(scrollY), h: document.documentElement.scrollHeight, vh: innerHeight },
  };
})()`;

export class AgentBrowser {
    constructor({ view, onNavigate, beforeLoad }) {
        this.view = view;
        this.beforeLoad = beforeLoad; // the ad blocker starts before the first page
        this.wc = view.webContents;
        this.status = 0;
        this.lastDigest = null;
        this.inputAt = 0; // when the agent last sent the page a mouse or key event
        this.wc.on("did-navigate", (_e, url, code) => {
            this.status = code;
            onNavigate?.(url);
        });
        this.wc.on("did-navigate-in-page", (_e, url) => onNavigate?.(url));
        this.wc.setWindowOpenHandler(({ url }) => {
            // Keep popups in the same view so the agent never loses track.
            this.wc.loadURL(url).catch(() => {});
            return { action: "deny" };
        });
    }

    // Mouse and key events from the agent, marked so they are not taken for the user's.
    input(event) {
        this.inputAt = Date.now();
        this.wc.sendInputEvent(event);
    }

    async settle(ms = 15000) {
        const started = Date.now();
        while (this.wc.isLoading() && Date.now() - started < ms) await new Promise((r) => setTimeout(r, 200));
        await new Promise((r) => setTimeout(r, 900)); // let client-side rendering finish
    }

    async open(url) {
        if (!/^https?:\/\//i.test(url)) url = "https://" + url;
        this.status = 0;
        await this.beforeLoad?.();
        try {
            await Promise.race([this.wc.loadURL(url), new Promise((r) => setTimeout(r, 20000))]);
        } catch (error) {
            if (!/ERR_ABORTED/.test(error.message)) return { text: `Could not open ${url}: ${error.message}` };
        }
        await this.settle();
        return this.describe();
    }

    async digest() {
        try {
            this.lastDigest = await this.wc.executeJavaScript(EXTRACT, true);
        } catch (error) {
            this.lastDigest = { url: this.wc.getURL(), title: this.wc.getTitle(), text: "", error: error.message, images: [], links: [], pdfs: [], clickables: [], specs: [], dims: [] };
        }
        return this.lastDigest;
    }

    async describe({ withShot = true } = {}) {
        const d = await this.digest();
        const blocked = (this.status >= 400 || BLOCK_PATTERNS.test(d.title + "\n" + d.text.slice(0, 2500))) && d.text.length < 4000;
        const out = [`URL: ${d.url}`, `Title: ${d.title}`];
        if (this.status) out.push(`HTTP ${this.status}`);
        if (blocked)
            out.push(
                "POSSIBLY BLOCKED: the page looks like a bot check or access-denied page. Do not try to solve challenges. Find the same information elsewhere (manufacturer site, other retailers, search). Only if it exists nowhere else, end your turn with a reply asking the user to complete the check in the Browser panel.",
            );
        if (d.product) out.push("PRODUCT DATA: " + JSON.stringify(d.product));
        if (d.specs?.length) out.push("SPECS:\n" + d.specs.join("\n"));
        if (d.dims?.length) out.push("LINES WITH MEASUREMENTS:\n" + d.dims.join("\n"));
        if (d.images?.length)
            out.push(
                "IMAGES (download with download, by index or URL):\n" +
                    d.images.map((im, i) => `[${i}] ${im.alt ? im.alt + " | " : ""}${im.w ? im.w + "x" + im.h : ""} shown ${im.shown} | ${im.src}`).join("\n"),
            );
        if (d.pdfs?.length) out.push("PDF LINKS:\n" + d.pdfs.map((p) => `${p.text || "(pdf)"} | ${p.href}`).join("\n"));
        if (d.clickables?.length)
            out.push(
                "CLICKABLE (browser_action click/type by id):\n" +
                    d.clickables.map((c) => `#${c.id} ${c.tag}${c.typeable ? " [typeable]" : ""}: ${c.label}`).join("\n"),
            );
        if (d.links?.length) out.push("LINKS:\n" + d.links.slice(0, 40).map((l) => `${l.text} | ${l.href}`).join("\n"));
        if (d.scroll) out.push(`Scroll position ${d.scroll.y}/${d.scroll.h} (viewport ${d.scroll.vh})`);
        out.push("PAGE TEXT:\n" + d.text);
        const text = out.join("\n\n").slice(0, 24000);
        const image = withShot ? await this.screenshot() : null;
        return { text, image, blocked };
    }

    async screenshot() {
        try {
            const shot = await this.wc.capturePage();
            if (shot.isEmpty()) return null;
            return await sharp(shot.toPNG()).resize(1280, 1280, { fit: "inside", withoutEnlargement: true }).jpeg({ quality: 78 }).toBuffer();
        } catch {
            return null;
        }
    }

    async center(id) {
        return this.wc.executeJavaScript(
            `(() => { const el = document.querySelector('[data-panda-id="${Number(id)}"]');
              if (!el) return null; el.scrollIntoView({ block: "center", inline: "center" });
              const r = el.getBoundingClientRect(); return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) }; })()`,
        );
    }

    async action({ action, id, text, amount, submit }) {
        const wc = this.wc;
        if (action === "back") {
            if (wc.navigationHistory.canGoBack()) wc.navigationHistory.goBack();
        } else if (action === "forward") {
            if (wc.navigationHistory.canGoForward()) wc.navigationHistory.goForward();
        } else if (action === "scroll") {
            const dy = Number(amount) || 800;
            const before = await wc.executeJavaScript("scrollY").catch(() => 0);
            this.input({ type: "mouseWheel", x: 400, y: 300, deltaX: 0, deltaY: -dy });
            await new Promise((r) => setTimeout(r, 500));
            // Wheel events need a painted view; fall back to script scrolling.
            const after = await wc.executeJavaScript("scrollY").catch(() => 0);
            if (after === before) await wc.executeJavaScript(`window.scrollBy(0, ${dy})`).catch(() => {});
        } else if (action === "click" || action === "type") {
            if (!this.lastDigest) await this.digest();
            const point = await this.center(id);
            if (!point) return { text: `No element #${id} on this page. Call browser_read to refresh the element list.` };
            await new Promise((r) => setTimeout(r, 250));
            for (const type of ["mouseMove", "mouseDown", "mouseUp"])
                this.input({ type, x: point.x, y: point.y, button: "left", clickCount: 1 });
            if (action === "type") {
                await new Promise((r) => setTimeout(r, 150));
                await wc.executeJavaScript(
                    `(() => { const el = document.querySelector('[data-panda-id="${Number(id)}"]'); if (el) { el.focus(); if ("value" in el) el.value = ""; } })()`,
                );
                wc.insertText(String(text || ""));
                if (submit) {
                    this.input({ type: "keyDown", keyCode: "Enter" });
                    this.input({ type: "keyUp", keyCode: "Enter" });
                }
            }
        } else if (action === "enter") {
            this.input({ type: "keyDown", keyCode: "Enter" });
            this.input({ type: "keyUp", keyCode: "Enter" });
        } else {
            return { text: "Unknown action. Use click, type, enter, scroll, back or forward." };
        }
        await new Promise((r) => setTimeout(r, 700));
        await this.settle();
        return this.describe();
    }

    async search(query) {
        const engines = [
            {
                url: "https://html.duckduckgo.com/html/?q=" + encodeURIComponent(query),
                pick: `[...document.querySelectorAll(".result")].slice(0, 10).map((r) => ({ title: r.querySelector(".result__a")?.innerText?.trim(), url: (() => { const a = r.querySelector(".result__a"); if (!a) return ""; try { const u = new URL(a.href); return u.searchParams.get("uddg") || a.href; } catch { return a.href; } })(), snippet: r.querySelector(".result__snippet")?.innerText?.trim() })).filter((r) => r.title && r.url)`,
            },
            {
                url: "https://www.bing.com/search?q=" + encodeURIComponent(query),
                pick: `[...document.querySelectorAll("li.b_algo")].slice(0, 10).map((r) => ({ title: r.querySelector("h2")?.innerText?.trim(), url: r.querySelector("h2 a")?.href, snippet: r.querySelector("p, .b_caption")?.innerText?.trim() })).filter((r) => r.title && r.url)`,
            },
        ];
        await this.beforeLoad?.();
        for (const engine of engines) {
            try {
                await Promise.race([this.wc.loadURL(engine.url), new Promise((r) => setTimeout(r, 15000))]);
            } catch {}
            await this.settle(10000);
            const results = await this.wc.executeJavaScript(engine.pick).catch(() => []);
            if (results?.length)
                return {
                    text:
                        `Search results for "${query}":\n` +
                        results.map((r, i) => `${i + 1}. ${r.title}\n   ${r.url}\n   ${(r.snippet || "").slice(0, 240)}`).join("\n"),
                };
        }
        return { text: `No search results for "${query}". Try different words, or open a site directly.` };
    }

    /** Download URLs (or image indices from the last digest) into dir with this browser's session. */
    async download(refs, dir) {
        fs.mkdirSync(dir, { recursive: true });
        const saved = [];
        const failures = [];
        const referer = this.wc.getURL();
        let n = fs.readdirSync(dir).length;
        for (const ref of refs.slice(0, 8)) {
            const url = (/^\d+$/.test(String(ref)) ? this.lastDigest?.images?.[Number(ref)]?.src : String(ref))?.replace(/&amp;/g, "&");
            if (!url || !/^https?:\/\//.test(url)) {
                failures.push(`${ref}: not a URL or image index`);
                continue;
            }
            try {
                // Electron's fetch refuses a Referer from another origin, so only
                // send it same-origin, and retry without it if it is refused.
                const sameOrigin = /^https?:/.test(referer) && new URL(referer).origin === new URL(url).origin;
                const response = await this.wc.session
                    .fetch(url, { headers: sameOrigin ? { Referer: referer } : {} })
                    .catch((e) => (sameOrigin ? this.wc.session.fetch(url) : Promise.reject(e)));
                if (!response.ok) throw Error("HTTP " + response.status);
                const type = response.headers.get("content-type") || "";
                const bytes = Buffer.from(await response.arrayBuffer());
                if (bytes.length > 40_000_000) throw Error("larger than 40 MB");
                const base = (new URL(url).pathname.split("/").pop() || "file").replace(/[^\w.-]+/g, "_").slice(0, 60);
                const stem = String(++n).padStart(2, "0") + "-" + base.replace(/\.[^.]+$/, "");
                if (/pdf/.test(type) || bytes.subarray(0, 4).toString() === "%PDF") {
                    const file = path.join(dir, stem + ".pdf");
                    fs.writeFileSync(file, bytes);
                    saved.push({ url, file, kind: "pdf" });
                } else if (/^image\//.test(type) || /\.(jpe?g|png|webp|avif|gif)$/i.test(url)) {
                    // Normalize to PNG/JPEG so every tool can read it.
                    const meta = await sharp(bytes).metadata();
                    const ext = meta.format === "png" ? "png" : "jpg";
                    const file = path.join(dir, stem + "." + ext);
                    const img = sharp(bytes).flatten({ background: "#ffffff" });
                    fs.writeFileSync(file, ext === "png" ? await img.png().toBuffer() : await img.jpeg({ quality: 92 }).toBuffer());
                    saved.push({ url, file, kind: "image", width: meta.width, height: meta.height });
                } else {
                    failures.push(`${url}: unsupported type ${type || "unknown"}`);
                }
            } catch (error) {
                failures.push(`${url}: ${error.message}`);
            }
        }
        return { saved, failures };
    }
}
