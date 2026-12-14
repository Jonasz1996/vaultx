// Bouwt main.js voor Obsidian (één CommonJS-bestand; obsidian zelf levert de app),
// vaultx-notes.mjs, het commando om een gewone map te synchroniseren zonder Obsidian-plugin, en
// vaultx-ssh-agent.mjs, de SSH-agent met de sleutels uit de kluis (beide Node 20+).
import { resolve } from "node:path";
import { build } from "esbuild";
// Dezelfde licentiekop als de downloads uit VaultX (frontend/vite.config.ts); esbuild laat het
// /*! … */-commentaar van de meegebundelde pakketten (hash-wasm, MIT) zelf staan, onderaan.
import { licenseHeader } from "../frontend/scripts/license-header.mjs";

// crypto.ts staat in de webinterface; hash-wasm komt uit de node_modules van deze plugin.
const nodePaths = [resolve("node_modules")];

await build({
  entryPoints: ["src/main.ts"],
  bundle: true,
  format: "cjs",
  platform: "browser",
  target: "es2022",
  external: ["obsidian", "electron"],
  outfile: "main.js",
  banner: { js: licenseHeader("VaultX Sync for Obsidian") },
  sourcemap: false,
  minify: true,
  nodePaths,
  logLevel: "info",
});

await build({
  entryPoints: ["src/vaultx-notes.ts"],
  bundle: true,
  format: "esm",
  platform: "node",
  target: "node20",
  outfile: "vaultx-notes.mjs",
  banner: { js: `#!/usr/bin/env node\n${licenseHeader("vaultx-notes")}` },
  sourcemap: false,
  // Leesbaar gelaten: wie het master password intypt, kan nalezen wat ermee gebeurt.
  minify: false,
  nodePaths,
  logLevel: "info",
});

await build({
  entryPoints: ["src/vaultx-ssh-agent.ts"],
  bundle: true,
  format: "esm",
  platform: "node",
  target: "node20",
  outfile: "vaultx-ssh-agent.mjs",
  banner: { js: `#!/usr/bin/env node\n${licenseHeader("vaultx-ssh-agent")}` },
  sourcemap: false,
  // Leesbaar gelaten, om dezelfde reden als vaultx-notes.mjs.
  minify: false,
  nodePaths,
  logLevel: "info",
});
