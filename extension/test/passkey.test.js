// Aanmelden met een passkey uit de kluis (lib/passkey.js, lib/vault.js): formaat zoals de
// Bitwarden-apps, rpId-regels, en een handtekening die een site met de publieke sleutel nakijkt
// (node --test extension/test/)
const test = require("node:test");
const assert = require("node:assert/strict");
const nodeCrypto = require("node:crypto");
const P = require("../lib/passkey.js");
require("../lib/bw.js");
const V = require("../lib/vault.js");

const subtle = globalThis.crypto.subtle;
const rand = (n) => globalThis.crypto.getRandomValues(new Uint8Array(n));
const UUID = "6f3c1e2a-9b4d-4c1e-8f00-1234567890ab";

async function newPasskey(extra = {}) {
  const pair = await subtle.generateKey({ name: "ECDSA", namedCurve: "P-256" }, true, ["sign", "verify"]);
  const pkcs8 = new Uint8Array(await subtle.exportKey("pkcs8", pair.privateKey));
  const spki = Buffer.from(await subtle.exportKey("spki", pair.publicKey));
  const cred = {
    credentialId: UUID,
    keyType: "public-key",
    keyAlgorithm: "ECDSA",
    keyCurve: "P-256",
    keyValue: P.toB64Url(pkcs8),
    rpId: "example.com",
    rpName: "Example",
    userHandle: P.toB64Url(new TextEncoder().encode("user-42")),
    userName: "jonas",
    userDisplayName: "Jonas",
    counter: "0",
    discoverable: "true",
    creationDate: "2026-12-01T10:00:00.000Z",
    ...extra,
  };
  return { cred, publicKey: nodeCrypto.createPublicKey({ key: spki, format: "der", type: "spki" }) };
}

test("credentialId: UUID van Bitwarden (16 bytes) of b64.<base64url>, anders niets", () => {
  assert.deepEqual([...P.parseCredentialId(UUID)], [0x6f, 0x3c, 0x1e, 0x2a, 0x9b, 0x4d, 0x4c, 0x1e, 0x8f, 0x00, 0x12, 0x34, 0x56, 0x78, 0x90, 0xab]);
  assert.deepEqual([...P.parseCredentialId("b64.AQID_w")], [1, 2, 3, 255]);
  for (const bad of ["", "b64.", "b64.!!", "niet-een-uuid", "6f3c1e2a9b4d4c1e8f001234567890ab"]) assert.equal(P.parseCredentialId(bad), null, bad);
  assert.equal(P.toB64Url(P.fromB64Url("AQID_w")), "AQID_w");
  assert.throws(() => P.fromB64Url("a+b/"));
});

test("rpId: de host of een domein erboven, zoals de browser; geen IP, geen publiek achtervoegsel", () => {
  assert.ok(P.rpIdAllowed("github.com", "github.com"));
  assert.ok(P.rpIdAllowed("github.com", "login.GitHub.com"));
  assert.ok(P.rpIdAllowed("localhost", "passkey.localhost"));
  assert.ok(!P.rpIdAllowed("login.github.com", "github.com"));
  assert.ok(!P.rpIdAllowed("github.com", "evilgithub.com"));
  assert.ok(!P.rpIdAllowed("github.com", "github.com.evil.test"));
  assert.ok(!P.rpIdAllowed("com", "github.com"));
  assert.ok(!P.rpIdAllowed("192.168.1.1", "192.168.1.1"));
  assert.ok(!P.rpIdAllowed("example.com:8443", "example.com"));
  // CVE-2026-144661 (Bitwarden-extensie < 2026.2.0): een buur-host of een achtervoegsel zonder punt.
  assert.ok(!P.rpIdAllowed("login.example.com", "evil.example.com"));
  assert.ok(!P.rpIdAllowed("ample.com", "example.com"));
  assert.ok(!P.rpIdAllowed("example.com", "myexample.com"));
  assert.ok(P.rpIdAllowed("example.com", "evil.example.com"));
  assert.ok(P.secureOrigin("https://github.com/login"));
  assert.ok(P.secureOrigin("http://passkey.localhost:8080/"));
  assert.ok(!P.secureOrigin("http://github.com/"));
  assert.ok(!P.secureOrigin("file:///etc/passwd"));
});

test("aanvraag van de pagina: nagekeken, rpId standaard de host", () => {
  const challenge = P.toB64Url(rand(32));
  assert.deepEqual(P.cleanRequest({ challenge }, "login.example.com"), {
    rpId: "login.example.com",
    challenge,
    allow: [],
    userVerification: "preferred",
    timeout: 0,
  });
  const ok = P.cleanRequest({ challenge, rpId: "Example.com", allowCredentials: ["AQID"], userVerification: "required", timeout: 60000 }, "login.example.com");
  assert.equal(ok.rpId, "example.com");
  assert.deepEqual(ok.allow, ["AQID"]);
  assert.equal(ok.userVerification, "required");
  for (const bad of [
    null,
    { challenge: "kort" },
    { challenge: `${challenge}+` },
    { challenge, rpId: "other.com" },
    { challenge, rpId: 5 },
    { challenge, allowCredentials: ["AQID", 5] },
    { challenge, allowCredentials: new Array(65).fill("AQID") },
  ]) {
    assert.equal(P.cleanRequest(bad, "login.example.com"), null, JSON.stringify(bad));
  }
});

test("welke passkey past: zelfde rpId, in de lijst van de site, of vindbaar zonder lijst", async () => {
  const { cred } = await newPasskey();
  const id = P.toB64Url(P.parseCredentialId(UUID));
  assert.ok(P.credentialMatches(cred, "example.com", []));
  assert.ok(P.credentialMatches(cred, "EXAMPLE.com", [id]));
  assert.ok(!P.credentialMatches(cred, "example.com", ["AQID"]));
  assert.ok(!P.credentialMatches(cred, "other.com", []));
  // Enkel het exacte rpId: niet dat van een subdomein of van een buur-host (CVE-2026-144661).
  assert.ok(!P.credentialMatches(cred, "login.example.com", []));
  assert.ok(!P.credentialMatches({ ...cred, rpId: "login.example.com" }, "example.com", []));
  assert.ok(!P.credentialMatches({ ...cred, rpId: "login.example.com" }, "evil.example.com", []));
  assert.ok(!P.credentialMatches({ ...cred, discoverable: "false" }, "example.com", []));
  assert.ok(P.credentialMatches({ ...cred, discoverable: "false" }, "example.com", [id]));
  assert.ok(!P.credentialMatches({ ...cred, keyCurve: "P-384" }, "example.com", [id]));
  assert.ok(!P.credentialMatches({ ...cred, credentialId: "kapot" }, "example.com", []));
});

test("assertion: de site controleert de handtekening met de publieke sleutel", async () => {
  const { cred, publicKey } = await newPasskey();
  const challenge = P.toB64Url(rand(32));
  for (const userVerified of [true, false]) {
    const a = await P.assertion({ cred, rpId: "example.com", origin: "https://login.example.com", challenge, counter: 0, userVerified });
    assert.equal(a.id, P.toB64Url(P.parseCredentialId(UUID)));
    assert.equal(a.rawId, a.id);
    assert.equal(a.type, "public-key");
    assert.equal(new TextDecoder().decode(P.fromB64Url(a.response.userHandle)), "user-42");
    const clientData = P.fromB64Url(a.response.clientDataJSON);
    assert.deepEqual(JSON.parse(new TextDecoder().decode(clientData)), {
      type: "webauthn.get",
      challenge,
      origin: "https://login.example.com",
      crossOrigin: false,
    });
    const authData = P.fromB64Url(a.response.authenticatorData);
    assert.equal(authData.length, 37);
    assert.deepEqual(Buffer.from(authData.slice(0, 32)), nodeCrypto.createHash("sha256").update("example.com").digest());
    assert.equal(authData[32], userVerified ? 0x1d : 0x19); // UP, (UV), BE, BS
    assert.equal(Buffer.from(authData.slice(33)).readUInt32BE(0), 0);
    const signed = Buffer.concat([authData, nodeCrypto.createHash("sha256").update(clientData).digest()]);
    const sig = Buffer.from(P.fromB64Url(a.response.signature));
    assert.equal(sig[0], 0x30); // DER
    assert.ok(nodeCrypto.verify("sha256", signed, { key: publicKey, dsaEncoding: "der" }, sig), "handtekening klopt");
    signed[0] ^= 1;
    assert.ok(!nodeCrypto.verify("sha256", signed, { key: publicKey, dsaEncoding: "der" }, sig), "andere data: klopt niet");
  }
});

test("teller: 0 blijft 0 (Bitwarden), anders +1 in authenticatorData", async () => {
  assert.equal(P.nextCounter("0"), 0);
  assert.equal(P.nextCounter(""), 0);
  assert.equal(P.nextCounter("7"), 8);
  assert.equal(P.nextCounter(String(0xffffffff)), 0xffffffff);
  const { cred } = await newPasskey({ counter: "7" });
  const a = await P.assertion({ cred, rpId: "example.com", origin: "https://example.com", challenge: P.toB64Url(rand(16)), counter: 8, userVerified: true });
  assert.equal(Buffer.from(P.fromB64Url(a.response.authenticatorData).slice(33)).readUInt32BE(0), 8);
});

test("DER: r en s zonder voorloopnullen, met 0x00 als het hoogste bit staat", () => {
  const raw = new Uint8Array(64);
  raw[31] = 0x05; // r = 5
  raw[32] = 0x80; // s = 0x80…00 (32 bytes)
  const der = P.derSignature(raw);
  assert.deepEqual([...der.slice(0, 5)], [0x30, 3 + 35, 0x02, 0x01, 0x05]);
  assert.deepEqual([...der.slice(5, 8)], [0x02, 0x21, 0x00]);
  assert.equal(der.length, 2 + 3 + 35);
});

test("kluis: passkeys ontsleutelen (zonder private key tenzij gevraagd) en bij delen opnieuw versleutelen", async () => {
  const uk = rand(64);
  const org = rand(64);
  const { cred } = await newPasskey();
  const view = { type: 1, name: "Example", login: { username: "jonas", password: "", totp: "", uris: [], fido2: [cred] }, fields: [], passwordHistory: [] };
  const body = await V.encryptCipher(view, null, uk, {});
  assert.equal(body.login.fido2Credentials.length, 1);
  assert.ok(!JSON.stringify(body).includes("example.com"), "alles versleuteld");
  assert.equal(body.login.fido2Credentials[0].creationDate, cred.creationDate);
  const raw = { ...body, id: "c1", revisionDate: "2026-12-07T10:00:00Z" };

  const listed = await V.decryptPasskeys(raw, uk, {});
  assert.equal(listed[0].keyValue, "", "zonder secret geen private key");
  assert.equal(listed[0].rpId, "example.com");
  const full = await V.decryptPasskeys(raw, uk, {}, true);
  assert.deepEqual(full[0], cred);
  assert.equal((await V.decryptCipher(raw, uk, {})).login.passkeys, 1);

  // Bewerken zonder fido2 laat ze staan zoals ze waren (zelfde sleutel).
  const edited = await V.encryptCipher({ ...view, login: { ...view.login, fido2: undefined, username: "ander" } }, raw, uk, {});
  assert.deepEqual(edited.login.fido2Credentials, raw.login.fido2Credentials);

  // Delen: de itemsleutel valt weg, alles met de organisatiesleutel (zoals shareItem).
  const shared = await V.encryptCipher({ ...view, organizationId: "o1" }, { ...raw, key: null }, uk, { o1: org });
  const back = await V.decryptPasskeys({ ...shared, organizationId: "o1" }, uk, { o1: org }, true);
  assert.deepEqual(back[0], cred);
  await assert.rejects(V.decryptPasskeys({ ...shared, organizationId: null }, uk, {}, true));

  // Alle passkeys weg: null.
  const none = await V.encryptCipher({ ...view, login: { ...view.login, fido2: [] } }, raw, uk, {});
  assert.equal(none.login.fido2Credentials, null);
});

// Minimale CBOR-lezer voor de test (de site kant): ints, bytes, tekst, maps.
function decodeCbor(buf) {
  let o = 0;
  const read = () => {
    const ib = buf[o++];
    const major = ib >> 5;
    let n = ib & 31;
    if (n === 24) n = buf[o++];
    else if (n === 25) n = (buf[o++] << 8) | buf[o++];
    else if (n === 26) n = ((buf[o++] << 24) >>> 0) + ((buf[o++] << 16) | (buf[o++] << 8) | buf[o++]);
    if (major === 0) return n;
    if (major === 1) return -1 - n;
    if (major === 2) return buf.slice(o, (o += n));
    if (major === 3) return new TextDecoder().decode(buf.slice(o, (o += n)));
    if (major === 5) {
      const m = new Map();
      for (let i = 0; i < n; i++) m.set(read(), read());
      return m;
    }
    throw new Error(`cbor ${major}`);
  };
  const v = read();
  return { value: v, end: o };
}

test("aanmaken: aanvraag nakijken zoals de browser", () => {
  const ok = {
    challenge: P.toB64Url(rand(32)),
    rp: { id: "example.com", name: "Example" },
    user: { id: P.toB64Url(new TextEncoder().encode("user-42")), name: "jonas", displayName: "Jonas" },
    algs: [-8, -7, -257],
  };
  const r = P.cleanCreateRequest(ok, "login.example.com");
  assert.equal(r.rpId, "example.com");
  assert.equal(r.discoverable, true);
  assert.equal(P.cleanCreateRequest({ ...ok, rp: { id: "evil.com" } }, "example.com"), null);
  assert.equal(P.cleanCreateRequest({ ...ok, algs: [-257] }, "example.com"), null, "enkel RSA: de browser");
  assert.equal(P.cleanCreateRequest({ ...ok, attachment: "cross-platform" }, "example.com"), null);
  assert.equal(P.cleanCreateRequest({ ...ok, user: { id: "" } }, "example.com"), null);
  assert.equal(P.cleanCreateRequest({ ...ok, user: { id: P.toB64Url(rand(65)) } }, "example.com"), null);
  assert.equal(P.cleanCreateRequest({ ...ok, rp: {} }, "example.com").rpId, "example.com");
});

test("aanmaken: attestation die een site kan lezen, en daarna aanmelden met dezelfde passkey", async () => {
  const req = P.cleanCreateRequest({
    challenge: P.toB64Url(rand(32)),
    rp: { name: "Example" },
    user: { id: P.toB64Url(new TextEncoder().encode("user-42")), name: "jonas", displayName: "Jonas" },
    algs: [-7],
  }, "example.com");
  const { cred, credential } = await P.createPasskey({ req, origin: "https://example.com" });
  assert.equal(cred.rpId, "example.com");
  assert.equal(cred.counter, "0");
  assert.equal(cred.discoverable, "true");
  assert.ok(P.parseCredentialId(cred.credentialId));

  const client = JSON.parse(Buffer.from(P.fromB64Url(credential.response.clientDataJSON)).toString());
  assert.equal(client.type, "webauthn.create");
  assert.equal(client.origin, "https://example.com");
  assert.equal(client.challenge, req.challenge);

  const att = decodeCbor(P.fromB64Url(credential.response.attestationObject)).value;
  assert.equal(att.get("fmt"), "none");
  assert.equal(att.get("attStmt").size, 0);
  const authData = att.get("authData");
  const rpHash = nodeCrypto.createHash("sha256").update("example.com").digest();
  assert.deepEqual(Buffer.from(authData.slice(0, 32)), rpHash);
  assert.equal(authData[32] & 0x45, 0x45, "UP, UV en AT");
  const idLen = (authData[53] << 8) | authData[54];
  const credId = authData.slice(55, 55 + idLen);
  assert.equal(P.toB64Url(credId), credential.id);
  const cose = decodeCbor(authData.slice(55 + idLen)).value;
  assert.equal(cose.get(1), 2);
  assert.equal(cose.get(3), -7);
  const publicKey = nodeCrypto.createPublicKey({
    key: { kty: "EC", crv: "P-256", x: Buffer.from(cose.get(-2)).toString("base64url"), y: Buffer.from(cose.get(-3)).toString("base64url") },
    format: "jwk",
  });

  // Daarna aanmelden: de handtekening klopt met de sleutel uit de attestation.
  const challenge = P.toB64Url(rand(32));
  const a = await P.assertion({ cred, rpId: "example.com", origin: "https://example.com", challenge, counter: 0, userVerified: true });
  const signed = Buffer.concat([
    Buffer.from(P.fromB64Url(a.response.authenticatorData)),
    nodeCrypto.createHash("sha256").update(Buffer.from(P.fromB64Url(a.response.clientDataJSON))).digest(),
  ]);
  assert.ok(nodeCrypto.verify("sha256", signed, publicKey, Buffer.from(P.fromB64Url(a.response.signature))));

  // Kent de site deze passkey al (excludeCredentials), dan niet nog eens.
  assert.ok(P.excluded([cred], "example.com", [credential.id]));
  assert.ok(!P.excluded([cred], "example.com", [P.toB64Url(rand(16))]));
});
