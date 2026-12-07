// Kluis exporteren (lib/export.js): JSON en CSV zoals Bitwarden, en JSON met wachtwoord.
const test = require("node:test");
const assert = require("node:assert/strict");
globalThis.VXBw = require("../lib/bw.js");
const ex = require("../lib/export.js");

const login = {
  id: "1", type: 1, name: "Router, \"thuis\"", notes: "regel 1\nregel 2", folderId: "f1", favorite: true, reprompt: false,
  organizationId: null, deletedDate: null, broken: false, revisionDate: "2026-12-01T00:00:00Z", creationDate: "2026-11-01T00:00:00Z",
  login: { username: "admin", password: "p,w", totp: "", uris: [{ uri: "https://r.local", match: null }, { uri: "http://10.0.0.1", match: 3 }] },
  fields: [{ name: "pin", value: "1234", type: 1, linkedId: null }], passwordHistory: [{ password: "oud", lastUsedDate: "2026-11-02T00:00:00Z" }],
};
const card = { ...login, id: "2", type: 3, name: "Visa", login: undefined, card: { cardholderName: "J", brand: "Visa", number: "4111", expMonth: "1", expYear: "2030", code: "1" }, fields: [], passwordHistory: [] };
const shared = { ...login, id: "3", organizationId: "org" };
const trashed = { ...login, id: "4", deletedDate: "2026-12-02T00:00:00Z" };
const folders = [{ id: "f1", name: "Netwerk" }];

test("JSON zoals Bitwarden: enkel eigen items, niet de prullenbak", () => {
  const out = JSON.parse(ex.toJson([login, card, shared, trashed], folders));
  assert.equal(out.encrypted, false);
  assert.deepEqual(out.folders, [{ id: "f1", name: "Netwerk" }]);
  assert.deepEqual(out.items.map((i) => i.id), ["1", "2"]);
  const l = out.items[0];
  assert.equal(l.organizationId, null);
  assert.deepEqual(l.login.uris, [{ match: null, uri: "https://r.local" }, { match: 3, uri: "http://10.0.0.1" }]);
  assert.deepEqual(l.login.fido2Credentials, []);
  assert.deepEqual(l.passwordHistory, [{ password: "oud", lastUsedDate: "2026-11-02T00:00:00Z" }]);
  assert.deepEqual(out.items[1].card, { cardholderName: "J", brand: "Visa", number: "4111", expMonth: "1", expYear: "2030", code: "1" });
});

test("CSV zoals Bitwarden: komma's, aanhalingstekens en regels veilig; kaarten niet", () => {
  const csv = ex.toCsv([login, card], folders);
  const lines = csv.trimEnd().split("\n");
  assert.equal(lines[0], "folder,favorite,type,name,notes,fields,reprompt,login_uri,login_username,login_password,login_totp");
  assert.equal(csv, `${lines[0]}\nNetwerk,1,login,"Router, ""thuis""","regel 1\nregel 2",pin: 1234,0,"https://r.local,http://10.0.0.1",admin,"p,w",\n`);
  assert.equal(ex.csvSkipped([login, card]), 1);
});

test("JSON met wachtwoord: opent enkel met dat wachtwoord", async () => {
  const plain = ex.toJson([login], folders);
  const file = await ex.encryptJson(plain, "geheim", 1000);
  const f = JSON.parse(file);
  assert.equal(f.encrypted, true);
  assert.equal(f.passwordProtected, true);
  assert.equal(f.kdfType, 0);
  assert.equal(f.kdfIterations, 1000);
  assert.match(f.data, /^2\./);
  assert.ok(!file.includes("admin"));
  assert.equal(await ex.decryptJson(file, "geheim"), plain);
  await assert.rejects(ex.decryptJson(file, "fout"));
  assert.equal(JSON.parse(await ex.encryptJson(plain, "x")).kdfIterations, 600000);
});
