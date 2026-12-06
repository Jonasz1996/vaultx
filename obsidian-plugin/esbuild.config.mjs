// Bouwt main.js voor Obsidian (één CommonJS-bestand; obsidian zelf levert de app).
import { resolve } from "node:path";
import { build } from "esbuild";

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
  // crypto.ts staat in de webinterface; hash-wasm komt uit de node_modules van deze plugin.
  nodePaths: [resolve("node_modules")],
  logLevel: "info",
});
