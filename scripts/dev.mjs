// Starts Vite and launches Electron against it.
import { createServer } from "vite";
import { spawn } from "node:child_process";
import electron from "electron";

const server = await createServer({ configFile: "vite.config.js" });
await server.listen();
const url = `http://localhost:${server.config.server.port}/`;
const child = spawn(electron, ["."], { stdio: "inherit", env: { ...process.env, VITE_DEV_URL: url } });
child.on("close", async (code) => {
    await server.close();
    process.exit(code ?? 0);
});
