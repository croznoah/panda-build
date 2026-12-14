# Send to Panda

1. Open Panda Build (the desktop app). The older web editor at http://localhost:7000/design/ also works as a destination.
2. Open `chrome://extensions`, enable Developer mode, click **Load unpacked**, and select the folder containing this manifest.json.
3. Open the product page in the same Chrome window. Scroll the product photo or dimensioned drawing into view. Click **Send to Panda** in the extensions menu.
4. Preview the image or visible tab. Under **Product images**, pick up to three gallery images, such as the dimensioned drawing. The extension downloads them in your browser, without cookies, and attaches them, so sites that block Panda's own browser still work. The first time, Chrome asks to let it read images from the store's image server (for example images.thdstatic.com). If you decline, Panda gets the links only and tries to load them itself. Expand the details to review the link and extracted measurements. Choose **Panda Build (desktop app)** (listed when the app is open) or a web editor tab, and click **Attach to design**. In Panda Build the capture appears as a draft in the open design; review it and press Enter.
5. Repeat for other views. Panda accepts four images per draft. Review the attachments in chat and press Send when ready.

The extension reads the active tab only when invoked. It takes a single screenshot and can crop fully visible images. The only remote requests are downloads of the gallery images you select. Chrome's localhost permission covers all ports. The extension checks for Panda Build on port 7101 or the local editor on port 7000 before delivering anything. It has no background worker, cookies permission or saved browsing history. The page link excludes its query string and fragment. Screenshots and page text can contain personal information. Check the preview before sharing.

Only pages you can view in Chrome can be captured. The extension cannot sign you in, bypass a challenge, or keep browsing a tab. Changing the original page requires another capture. After you send your prompt, the local app stores your design and passes its references to the configured AI provider.

Run `npm run test:design:extension` with Panda running and a recent Chromium for Testing installed via Patchright. Set CHROMIUM_PATH to override the executable. This test uses a temporary browser profile and intercepts the model request.
