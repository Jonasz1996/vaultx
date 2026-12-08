// Bouwt main.js voor Obsidian (één CommonJS-bestand; obsidian zelf levert de app) en
// vaultx-notes.mjs, het commando om een gewone map te synchroniseren zonder Obsidian-plugin (Node 20+).
import { resolve } from "node:path";
import { build } from "esbuild";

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
  banner: { js: "#!/usr/bin/env node" },
  sourcemap: false,
  // Leesbaar gelaten: wie het master password intypt, kan nalezen wat ermee gebeurt.
  minify: false,
  nodePaths,
  logLevel: "info",
});
