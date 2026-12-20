#!/usr/bin/env node
// VaultX Invuller inpakken: één bron (deze map), twee doelen met elk hun eigen manifest.
//
//   node extension/build.mjs <uitmap> [--unpacked] [--update-url https://vaultx.example/api/v1/browser-extensions/updates.json]
//
// maakt in <uitmap>:
//   vaultx-invuller-<versie>-chromium.zip   Chrome, Edge, Chromium, Brave (map vaultx-invuller/ erin,
//                                           om uit te pakken en als uitgepakte extensie te laden)
//   vaultx-invuller-<versie>-store.zip      dezelfde bestanden met manifest.json bovenaan, om op te
//                                           laden in de Chrome Web Store of Edge Add-ons
//                                           (docs/invuller-store.md; de winkel werkt de extensie bij)
//   vaultx-invuller-<versie>-firefox.xpi    Firefox, LibreWolf, Zen (niet ondertekend)
//   vaultx-invuller-chromium.zip, vaultx-invuller-firefox.xpi   dezelfde, met een vaste naam
// Elk pakket krijgt LICENSE mee (de GNU AGPL-3.0 uit de map erboven, Jonas 14/12: ook voor de
// extensies en de clients); de Docker-build kopieert die mee (docker/frontend.Dockerfile).
//   versie.json                             versie, bestandsnamen en sha256 (de pagina
//                                           Browserextensies en het popupvenster lezen dit)
// en met --unpacked ook de mappen chromium/ en firefox/ (voor web-ext lint en tests).
// --update-url zet gecko.update_url in de Firefox-manifest (client-apps 14/12, punt 1): enkel voor
// de workflow die de XPI laat ondertekenen, want het adres hoort bij jouw VaultX en niet in de repo.
//
// Verschillen tussen de twee manifests (de bron-manifest.json werkt in beide om te ontwikkelen):
//   chromium  background.service_worker; geen browser_specific_settings
//   firefox   background.scripts (Firefox kent geen service worker voor extensies); gecko-id,
//             strict_min_version 140 en data_collection_permissions (verplicht op AMO sinds
//             november 2025); geen storage.managed_schema (Firefox leest policies.json, 3rdparty)
//             en geen permissie offscreen (enkel Chromium)
//
// Geen npm-pakketten nodig: de zip schrijven we zelf (zlib), met vaste datums, zodat dezelfde
// bron altijd dezelfde bestanden (en sha256) geeft.
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, statSync, writeFileSync } from "node:fs";
import { createHash } from "node:crypto";
import { dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import { deflateRawSync } from "node:zlib";

const SRC = dirname(fileURLToPath(import.meta.url));
// Niet in de pakketten: tests, dit script en wat lokaal ontstaat.
const SKIP = new Set(["test", "build.mjs", "dist", "node_modules", "web-ext-artifacts", ".DS_Store"]);

/** Alle bestanden van de extensie: [[pad met /, inhoud]], gesorteerd. */
export function sourceFiles(src = SRC) {
  const out = [];
  const walk = (dir) => {
    for (const name of readdirSync(dir).sort()) {
      if (SKIP.has(name)) continue;
      const full = join(dir, name);
      if (statSync(full).isDirectory()) walk(full);
      else out.push([relative(src, full).split(sep).join("/"), readFileSync(full)]);
    }
  };
  walk(src);
  return out;
}

/**
 * De bestanden van de pakketten: de extensie en LICENSE uit de map erboven (de licentie van heel
 * VaultX). Ontbreekt die (een build met enkel deze map), dan zonder, met een waarschuwing: een
 * update mag daar niet op stuklopen.
 */
export function packageFiles(src = SRC, license = join(src, "..", "LICENSE")) {
  const files = sourceFiles(src);
  if (existsSync(license)) files.push(["LICENSE", readFileSync(license)]);
  else console.warn(`VaultX Invuller: ${license} niet gevonden, de pakketten gaan zonder LICENSE`);
  return files.sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
}

/** Een https-adres voor gecko.update_url, of een fout. */
export function checkUpdateUrl(url) {
  let parsed;
  try {
    parsed = new URL(url);
  } catch {
    throw new Error(`--update-url is geen geldig adres: ${url}`);
  }
  if (parsed.protocol !== "https:") throw new Error("--update-url moet https zijn (Firefox weigert anders)");
  return parsed.href;
}

/**
 * Vaste publieke sleutel voor de uitgepakte Chromium-extensie: Chrome leidt het extensie-ID daaruit
 * af in plaats van uit de map waarin je de zip uitpakt. Zonder sleutel gaf elke update in een andere
 * map (Windows pakt "vaultx-invuller-0.9.16-chromium.zip" uit naar een map met de versie in de naam)
 * een tweede extensie met een nieuw ID: opnieuw aanmelden en de oude verwijderen. De private sleutel
 * bestaat niet meer en is niet nodig (enkel om een .crx te tekenen). ID: cknibemnkmmjdcnbknddiffjahcfapea.
 * Niet in het winkelpakket: de Chrome Web Store weigert een manifest met "key".
 */
export const CHROMIUM_KEY =
  "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAt5Qhs46yhfhycIOQFyV00uvPm87oAd5gtinTgVCeNEqUcQUFZLb9rnoLvmMWLBGD+nr7SrZJXDm9gQmbhz8iJTif0IX409TYw/gUjjrGiMerQzF6+9kbcaMJLfOsbe2oEbV4v4EKtP+8wmE6hq+fnckU3BSfhxITPBTXHu0KiNJwueKMZIw5kGm0+my0kR1nQ/E8/yVZS6KH7Lf7FwPVr1t7nvt/Uv+jdS9m5lVHmJMfEdwbWlHHhThd/eoj77wh/2nu3NL4qpir7mPCzfnSi/tL6FKUkB6fbK/fZld9uaP3r4ZxL4TExaFdlZwd8ETozCMASeAuRzRqObyXLHMqfwIDAQAB"; // gitleaks:allow (publieke sleutel van de extensie, geen geheim)
export const CHROMIUM_ID = "cknibemnkmmjdcnbknddiffjahcfapea";

/** De twee manifests uit de bron-manifest; updateUrl enkel voor Firefox (ondertekende XPI). */
export function manifests(base, { updateUrl = null } = {}) {
  const chromium = structuredClone(base);
  chromium.background = { service_worker: base.background.service_worker };
  delete chromium.browser_specific_settings;

  const firefox = structuredClone(base);
  firefox.background = { scripts: base.background.scripts };
  delete firefox.storage;
  // Offscreen-documenten (klembord vanuit de service worker) kent enkel Chromium; Firefox schrijft
  // het klembord vanuit zijn achtergrondpagina.
  firefox.permissions = base.permissions.filter((p) => p !== "offscreen");
  firefox.browser_specific_settings = {
    gecko: {
      id: base.browser_specific_settings.gecko.id,
      strict_min_version: "140.0",
      // Wat de extensie de browser uit stuurt, ook al is het enkel naar je eigen VaultX (Mozilla
      // telt dat mee): aanmeldgegevens van de kluis, de bladwijzers van het VaultX-profiel en de
      // host waar ze iets invulde (inzicht op Mijn kluis). Firefox toont dit bij het installeren.
      data_collection_permissions: { required: ["authenticationInfo", "bookmarksInfo", "browsingActivity"] },
      ...(updateUrl ? { update_url: checkUpdateUrl(updateUrl) } : {}),
    },
    // Firefox voor Android kent de ingebouwde toestemming voor gegevensverzameling pas vanaf 142
    // (desktop 140); zonder deze sleutel neemt AMO voor Android de waarde van desktop over.
    gecko_android: { strict_min_version: "142.0" },
  };
  return { chromium, firefox };
}

const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();

function crc32(buf) {
  let c = 0xffffffff;
  for (const b of buf) c = CRC_TABLE[(c ^ b) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

/** Een zip (deflate) van [[naam, inhoud]], met vaste datum 1 januari 1980. */
export function zip(files) {
  const parts = [];
  const central = [];
  let offset = 0;
  for (const [name, data] of files) {
    const nameBuf = Buffer.from(name, "utf8");
    const packed = deflateRawSync(data, { level: 9 });
    const deflate = packed.length < data.length;
    const body = deflate ? packed : data;
    const crc = crc32(data);
    const head = Buffer.alloc(30);
    head.writeUInt32LE(0x04034b50, 0);
    head.writeUInt16LE(20, 4); // versie nodig om uit te pakken
    head.writeUInt16LE(0x0800, 6); // namen in UTF-8
    head.writeUInt16LE(deflate ? 8 : 0, 8);
    head.writeUInt16LE(0, 10); // tijd 00:00
    head.writeUInt16LE(0x21, 12); // datum 1980-01-01
    head.writeUInt32LE(crc, 14);
    head.writeUInt32LE(body.length, 18);
    head.writeUInt32LE(data.length, 22);
    head.writeUInt16LE(nameBuf.length, 26);
    head.writeUInt16LE(0, 28);
    parts.push(head, nameBuf, body);
    const cen = Buffer.alloc(46);
    cen.writeUInt32LE(0x02014b50, 0);
    cen.writeUInt16LE(0x0314, 4); // gemaakt op Unix, zip 2.0
    cen.writeUInt16LE(20, 6);
    cen.writeUInt16LE(0x0800, 8);
    cen.writeUInt16LE(deflate ? 8 : 0, 10);
    cen.writeUInt16LE(0, 12);
    cen.writeUInt16LE(0x21, 14);
    cen.writeUInt32LE(crc, 16);
    cen.writeUInt32LE(body.length, 20);
    cen.writeUInt32LE(data.length, 24);
    cen.writeUInt16LE(nameBuf.length, 28);
    cen.writeUInt16LE(0, 30);
    cen.writeUInt16LE(0, 32);
    cen.writeUInt16LE(0, 34);
    cen.writeUInt16LE(0, 36);
    cen.writeUInt32LE((0o100644 << 16) >>> 0, 38); // gewoon bestand, rw-r--r--
    cen.writeUInt32LE(offset, 42);
    central.push(cen, nameBuf);
    offset += head.length + nameBuf.length + body.length;
  }
  const dir = Buffer.concat(central);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(files.length, 8);
  end.writeUInt16LE(files.length, 10);
  end.writeUInt32LE(dir.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...parts, dir, end]);
}

const sha256 = (buf) => createHash("sha256").update(buf).digest("hex");

/** Beide pakketten en versie.json in outDir. Geeft de inhoud van versie.json terug. */
export function buildPackages(outDir, { unpacked = false, src = SRC, updateUrl = null, license } = {}) {
  const files = packageFiles(src, license);
  const base = JSON.parse(files.find(([n]) => n === "manifest.json")[1].toString("utf8"));
  const { chromium, firefox } = manifests(base, { updateUrl });
  const withManifest = (m) =>
    files.map(([n, d]) => [n, n === "manifest.json" ? Buffer.from(`${JSON.stringify(m, null, 2)}\n`) : d]);
  const chromiumFiles = withManifest(chromium);
  const firefoxFiles = withManifest(firefox).filter(([n]) => n !== "managed_schema.json");
  const v = base.version;
  const unpackedFiles = withManifest({ ...chromium, key: CHROMIUM_KEY });
  const zipBuf = zip(unpackedFiles.map(([n, d]) => [`vaultx-invuller/${n}`, d]));
  const storeBuf = zip(chromiumFiles);
  const xpiBuf = zip(firefoxFiles);
  mkdirSync(outDir, { recursive: true });
  const names = {
    chromium: `vaultx-invuller-${v}-chromium.zip`,
    firefox: `vaultx-invuller-${v}-firefox.xpi`,
    store: `vaultx-invuller-${v}-store.zip`,
  };
  writeFileSync(join(outDir, names.chromium), zipBuf);
  writeFileSync(join(outDir, names.firefox), xpiBuf);
  writeFileSync(join(outDir, names.store), storeBuf);
  writeFileSync(join(outDir, "vaultx-invuller-chromium.zip"), zipBuf);
  writeFileSync(join(outDir, "vaultx-invuller-firefox.xpi"), xpiBuf);
  const info = {
    name: base.name,
    version: v,
    firefox_id: firefox.browser_specific_settings.gecko.id,
    chromium_id: CHROMIUM_ID,
    firefox_min_version: firefox.browser_specific_settings.gecko.strict_min_version,
    files: names,
    sha256: { chromium: sha256(zipBuf), firefox: sha256(xpiBuf), store: sha256(storeBuf) },
    size: { chromium: zipBuf.length, firefox: xpiBuf.length, store: storeBuf.length },
  };
  writeFileSync(join(outDir, "versie.json"), `${JSON.stringify(info, null, 2)}\n`);
  if (unpacked) {
    for (const [target, list] of [
      ["chromium", unpackedFiles],
      ["firefox", firefoxFiles],
    ]) {
      const dir = join(outDir, target);
      rmSync(dir, { recursive: true, force: true });
      for (const [n, d] of list) {
        mkdirSync(dirname(join(dir, n)), { recursive: true });
        writeFileSync(join(dir, n), d);
      }
    }
  }
  return info;
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2);
  const out = args[0];
  const at = args.indexOf("--update-url");
  const updateUrl = at >= 0 ? args[at + 1] || "" : null;
  if (!out || out.startsWith("--") || updateUrl === "") {
    console.error("Gebruik: node extension/build.mjs <uitmap> [--unpacked] [--update-url https://…/updates.json]");
    process.exit(2);
  }
  let info;
  try {
    info = buildPackages(resolve(out), { unpacked: args.includes("--unpacked"), updateUrl });
  } catch (err) {
    console.error(err.message);
    process.exit(2);
  }
  console.log(`VaultX Invuller ${info.version}: ${info.files.chromium} (${info.size.chromium} B), ${info.files.firefox} (${info.size.firefox} B)`);
}
