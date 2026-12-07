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
  assert.ok(fm.browser_specific_settings.gecko.data_collection_permissions.required.includes("bookmarksInfo"));
  assert.equal(fm.storage, undefined);
  for (const script of src.background.scripts) assert.ok(xpi[script], script);
  // Zelfde code in beide, geen tests of dit script.
  assert.equal(String(xpi["background.js"]), String(zip["vaultx-invuller/background.js"]));
  assert.equal(String(xpi["lib/profile.js"]), readFileSync(join(__dirname, "..", "lib", "profile.js"), "utf8"));
  assert.ok(!Object.keys(xpi).some((n) => n.startsWith("test/") || n === "build.mjs"));
  // Zelfde bron, zelfde bestanden (vaste datums): de sha256 in versie.json klopt en blijft gelijk.
  const again = buildPackages(mkdtempSync(join(tmpdir(), "vx-ext-")));
  assert.deepEqual(again.sha256, info.sha256);
  const versie = JSON.parse(readFileSync(join(dir, "versie.json"), "utf8"));
  assert.deepEqual(versie, JSON.parse(JSON.stringify(info)));
});
