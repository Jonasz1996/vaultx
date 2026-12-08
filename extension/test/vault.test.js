// De volledige kluis in de extensie (lib/vault.js): alle itemtypes, gedeelde kluizen, bijlagen en
// Sends, in hetzelfde formaat als de webkluis en de Bitwarden-apps (node --test extension/test/)
const test = require("node:test");
const assert = require("node:assert/strict");
const bw = require("../lib/bw.js");
const V = require("../lib/vault.js");

const subtle = globalThis.crypto.subtle;
const rand = (n) => globalThis.crypto.getRandomValues(new Uint8Array(n));

const LOGIN = {
  type: 1,
  name: "Grafana",
  notes: "beheer\ntweede regel",
  folderId: "f1",
  favorite: true,
  reprompt: false,
  login: { username: "admin", password: "geheim", totp: "JBSWY3DPEHPK3PXP", uris: [{ uri: "https://grafana.lan:3000/login", match: null }, { uri: "  ", match: 0 }] },
  fields: [{ name: "vx:enter", value: "nee", type: 0 }, { name: "pin", value: "1234", type: 1 }],
  passwordHistory: [],
};

/** Zoals de server het teruggeeft: het request plus id, datums en servervelden. */
const asRaw = (body, extra = {}) => ({ ...body, id: "c1", revisionDate: "2026-12-07T10:00:00Z", edit: true, viewPassword: true, ...extra });

test("elk itemtype: versleutelen en terug ontsleutelen met de user key", async () => {
  const uk = rand(64);
  const views = [
    LOGIN,
    { type: 2, name: "Notitie", notes: "regel 1\nregel 2" },
    { type: 3, name: "Visa", card: { cardholderName: "Jonas", brand: "Visa", number: "4111111111114242", expMonth: "3", expYear: "2030", code: "123" } },
    { type: 4, name: "Mijn identiteit", identity: { title: "Mr", firstName: "Jan", lastName: "Peeters", email: "jan@example.com", city: "Gent" } },
    { type: 5, name: "Server", sshKey: { privateKey: "-----BEGIN OPENSSH PRIVATE KEY-----\nx\n-----END OPENSSH PRIVATE KEY-----", publicKey: "ssh-ed25519 AAAA", keyFingerprint: "SHA256:abc" } },
  ];
  for (const view of views) {
    const body = await V.encryptCipher(view, null, uk, {});
    // Geen leesbare tekst in het request.
    assert.ok(!JSON.stringify(body).includes(view.name), `naam versleuteld (${view.type})`);
    assert.equal(body.organizationId, null);
    const back = await V.decryptCipher(asRaw(body), uk, {});
    assert.equal(back.broken, false);
    assert.equal(back.type, view.type);
    assert.equal(back.name, view.name);
    assert.equal(back.notes, view.notes || "");
    if (view.type === 1) {
      assert.equal(back.login.username, "admin");
      assert.equal(back.login.password, "geheim");
      assert.equal(back.login.totp, "JBSWY3DPEHPK3PXP");
      // Lege URI's vallen weg, de rest krijgt een checksum zoals in Bitwarden.
      assert.deepEqual(back.login.uris, [{ uri: "https://grafana.lan:3000/login", match: null }]);
      assert.equal(body.login.uris.length, 1);
      assert.ok(body.login.uris[0].uriChecksum.startsWith("2."));
      assert.deepEqual(back.fields.map((f) => [f.name, f.value, f.type]), [["vx:enter", "nee", 0], ["pin", "1234", 1]]);
      assert.equal(back.folderId, "f1");
      assert.equal(back.favorite, true);
    }
    if (view.type === 2) assert.deepEqual(body.secureNote, { type: 0 });
    if (view.type === 3) assert.deepEqual(back.card, view.card);
    if (view.type === 4) {
      assert.equal(back.identity.firstName, "Jan");
      assert.equal(back.identity.title, "Mr");
      assert.equal(back.identity.middleName, "");
    }
    if (view.type === 5) assert.deepEqual(back.sshKey, view.sshKey);
  }
});

test("bewerken: eigen itemsleutel, passkeys en onbekende velden blijven, revisiedatum mee", async () => {
  const uk = rand(64);
  const ik = rand(64);
  const raw = asRaw(await V.encryptCipher(LOGIN, { key: await bw.encryptBytes(ik, uk) }, uk, {}), {
    key: await bw.encryptBytes(ik, uk),
    attachments: [{ id: "a1" }],
    collectionIds: [],
  });
  raw.login.fido2Credentials = [{ credentialId: "2.x|y|z" }];
  raw.someFutureField = { keep: true };
  const view = await V.decryptCipher(raw, uk, {});
  assert.equal(view.login.passkeys, 1);
  const body = await V.encryptCipher({ ...view, name: "Grafana prod" }, raw, uk, {});
  assert.equal(body.key, raw.key);
  assert.deepEqual(body.login.fido2Credentials, [{ credentialId: "2.x|y|z" }]);
  assert.deepEqual(body.someFutureField, { keep: true });
  assert.equal(body.lastKnownRevisionDate, raw.revisionDate);
  // Servervelden gaan niet mee terug.
  for (const k of ["id", "edit", "viewPassword", "attachments", "revisionDate", "collectionIds"]) assert.equal(body[k], undefined, k);
  // De velden zijn met de itemsleutel versleuteld, niet met de user key.
  await assert.rejects(bw.decryptString(body.name, uk));
  assert.equal(await bw.decryptString(body.name, ik), "Grafana prod");
  assert.equal((await V.decryptCipher(asRaw(body, { key: raw.key }), uk, {})).name, "Grafana prod");
});

test("wachtwoordgeschiedenis: het oude wachtwoord gaat mee, hoogstens 5", async () => {
  const original = { type: 1, login: { password: "oud" } };
  const now = "2026-12-07T12:00:00.000Z";
  const edited = { type: 1, login: { password: "nieuw" }, passwordHistory: [1, 2, 3, 4, 5].map((i) => ({ password: `p${i}`, lastUsedDate: now })) };
  const out = V.withPasswordHistory(edited, original, now);
  assert.equal(out.passwordHistory.length, 5);
  assert.deepEqual(out.passwordHistory[0], { password: "oud", lastUsedDate: now });
  assert.equal(out.login.passwordRevisionDate, now);
  assert.equal(V.withPasswordHistory({ type: 1, login: { password: "oud" } }, original, now).passwordHistory, undefined);
  assert.equal(V.withPasswordHistory(edited, null, now), edited);
});

test("gedeelde kluis: organisatiesleutel via de private key (RSA-OAEP SHA-1), kapotte sleutel slaat over", async () => {
  const uk = rand(64);
  const pair = await subtle.generateKey({ name: "RSA-OAEP", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-1" }, true, ["encrypt", "decrypt"]);
  const pkcs8 = new Uint8Array(await subtle.exportKey("pkcs8", pair.privateKey));
  const orgKey = rand(64);
  const wrapped = `4.${bw.toB64(new Uint8Array(await subtle.encrypt({ name: "RSA-OAEP" }, pair.publicKey, orgKey)))}`;
  const profile = {
    privateKey: await bw.encryptBytes(pkcs8, uk),
    organizations: [
      { id: "o1", key: wrapped },
      { id: "o2", key: "4.AAAA" },
      { id: "o3", key: null },
    ],
  };
  const keys = await V.orgKeys(profile, uk);
  assert.deepEqual(Object.keys(keys), ["o1"]);
  assert.deepEqual(keys.o1, orgKey);
  assert.deepEqual(await V.orgKeys({ ...profile, privateKey: await bw.encryptBytes(pkcs8, rand(64)) }, uk), {});

  const body = await V.encryptCipher({ ...LOGIN, organizationId: "o1" }, null, uk, keys);
  assert.equal(body.organizationId, "o1");
  const raw = asRaw(body, { collectionIds: ["col1"] });
  const view = await V.decryptCipher(raw, uk, keys);
  assert.equal(view.password, undefined);
  assert.equal(view.login.password, "geheim");
  assert.deepEqual(view.collectionIds, ["col1"]);
  // Zonder de organisatiesleutel: kapot, niet ontsleuteld.
  const broken = await V.decryptCipher(raw, uk, {});
  assert.equal(broken.broken, true);
  assert.equal(broken.name, "");
  assert.throws(() => V.baseKey("o9", uk, keys), /niet geopend/);
  assert.equal(V.baseKey(null, uk, keys), uk);

  const col = { id: "col1", organizationId: "o1", name: await bw.encryptBytes(new TextEncoder().encode("Team"), orgKey), readOnly: true };
  assert.deepEqual(await V.decryptCollection(col, keys), { id: "col1", organizationId: "o1", name: "Team", readOnly: true });
  assert.equal((await V.decryptCollection(col, {})).name, "?");
});

test("lijst: samenvatting zonder geheimen, zoeken en sorteren zoals Bitwarden", async () => {
  const uk = rand(64);
  const raw = async (view, extra) => asRaw(await V.encryptCipher(view, null, uk, {}), extra);
  const login = await V.decryptSummary(await raw(LOGIN), uk, {});
  assert.equal(login.name, "Grafana");
  assert.equal(login.username, "admin");
  assert.equal(login.sub, "admin");
  assert.deepEqual(login.hosts, ["grafana.lan"]);
  assert.equal(login.icon, "grafana.lan");
  assert.equal(login.hasPassword, true);
  assert.equal(login.hasTotp, true);
  assert.equal(login.favorite, true);
  const text = JSON.stringify(login);
  for (const secret of ["geheim", "JBSWY3DPEHPK3PXP", "beheer", "1234"]) assert.ok(!text.includes(secret), secret);

  const card = await V.decryptSummary(await raw({ type: 3, name: "Visa", card: { brand: "Visa", number: "4111111111114242", code: "123" } }), uk, {});
  assert.equal(card.sub, "Visa, *4242");
  const hidden = await V.decryptSummary(await raw({ type: 3, name: "Visa", reprompt: true, card: { brand: "Visa", number: "4111111111114242" } }), uk, {});
  assert.equal(hidden.sub, "");
  assert.equal(hidden.reprompt, true);
  const id = await V.decryptSummary(await raw({ type: 4, name: "Ik", identity: { firstName: "Jan", lastName: "Peeters" } }), uk, {});
  assert.equal(id.sub, "Jan Peeters");
  const note = await V.decryptSummary(await raw({ type: 2, name: "N", notes: `${"x".repeat(100)}\ngeheim` }), uk, {});
  assert.equal(note.sub, "x".repeat(80));
  const ssh = await V.decryptSummary(await raw({ type: 5, name: "S", sshKey: { keyFingerprint: "SHA256:abc", privateKey: "PRIV" } }), uk, {});
  assert.equal(ssh.sub, "SHA256:abc");
  assert.ok(!JSON.stringify(ssh).includes("PRIV"));
  const trashed = await V.decryptSummary(await raw(LOGIN, { deletedDate: "2026-12-01T00:00:00Z" }), uk, {});
  assert.equal(trashed.deleted, true);
  const archived = await V.decryptSummary(await raw(LOGIN, { archivedDate: "2026-12-01T00:00:00Z" }), uk, {});
  assert.equal(archived.archived, true);
  assert.equal(archived.deleted, false);
  const both = await V.decryptSummary(await raw(LOGIN, { archivedDate: "2026-12-01T00:00:00Z", deletedDate: "2026-12-02T00:00:00Z" }), uk, {});
  assert.equal(both.archived, false); // in de prullenbak telt de prullenbak

  assert.ok(V.matches(login, ""));
  assert.ok(V.matches(login, "graf ADMIN"));
  assert.ok(V.matches(login, "grafana.lan"));
  assert.ok(!V.matches(login, "grafana geheim"));
  const sorted = V.sortItems([{ id: "2", name: "beta" }, { id: "1", name: "Alfa" }, { id: "0", name: "alfa" }], "nl-BE");
  assert.deepEqual(sorted.map((s) => s.id), ["0", "1", "2"]);
  assert.equal(V.hostOf("grafana.lan:3000/x"), "grafana.lan");
  assert.equal(V.hostOf("ssh://host"), null);
  assert.equal(V.hostOf(""), null);
});

test("bijlagen: EncArrayBuffer met eigen sleutel, verkeerde sleutel faalt", async () => {
  const uk = rand(64);
  const fileKey = rand(64);
  const plain = new TextEncoder().encode("config: 1\n".repeat(1000));
  const blob = await V.encryptFile(plain, fileKey);
  assert.equal(blob[0], 2);
  assert.equal(blob.length % 16, 1);
  assert.deepEqual(await V.decryptFile(blob, fileKey), plain);
  await assert.rejects(V.decryptFile(blob, rand(64)), /Verkeerde sleutel/);
  await assert.rejects(V.decryptFile(new Uint8Array([1, 2, 3]), fileKey), /Onbekend bestandsformaat/);

  const raw = {
    id: "c1",
    attachments: [
      { id: "a1", fileName: await bw.encryptBytes(new TextEncoder().encode("router.conf"), uk), key: await bw.encryptBytes(fileKey, uk), size: "10000" },
      { id: "a2", fileName: null, key: null },
    ],
  };
  const a1 = await V.attachmentKey(raw, "a1", uk, {});
  assert.equal(a1.fileName, "router.conf");
  assert.deepEqual(a1.key, fileKey);
  const a2 = await V.attachmentKey(raw, "a2", uk, {});
  assert.equal(a2.fileName, "bijlage");
  assert.deepEqual(a2.key, uk);
  await assert.rejects(V.attachmentKey(raw, "a3", uk, {}), /niet gevonden/);
  const view = await V.decryptCipher(raw, uk, {});
  assert.deepEqual(view.attachments.map((a) => [a.id, a.fileName, a.size, a.hasKey]), [["a1", "router.conf", 10000, true], ["a2", "bijlage", 0, false]]);
});

test("Send: sleutel uit 16 bytes (HKDF), link met die bytes, wachtwoordbewijs zoals Bitwarden", async () => {
  const uk = rand(64);
  const deletion = "2026-12-14T10:00:00.000Z";
  const { body, key, seed } = await V.encryptSend({ type: 0, name: "Wifi", text: "geheim-wachtwoord", hidden: true, deletionDate: deletion, password: "pw" }, uk);
  assert.equal(seed.length, 16);
  assert.deepEqual(key, await V.sendKey(seed));
  assert.equal(body.password, await V.sendPasswordHash("pw", seed));
  assert.ok(!JSON.stringify(body).includes("geheim-wachtwoord"));
  const raw = { ...body, id: "s1", accessId: "acc1", password: body.password, accessCount: 2 };
  const view = await V.decryptSend(raw, uk, "https://vaultx.example");
  assert.equal(view.name, "Wifi");
  assert.equal(view.text, "geheim-wachtwoord");
  assert.equal(view.hidden, true);
  assert.equal(view.password, true);
  assert.equal(view.accessCount, 2);
  assert.equal(view.deletionDate, deletion);
  assert.equal(view.link, `https://vaultx.example/#/send/acc1/${V.toUrlB64(seed)}`);
  assert.match(view.link, /\/[A-Za-z0-9_-]{22}$/);
  // Wijzigen: zelfde sleutel; zonder nieuw wachtwoord blijft het bestaande (password null).
  const again = await V.encryptSend({ type: 0, name: "Wifi 2", text: "x", deletionDate: deletion }, uk, raw);
  assert.equal(again.body.key, raw.key);
  assert.equal(again.body.password, null);
  assert.deepEqual(again.seed, seed);
  const file = await V.encryptSend({ type: 1, name: "Bestand", fileName: "a.txt", deletionDate: deletion }, uk);
  assert.equal(file.body.text, undefined);
  assert.equal(await bw.decryptString(file.body.file.fileName, file.key), "a.txt");
});
