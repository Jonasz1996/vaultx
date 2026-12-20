// Bouwt src/viewer/markdownEntry.ts naar backend/app/static/vendor/vaultx-markdown.iife.js voor de
// media-viewer (backlog 96). Met --check: niets schrijven, enkel falen als het bestand verouderd is.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { build } from "vite";

const here = (p) => fileURLToPath(new URL(p, import.meta.url));
const OUT = here("../../backend/app/static/vendor/vaultx-markdown.iife.js");
const check = process.argv.includes("--check");

const result = await build({
  configFile: false,
  logLevel: "warn",
  resolve: {
    alias: [
      { find: /^\.\/extras$/, replacement: here("../src/viewer/extrasStub.ts") },
      // ../i18n en ./i18n (niet ../i18n/core): enkel de Nederlandse teksten van Notities, zonder React.
      { find: /^(\.\.?\/)+i18n(\/index)?$/, replacement: here("../src/viewer/i18nStub.ts") },
    ],
  },
  define: { "process.env.NODE_ENV": '"production"' },
  build: {
    write: false,
    minify: true,
    lib: { entry: here("../src/viewer/markdownEntry.ts"), formats: ["iife"], name: "VaultXMarkdown" },
  },
});
const outputs = (Array.isArray(result) ? result : [result]).flatMap((r) => r.output);
const js = outputs.find((o) => o.type === "chunk");
const code = `/* VaultX Markdown voor de media-viewer; gegenereerd met npm run viewer-md, niet met de hand wijzigen. */\n${js.code}`;

if (check) {
  let current = "";
  try {
    current = readFileSync(OUT, "utf8");
  } catch {
    // ontbreekt
  }
  if (current !== code) {
    console.error(`${OUT} is verouderd: draai npm run viewer-md in frontend/ en commit het resultaat.`);
    process.exit(1);
  }
  console.log("vaultx-markdown.iife.js is bijgewerkt.");
} else {
  const { writeFileSync } = await import("node:fs");
  writeFileSync(OUT, code);
  console.log(`geschreven: ${OUT} (${Math.round(code.length / 1024)} KiB)`);
}
