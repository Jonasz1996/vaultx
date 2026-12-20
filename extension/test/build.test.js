// Inpakken (extension/build.mjs): twee doelen uit één bron, geldige zips (node --test extension/test/)
const test = require("node:test");
const assert = require("node:assert/strict");
const { mkdtempSync, readFileSync } = require("node:fs");
const { join } = require("node:path");
const { tmpdir } = require("node:os");
const { inflateRawSync } = require("node:zlib");

/** Zip lezen via de centrale map: { naam: inhoud }. */
function unzip(buf) {
  const end = buf.lastIndexOf(Buffer.from([0x50, 0x4b, 0x05, 0x06]));
  assert.ok(end >= 0, "einde van de zip");
  const count = buf.readUInt16LE(end + 10);
  let p = buf.readUInt32LE(end + 16);
  const out = {};
  for (let i = 0; i < count; i++) {
    assert.equal(buf.readUInt32LE(p), 0x02014b50);
    const method = buf.readUInt16LE(p + 10);
    const size = buf.readUInt32LE(p + 20);
    const nameLen = buf.readUInt16LE(p + 28);
    const extra = buf.readUInt16LE(p + 30);
    const comment = buf.readUInt16LE(p + 32);
    const local = buf.readUInt32LE(p + 42);
    const name = buf.subarray(p + 46, p + 46 + nameLen).toString("utf8");
    const start = local + 30 + buf.readUInt16LE(local + 26) + buf.readUInt16LE(local + 28);
    const body = buf.subarray(start, start + size);
    out[name] = method === 8 ? inflateRawSync(body) : body;
    p += 46 + nameLen + extra + comment;
  }
  return out;
}

test("Chromium-zip en Firefox-XPI met elk hun manifest, zelfde code", async () => {
  const { buildPackages } = await import("../build.mjs");
  const dir = mkdtempSync(join(tmpdir(), "vx-ext-"));
  const info = buildPackages(dir);
  const src = JSON.parse(readFileSync(join(__dirname, "..", "manifest.json"), "utf8"));
  assert.equal(info.version, src.version);
  assert.equal(info.firefox_id, src.browser_specific_settings.gecko.id);

  const zip = unzip(readFileSync(join(dir, info.files.chromium)));
  const xpi = unzip(readFileSync(join(dir, info.files.firefox)));
  // Chromium: alles in de map vaultx-invuller/ (uitpakken en die map laden).
  assert.ok(Object.keys(zip).every((n) => n.startsWith("vaultx-invuller/")));
  const cm = JSON.parse(zip["vaultx-invuller/manifest.json"]);
  assert.deepEqual(cm.background, { service_worker: "background.js" });
  assert.equal(cm.browser_specific_settings, undefined);
  assert.equal(cm.storage.managed_schema, "managed_schema.json");
  assert.ok(zip["vaultx-invuller/managed_schema.json"]);
  // Firefox: manifest bovenaan, achtergrondscripts, gecko-id en gegevensverzameling.
  const fm = JSON.parse(xpi["manifest.json"]);
  assert.deepEqual(fm.background, { scripts: src.background.scripts });
  assert.equal(fm.browser_specific_settings.gecko.id, src.browser_specific_settings.gecko.id);
  assert.equal(fm.browser_specific_settings.gecko.strict_min_version, "140.0");
  assert.equal(fm.browser_specific_settings.gecko_android.strict_min_version, "142.0");
  // Bladwijzers enkel als optionele toestemming (pas bij het aanzetten van het VaultX-profiel).
  for (const m of [cm, fm]) {
    assert.deepEqual(m.optional_permissions, ["bookmarks"]);
    assert.ok(!m.permissions.includes("bookmarks"));
  }
  assert.ok(fm.browser_specific_settings.gecko.data_collection_permissions.required.includes("bookmarksInfo"));
  assert.equal(fm.storage, undefined);
  for (const script of src.background.scripts) assert.ok(xpi[script], script);
  // Zelfde code in beide, geen tests of dit script.
  assert.equal(String(xpi["background.js"]), String(zip["vaultx-invuller/background.js"]));
  assert.equal(String(xpi["lib/profile.js"]), readFileSync(join(__dirname, "..", "lib", "profile.js"), "utf8"));
  assert.ok(!Object.keys(xpi).some((n) => n.startsWith("test/") || n === "build.mjs"));
  // Klembord wissen: Chrome via een offscreen-document, Firefox kent die toestemming niet.
  assert.ok(cm.permissions.includes("offscreen"));
  assert.ok(!fm.permissions.includes("offscreen"));
  assert.deepEqual(fm.permissions, src.permissions.filter((p) => p !== "offscreen"));
  // Talen en de nieuwe popupbestanden zitten in beide pakketten.
  for (const f of ["_locales/en/messages.json", "_locales/nl/messages.json", "lib/i18n.js", "popup/vault.js", "bg/kluis.js", "offscreen.html"]) {
    assert.ok(xpi[f], `firefox: ${f}`);
    assert.ok(zip[`vaultx-invuller/${f}`], `chromium: ${f}`);
  }
  // Winkelpakket (client-apps 14/12, punt 1): dezelfde Chromium-bestanden, manifest bovenaan.
  const store = unzip(readFileSync(join(dir, info.files.store)));
  assert.deepEqual(Object.keys(store).sort(), Object.keys(zip).map((n) => n.slice("vaultx-invuller/".length)).sort());
  for (const [n, d] of Object.entries(store)) {
    if (n !== "manifest.json") assert.equal(String(d), String(zip[`vaultx-invuller/${n}`]), n);
  }
  const sm = JSON.parse(store["manifest.json"]);
  assert.equal(sm.update_url, undefined);
  // De winkel weigert "key"; verder hetzelfde manifest als de zip.
  assert.equal(sm.key, undefined);
  const { key, ...cmZonderKey } = cm;
  assert.ok(key);
  assert.deepEqual(sm, cmZonderKey);
  // De licentie van VaultX (GNU AGPL-3.0, LICENSE in de map erboven) zit in elk pakket.
  const license = readFileSync(join(__dirname, "..", "..", "LICENSE"), "utf8");
  assert.match(license, /GNU AFFERO GENERAL PUBLIC LICENSE\s+Version 3/);
  assert.equal(String(xpi.LICENSE), license);
  assert.equal(String(zip["vaultx-invuller/LICENSE"]), license);
  assert.equal(String(store.LICENSE), license);
  // Zonder --update-url geen update_url in de Firefox-manifest (het adres hoort niet in de repo).
  assert.equal(fm.browser_specific_settings.gecko.update_url, undefined);
  // Zelfde bron, zelfde bestanden (vaste datums): de sha256 in versie.json klopt en blijft gelijk.
  const again = buildPackages(mkdtempSync(join(tmpdir(), "vx-ext-")));
  assert.deepEqual(again.sha256, info.sha256);
  const versie = JSON.parse(readFileSync(join(dir, "versie.json"), "utf8"));
  assert.deepEqual(versie, JSON.parse(JSON.stringify(info)));
});

test("achtergrond: Chrome (importScripts) en Firefox (manifest) laden dezelfde scripts in dezelfde volgorde", () => {
  const dir = join(__dirname, "..");
  const src = readFileSync(join(dir, "background.js"), "utf8");
  const calls = [...src.matchAll(/importScripts\(([^)]*)\)/g)].map((m) => [...m[1].matchAll(/"([^"]+)"/g)].map((x) => x[1]));
  assert.equal(calls.length, 2, "libs vooraan, bg/kluis.js na background.js");
  const manifest = JSON.parse(readFileSync(join(dir, "manifest.json"), "utf8"));
  assert.deepEqual(manifest.background.scripts, [...calls[0], "background.js", ...calls[1]]);
  // De popup laadt zijn bibliotheken en schermen zelf; elk script bestaat.
  const popup = readFileSync(join(dir, "popup.html"), "utf8");
  for (const m of popup.matchAll(/<script src="([^"]+)"/g)) assert.ok(readFileSync(join(dir, m[1])), m[1]);
  for (const f of manifest.content_scripts.flatMap((c) => c.js)) assert.ok(readFileSync(join(dir, f)), f);
});

test("--update-url: enkel in de Firefox-manifest, en enkel https", async () => {
  const { buildPackages, checkUpdateUrl } = await import("../build.mjs");
  const url = "https://vaultx.example/api/v1/browser-extensions/updates.json";
  const dir = mkdtempSync(join(tmpdir(), "vx-ext-"));
  const info = buildPackages(dir, { updateUrl: url });
  const fm = JSON.parse(unzip(readFileSync(join(dir, info.files.firefox)))["manifest.json"]);
  assert.equal(fm.browser_specific_settings.gecko.update_url, url);
  const cm = JSON.parse(unzip(readFileSync(join(dir, info.files.store)))["manifest.json"]);
  assert.equal(cm.browser_specific_settings, undefined);
  assert.throws(() => checkUpdateUrl("http://vaultx.example/updates.json"), /https/);
  assert.throws(() => checkUpdateUrl("geen adres"), /geen geldig adres/);
});

test("zonder LICENSE in de map erboven: pakketten zonder, met een waarschuwing (geen kapotte update)", async (t) => {
  const { buildPackages } = await import("../build.mjs");
  const warn = t.mock.method(console, "warn", () => {});
  const dir = mkdtempSync(join(tmpdir(), "vx-ext-"));
  const info = buildPackages(dir, { license: join(dir, "bestaat-niet") });
  const xpi = unzip(readFileSync(join(dir, info.files.firefox)));
  assert.equal(xpi.LICENSE, undefined);
  assert.ok(xpi["manifest.json"]);
  assert.equal(warn.mock.callCount(), 1);
  assert.match(String(warn.mock.calls[0].arguments[0]), /zonder LICENSE/);
});

test("uitgepakte Chromium-extensie: vast ID uit de sleutel, in welke map je ze ook uitpakt", async () => {
  const { CHROMIUM_KEY, CHROMIUM_ID } = await import("../build.mjs");
  const { createHash } = await import("node:crypto");
  // Zoals Chrome: SHA-256 van de publieke sleutel (DER), de eerste 16 bytes, hex 0-f als letters a-p.
  const hex = createHash("sha256").update(Buffer.from(CHROMIUM_KEY, "base64")).digest("hex").slice(0, 32);
  const id = [...hex].map((c) => String.fromCharCode(97 + parseInt(c, 16))).join("");
  assert.equal(id, CHROMIUM_ID);
  const dir = mkdtempSync(join(tmpdir(), "vx-ext-"));
  const { buildPackages } = await import("../build.mjs");
  const info = buildPackages(dir);
  assert.equal(info.chromium_id, CHROMIUM_ID);
  const cm = JSON.parse(unzip(readFileSync(join(dir, info.files.chromium)))["vaultx-invuller/manifest.json"]);
  assert.equal(cm.key, CHROMIUM_KEY);
});
