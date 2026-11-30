// Grens op wat de browser bij het openen van VaultX downloadt (backlog 39). De eerste download is
// index.html met zijn script en modulepreloads; de rest (Notities, kluis, Mermaid) laadt per pagina.
// Na `npm run build`: node scripts/bundle-budget.mjs
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { gzipSync } from "node:zlib";

const DIST = new URL("../dist/", import.meta.url).pathname;
const BUDGET = {
  // gzip, in KiB
  initial: 160,
  notes: 80,
  vault: 80,
};

const gz = (file) => gzipSync(readFileSync(join(DIST, file))).length / 1024;
const html = readFileSync(join(DIST, "index.html"), "utf8");
const initialFiles = [...html.matchAll(/(?:src|href)="\/(assets\/[^"]+\.js)"/g)].map((m) => m[1]);
const assets = readdirSync(join(DIST, "assets"));
const chunk = (prefix) => {
  const name = assets.find((f) => f.startsWith(`${prefix}-`) && f.endsWith(".js"));
  if (!name) throw new Error(`Geen chunk ${prefix}-*.js in dist/assets`);
  return `assets/${name}`;
};

const rows = [
  ["initial", initialFiles.reduce((n, f) => n + gz(f), 0), initialFiles.length + " bestanden"],
  ["notes", gz(chunk("Notes")), chunk("Notes")],
  ["vault", gz(chunk("Vault")), chunk("Vault")],
];
let failed = false;
for (const [name, size, what] of rows) {
  const ok = size <= BUDGET[name];
  failed ||= !ok;
  console.log(`${ok ? "OK  " : "FOUT"} ${name.padEnd(8)} ${size.toFixed(1).padStart(6)} KiB gzip (grens ${BUDGET[name]}) ${what}`);
}
const total = assets.filter((f) => f.endsWith(".js")).reduce((n, f) => n + statSync(join(DIST, "assets", f)).size, 0);
console.log(`     alles    ${(total / 1024 / 1024).toFixed(1)} MiB (ook wat pas laadt als je het nodig hebt)`);
if (failed) {
  console.error("Te groot: laad de zware bibliotheek pas waar ze nodig is (import()).");
  process.exit(1);
}
