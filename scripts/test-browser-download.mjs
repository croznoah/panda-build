// Run with electron: downloads must work after the agent browser has moved
// to another site, such as a search engine (a cross-origin Referer is refused).
import { app, BaseWindow, WebContentsView, session } from "electron";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { AgentBrowser } from "../src/main/agent-browser.js";

app.whenReady().then(async () => {
    const win = new BaseWindow({ width: 900, height: 700, show: false });
    const view = new WebContentsView({ webPreferences: { session: session.fromPartition("persist:download-test") } });
    win.contentView.addChildView(view);
    const browser = new AgentBrowser({ view, onNavigate: () => {} });
    await browser.search("everbilt gate latch");
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "panda-dl-"));
    const r = await browser.download(["https://pdqfencesupply.com/cdn/shop/files/everbilt-fence-gate-latches-slide-bolts-24447-64_600.jpg?v=1758082400&width=1024"], dir);
    const files = fs.readdirSync(dir);
    console.log(files.length === 1 ? "PASS download after search: " + files[0] : "FAIL " + JSON.stringify(r).slice(0, 400));
    fs.rmSync(dir, { recursive: true, force: true });
    app.exit(files.length === 1 ? 0 : 1);
});
