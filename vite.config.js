import { defineConfig } from "vite";
import { svelte } from "@sveltejs/vite-plugin-svelte";

export default defineConfig({
    root: "src/renderer",
    base: "./",
    plugins: [svelte()],
    build: { outDir: "../../dist", emptyOutDir: true, chunkSizeWarningLimit: 1500 },
    server: { port: 5199, strictPort: true },
});
