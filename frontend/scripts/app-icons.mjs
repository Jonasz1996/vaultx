// De pictogrammen om VaultX als app te installeren (backlog 249), uit hetzelfde logo als
// public/favicon.svg. Opnieuw maken na een nieuw logo (Playwright met Chromium, zoals de e2e-tests):
//
//     cd frontend && node scripts/app-icons.mjs
//
// - app-192.png en app-512.png: het logo zoals de favicon (afgeronde hoeken, doorzichtig erbuiten);
// - app-maskable-512.png: tot aan de rand gevuld, het logo binnen de veilige cirkel (80 %), want
//   Android knipt er zelf een vorm uit;
// - app-180.png: voor iOS (Zet op beginscherm), ook tot aan de rand: iOS rondt zelf af.
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import path from "node:path";

const require = createRequire(path.join(process.cwd(), "noop.js"));
const { chromium } = require("playwright");

const BLUE = "#2f5bea";
const V = (scale) =>
  `<g transform="translate(16 16.5) scale(${scale}) translate(-16 -16.5)">` +
  `<path d="M9 9l7 15 7-15" fill="none" stroke="#fff" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/></g>`;
const svg = (size, { rounded, scale }) =>
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="${size}" height="${size}">` +
  `<rect width="32" height="32" ${rounded ? 'rx="7" ' : ""}fill="${BLUE}"/>${V(scale)}</svg>`;

const ICONS = [
  ["app-192.png", 192, { rounded: true, scale: 1 }],
  ["app-512.png", 512, { rounded: true, scale: 1 }],
  ["app-maskable-512.png", 512, { rounded: false, scale: 0.8 }],
  ["app-180.png", 180, { rounded: false, scale: 0.85 }],
];

const out = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "public");
const browser = await chromium.launch();
try {
  for (const [name, size, opts] of ICONS) {
    const page = await browser.newPage({ viewport: { width: size, height: size }, deviceScaleFactor: 1 });
    await page.setContent(`<!doctype html><body style="margin:0">${svg(size, opts)}</body>`);
    await page.screenshot({ path: path.join(out, name), omitBackground: true });
    await page.close();
    console.log(name);
  }
} finally {
  await browser.close();
}
