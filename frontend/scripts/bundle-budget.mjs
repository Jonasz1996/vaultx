// Grens op wat de browser downloadt (backlog 39 en 172). De eerste download is index.html met zijn
// script en alles wat dat statisch importeert; elke pagina laadt daarna haar eigen stukken. Mermaid,
// KaTeX, Cytoscape, elk en highlight.js horen nooit in de eerste download of statisch in een pagina:
// ze laden pas (import()) als een notitie een diagram, wiskunde of code bevat.
//
// Na `npm run build` (die schrijft ook node_modules/.cache/vaultx/chunks.json, zie vite.config.ts):
//   node scripts/bundle-budget.mjs
import { existsSync, readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { gzipSync } from "node:zlib";

const ROOT = new URL("../", import.meta.url).pathname;
const DIST = join(ROOT, "dist");
const MAP = join(ROOT, "node_modules/.cache/vaultx/chunks.json");

// gzip, in KiB. De eerste download was 133 KiB bij backlog 172; een pagina telt enkel wat ze bovenop
// de eerste download haalt.
// Een taalbestand (src/i18n/locales/<taal>.json) laadt apart, vóór de eerste render; elk telt apart.
// De teksten van een pagina (src/i18n/locales/<taal>/<naam>.json) laden met die pagina; elk apart.
export const BUDGET = { initial: 145, locale: 30, namespace: 20 };
export const PAGES = [
  ["src/pages/Notes.tsx", "Notities", 95],
  // Mijn kluis: 95.7 KiB tot backlog 267 de EFF-woordenlijst, de QR-code en zelden gebruikte vensters apart
  // liet laden (56.9 KiB).
  ["src/pages/Vault.tsx", "Mijn kluis", 75],
  ["src/pages/Configs.tsx", "Configs-kluis", 40],
  // Links: 34 KiB tot backlog 255 de vensters en de leesbare kopie (met DOMPurify) apart liet laden.
  ["src/pages/Links.tsx", "Links", 25],
];
// npm-pakketten die apart moeten blijven (naam of begin van de naam).
export const LAZY = [
  ["Mermaid", /^(mermaid|@mermaid-js\/)/],
  ["KaTeX", /^katex$/],
  ["Cytoscape", /^cytoscape/],
  ["elk", /^elkjs$/],
  ["highlight.js", /^highlight\.js$/],
];

/** Alles wat `file` statisch (import, geen import()) binnenhaalt, het bestand zelf inbegrepen. */
export function closure(byFile, file, seen = new Set()) {
  if (seen.has(file)) return seen;
  seen.add(file);
  for (const dep of byFile.get(file)?.imports ?? []) closure(byFile, dep, seen);
  return seen;
}

/** Welke pakketten uit LAZY in deze bestanden zitten: [[naam, [pakketten]]]. */
export function lazyIn(byFile, files) {
  const packages = new Set([...files].flatMap((f) => byFile.get(f)?.packages ?? []));
  return LAZY.map(([name, re]) => [name, [...packages].filter((p) => re.test(p))]).filter(([, found]) => found.length);
}

function main() {
  if (!existsSync(MAP)) {
    console.error(`${MAP} ontbreekt: bouw eerst (npm run build).`);
    process.exit(2);
  }
  const { chunks } = JSON.parse(readFileSync(MAP, "utf8"));
  const byFile = new Map(chunks.map((c) => [c.file, c]));
  const html = readFileSync(join(DIST, "index.html"), "utf8");
  const entry = /<script type="module"[^>]*src="\/(assets\/[^"]+\.js)"/.exec(html)?.[1];
  if (!entry || !byFile.has(entry) || !existsSync(join(DIST, entry))) {
    console.error("dist/index.html en chunks.json horen niet bij elkaar: bouw opnieuw (npm run build).");
    process.exit(2);
  }
  const gz = (file) => gzipSync(readFileSync(join(DIST, file))).length / 1024;
  const sum = (files) => [...files].reduce((n, f) => n + gz(f), 0);
  const initial = closure(byFile, entry);
  // Wat index.html zelf vooraf laadt, hoort in dezelfde set (zo telt het ook als Vite iets toevoegt).
  for (const m of html.matchAll(/(?:src|href)="\/(assets\/[^"]+\.js)"/g)) closure(byFile, m[1], initial);

  let failed = false;
  const line = (ok, label, size, limit, what) => {
    failed ||= !ok;
    console.log(`${ok ? "OK  " : "FOUT"} ${label.padEnd(15)} ${size.toFixed(1).padStart(6)} KiB gzip (grens ${limit}) ${what}`);
  };
  const report = (label, files) => {
    const found = lazyIn(byFile, files);
    for (const [name, packages] of found) {
      failed = true;
      console.log(`FOUT ${label}: ${name} (${packages.join(", ")}) zit erin; laad het met import() waar het nodig is`);
    }
  };

  const first = sum(initial);
  line(first <= BUDGET.initial, "eerste download", first, BUDGET.initial, `${initial.size} bestand(en)`);
  report("eerste download", initial);
  for (const [facade, label, limit] of PAGES) {
    const page = chunks.find((c) => c.facade === facade);
    if (!page) {
      failed = true;
      console.log(`FOUT ${label}: geen eigen stuk voor ${facade} (wordt de pagina niet meer lui geladen?)`);
      continue;
    }
    const files = [...closure(byFile, page.file)].filter((f) => !initial.has(f));
    const size = sum(files);
    line(size <= limit, label, size, limit, `bovenop de eerste download, ${files.length} bestand(en)`);
    report(label, files);
  }
  const locales = chunks.filter((c) => /^src\/i18n\/locales\/[^/]+\.json$/.test(c.facade ?? ""));
  if (!locales.length) {
    failed = true;
    console.log("FOUT talen: geen apart taalbestand gevonden (zitten de talen weer in de eerste download?)");
  }
  for (const c of locales) {
    const label = `taal ${c.facade.replace(/^.*\/(.+)\.json$/, "$1")}`;
    line(!initial.has(c.file) && gz(c.file) <= BUDGET.locale, label, gz(c.file), BUDGET.locale, "apart, vóór de eerste render");
  }
  const spaces = chunks.filter((c) => /^src\/i18n\/locales\/[^/]+\/[^/]+\.json$/.test(c.facade ?? ""));
  for (const c of spaces) {
    const label = `taal ${c.facade.replace(/^.*\/([^/]+)\/([^/]+)\.json$/, "$1/$2")}`;
    line(!initial.has(c.file) && gz(c.file) <= BUDGET.namespace, label, gz(c.file), BUDGET.namespace, "apart, met de pagina");
  }
  const apart = LAZY.map(([name, re]) => [name, chunks.filter((c) => c.packages.some((p) => re.test(p))).length]);
  console.log(`     apart    ${apart.map(([n, k]) => `${n} ${k}`).join(", ")} stuk(ken), enkel via import()`);
  const total = readdirSync(join(DIST, "assets"))
    .filter((f) => f.endsWith(".js"))
    .reduce((n, f) => n + statSync(join(DIST, "assets", f)).size, 0);
  console.log(`     alles    ${(total / 1024 / 1024).toFixed(1)} MiB (ook wat pas laadt als je het nodig hebt)`);
  if (failed) {
    console.error("Te groot of te vroeg geladen: laad de zware bibliotheek pas waar ze nodig is (import()).");
    process.exit(1);
  }
}

// Enkel als script (node scripts/bundle-budget.mjs), niet bij import in de test.
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) main();
