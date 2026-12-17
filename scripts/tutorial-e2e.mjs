// Run after npm run build. Use throwaway profiles and dummy credentials only.
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { _electron as electron } from "playwright-core";
import { appWindow } from "./app-window.mjs";

fs.mkdirSync("test-output", { recursive: true });
for (const mode of ["missing", "environment", "gateway"]) {
    const root = fs.mkdtempSync(path.resolve("test-output/tutorial-"));
    const profile = path.join(root, "profile");
    // Nonempty blanks prevent the development .env loader from filling these.
    const app = await electron.launch({ args: ["."], env: {
        ...process.env, PANDA_USER_DATA: profile, PANDA_PROJECTS: path.join(root, "projects"),
        PANDA_API_KEY: " ", OPENROUTER_API_KEY: mode === "environment" ? "test-env" : " ",
        PANDA_API_BASE: mode === "gateway" ? "https://gateway.invalid/v1" : "https://openrouter.ai/api/v1",
    } });
    try {
        const page = await appWindow(app);
        page.setDefaultTimeout(6000);
        const dialog = page.getByRole("dialog");
        const click = name => page.getByRole("button", { name, exact: true }).click();
        const errors = [];
        page.on("pageerror", e => errors.push(e.message));
        const shot = async name => {
            if (mode !== "missing") return;
            await page.mouse.move(2, 2);
            await page.waitForTimeout(350);
            await dialog.screenshot({ path: path.join(root, name + ".png") });
        };
        const tab = name => dialog.getByRole("tab", {name, exact:true}).click();
        await dialog.waitFor({ timeout: 30000 });
        console.log(mode, root);
        await shot("1-chat");
        await click("Next");
        await shot("2-browser");
        await dialog.getByText("Open the bearing drawing").click();
        await shot("2-drawing");
        await tab("3D view");
        await shot("2-bearing");
        await click("Next");
        await shot("3-model");
        await page.getByRole("slider").press("ArrowRight");
        await page.getByText("23 mm", { exact: true }).waitFor();
        await click("Next");
        await tab("Screws");
        await shot("4-hardware");
        await click("Next");
        await shot("5-motion");
        await page.getByRole("slider").press("End");
        await page.getByText("Output -180°").waitFor();
        await click("Next");
        await shot("6-displacement");
        await tab("Stress");
        await shot("6-stress");
        await click("Next");
        await shot("7-history");
        await tab("8 mm");
        await page.getByText(/68.9 g/).waitFor();
        await click("Next");
        await tab("BOM");
        await shot("8-export");
        assert.deepEqual(errors, []);
        const finish = async () => {
            await click("Finish tour");
            await dialog.waitFor({ state: "hidden" });
        };
        if (mode === "environment") {
            await finish();
            continue;
        }
        await click("Set up access");
        if (mode === "gateway") {
            await page.getByLabel("Gateway token", { exact: true }).waitFor();
            assert.equal(await dialog.getByRole("link").count(), 0);
            await click("Set up later");
            continue;
        }
        await shot("9-key");
        await page.evaluate(() => document.documentElement.dataset.theme = "dark");
        await shot("9-dark");
        await click("Chat");
        await click("OpenRouter");
        await page.getByLabel("OpenRouter API key", { exact: true }).waitFor();


        await click("Back");
        await click("Skip tour");
        await click("Set up later");
        await page.reload();
        await click("Replay tutorial");
        await click("Skip tour");
        const input = page.getByLabel("OpenRouter API key", { exact: true });
        assert.equal(await input.getAttribute("type"), "password");
        assert.ok(await page.getByRole("button", { name: "Save and finish" }).isDisabled());
        await input.fill("  test-local  ");
        await input.press("Enter");
        await dialog.waitFor({ state: "hidden" });
        assert.equal(JSON.parse(fs.readFileSync(path.join(profile, "settings.json"))).apiKey, "test-local");
        await page.reload();
        await click("Replay tutorial");
        await click("Export");
        await finish();
    } finally {
        await app.close();
    }
}
