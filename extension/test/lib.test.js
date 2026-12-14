// Unittests voor de bibliotheken van de extensie: node --test extension/test/
const test = require("node:test");
const assert = require("node:assert/strict");
const { uriMatches, matchingItems, domainGroups, autoPick, shouldSubmit, secureUrl } = require("../lib/match.js");
const { totpCode, parseTotp } = require("../lib/totp.js");
const bw = require("../lib/bw.js");
globalThis.hashwasm = require("../lib/vendor/argon2.umd.min.js");

test("enkel exact dezelfde host en poort", () => {
  const item = "https://login.example.com";
  assert.ok(uriMatches(item, null, "https://login.example.com/sign-in?x=1"));
  assert.ok(uriMatches(item, null, "https://LOGIN.example.com./"));
  assert.ok(!uriMatches(item, null, "https://evil.example.com/"));
  assert.ok(!uriMatches(item, null, "https://example.com/"));
  assert.ok(!uriMatches(item, null, "https://login.example.com.evil.test/"));
  assert.ok(!uriMatches(item, null, "https://login.example.com:8443/"));
  assert.ok(uriMatches("https://login.example.com:443/x", null, "https://login.example.com/"));
  assert.ok(uriMatches("http://app.lan:8080", null, "http://app.lan:8080/login"));
  assert.ok(!uriMatches("http://app.lan:8080", null, "http://app.lan:8081/login"));
});

test("geen http als het item https heeft; zonder schema geldt https", () => {
  assert.ok(!uriMatches("https://app.lan", null, "http://app.lan/"));
  assert.ok(uriMatches("http://app.lan", null, "https://app.lan/"));
  assert.ok(uriMatches("app.lan", null, "https://app.lan/"));
  assert.ok(!uriMatches("app.lan", null, "http://app.lan/"));
  assert.ok(!uriMatches("javascript:alert(1)", null, "https://app.lan/"));
});

test("Bitwarden-matchtypes", () => {
  assert.ok(!uriMatches("https://a.lan", 5, "https://a.lan/"));
  assert.ok(uriMatches("https://a.lan/admin", 2, "https://a.lan/admin/login"));
  assert.ok(!uriMatches("https://a.lan/admin", 2, "https://a.lan/other"));
  assert.ok(uriMatches("https://a.lan/x", 3, "https://a.lan/x"));
  assert.ok(!uriMatches("https://a.lan/x", 3, "https://a.lan/x?y"));
  // Een reguliere expressie geldt enkel samen met dezelfde host.
  assert.ok(!uriMatches("^https://.*$", 4, "https://b.lan/"));
  // Domein (0) is bij ons gewoon dezelfde host.
  assert.ok(!uriMatches("https://a.lan", 0, "https://sub.a.lan/"));
  const items = [{ id: 1, uris: [{ uri: "https://a.lan" }] }, { id: 2, uris: [{ uri: "https://b.lan" }] }];
  assert.deepEqual(matchingItems(items, "https://b.lan/login").map((i) => i.id), [2]);
});

test("equivalente domeinen: een andere host enkel via een groep, met schema en poort", () => {
  const groups = [["example.com", "192.168.1.10"], ["vault.example.org", "[fe80::1]", "fe80::1"]];
  const item = "https://vault.example.com";
  // Via de groep: het IP-adres geldt als dezelfde site (en omgekeerd).
  assert.ok(uriMatches(item, null, "https://192.168.1.10/login", groups));
  assert.ok(uriMatches(item, 0, "https://192.168.1.10/", groups));
  assert.ok(uriMatches("https://192.168.1.10", null, "https://vault.example.com/", groups));
  // Zonder groepen of met een ander matchtype blijft het strikt.
  assert.ok(!uriMatches(item, null, "https://192.168.1.10/"));
  assert.ok(!uriMatches(item, 1, "https://192.168.1.10/", groups));
  assert.ok(!uriMatches(item, 2, "https://192.168.1.10/", groups));
  // Schema en poort gelden nog altijd.
  assert.ok(!uriMatches(item, null, "http://192.168.1.10/", groups));
  assert.ok(!uriMatches(item, null, "https://192.168.1.10:8006/", groups));
  assert.ok(uriMatches("http://192.168.1.10", null, "https://vault.example.com/", groups));
  // Twee hosts onder hetzelfde domein uit de groep blijven verschillende sites.
  assert.ok(!uriMatches(item, null, "https://evil.example.com/", groups));
  // Een IP-adres enkel exact; een naam lijkt niet op een ander domein dat er zo eindigt.
  assert.ok(!uriMatches(item, null, "https://192.168.1.100/", groups));
  assert.ok(!uriMatches(item, null, "https://notexample.com/", groups));
  // Een volledige hostnaam in de groep: enkel die host (en wat eronder valt).
  assert.ok(uriMatches("https://vault.example.org", null, "https://[fe80::1]/", groups));
  assert.ok(!uriMatches("https://other.example.org", null, "https://[fe80::1]/", groups));
  const items = [{ id: 1, uris: [{ uri: item }] }, { id: 2, uris: [{ uri: "https://b.lan" }] }];
  assert.deepEqual(matchingItems(items, "https://192.168.1.10/", groups).map((i) => i.id), [1]);
});

test("domeingroepen uit /api/sync", () => {
  assert.deepEqual(domainGroups(null), []);
  assert.deepEqual(domainGroups({ equivalentDomains: null, globalEquivalentDomains: null }), []);
  assert.deepEqual(
    domainGroups({
      equivalentDomains: [["Example.com", "192.168.1.10"], ["alleen.example"], "x"],
      globalEquivalentDomains: [
        { type: 1, domains: ["google.com", "youtube.com"], excluded: false },
        { type: 2, domains: ["apple.com", "icloud.com"], excluded: true },
      ],
    }),
    [["example.com", "192.168.1.10"], ["google.com", "youtube.com"]],
  );
});

test("TOTP volgens RFC 6238 (SHA1, SHA256, SHA512)", async () => {
  const s1 = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"; // "12345678901234567890"
  const s256 = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZA";
  const s512 = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQGEZDGNA";
  const cases = [
    [59, "94287082", "46119246", "90693936"],
    [1111111109, "07081804", "68084774", "25091201"],
    [20000000000, "65353130", "77737706", "47863826"],
  ];
  for (const [t, c1, c256, c512] of cases) {
    const now = t * 1000;
    assert.equal((await totpCode(`otpauth://totp/x?secret=${s1}&digits=8`, now)).code, c1);
    assert.equal((await totpCode(`otpauth://totp/x?secret=${s256}&digits=8&algorithm=SHA256`, now)).code, c256);
    assert.equal((await totpCode(`otpauth://totp/x?secret=${s512}&digits=8&algorithm=SHA512`, now)).code, c512);
  }
  assert.equal((await totpCode("JBSWY3DPEHPK3PXP", 0)).code.length, 6);
  assert.equal(parseTotp("otpauth://hotp/x?secret=JBSWY3DPEHPK3PXP"), null);
  // Steam Guard: 5 tekens uit het Steam-alfabet (zoals de Bitwarden-apps en de webkluis).
  assert.equal(parseTotp("steam://JBSWY3DPEHPK3PXP").digits, 5);
  assert.match((await totpCode("steam://JBSWY3DPEHPK3PXP", 0)).code, /^[23456789BCDFGHJKMNPQRTVWXY]{5}$/);
  assert.equal(parseTotp("geen geheim!"), null);
});

test("kluis openen in het Bitwarden-formaat (PBKDF2 en Argon2id)", async () => {
  const userKey = crypto.getRandomValues(new Uint8Array(64));
  for (const params of [
    { kdf: 0, iterations: 600000, salt: "jonas@example.com" },
    { kdf: 1, iterations: 3, memory: 64, parallelism: 4, salt: "jonas@example.com" },
  ]) {
    const mkey = await bw.masterKey(params, "correct horse");
    const encUserKey = await bw.encryptBytes(userKey, await bw.stretch(mkey));
    assert.deepEqual(await bw.openUserKey(mkey, encUserKey), userKey);
    const wrong = await bw.masterKey(params, "fout");
    await assert.rejects(bw.openUserKey(wrong, encUserKey));
  }
  await assert.rejects(bw.masterKey({ kdf: 0, iterations: 1, salt: "x" }, "pw"), /te weinig/);
  await assert.rejects(bw.masterKey({ kdf: 1, iterations: 1, memory: 1, parallelism: 1, salt: "x" }, "pw"), /te zwakke/);
});

test("login-item met itemsleutel en vx-velden", async () => {
  const uk = crypto.getRandomValues(new Uint8Array(64));
  const ik = crypto.getRandomValues(new Uint8Array(64));
  const e = (s) => bw.encryptBytes(new TextEncoder().encode(s), ik);
  const raw = {
    id: "c1", type: 1, key: await bw.encryptBytes(ik, uk), name: await e("Grafana"), reprompt: 0,
    login: { username: await e("admin"), password: await e("geheim"), totp: await e("JBSWY3DPEHPK3PXP"), uris: [{ uri: await e("https://grafana.lan"), match: null }] },
    fields: [{ name: await e("vx:enter"), value: await e("Nee"), type: 0 }],
  };
  const item = await bw.decryptLogin(raw, uk);
  assert.equal(item.name, "Grafana");
  assert.equal(item.password, "geheim");
  assert.equal(item.uris[0].uri, "https://grafana.lan");
  assert.equal(item.submit, false);
  assert.equal(item.autofill, true);
  assert.equal(await bw.decryptLogin({ ...raw, type: 2 }, uk), null);
  assert.equal(await bw.decryptLogin({ ...raw, deletedDate: "2026-01-01" }, uk), null);
  // Backlog 165: gearchiveerd in een Bitwarden-app = niet invullen.
  assert.equal(await bw.decryptLogin({ ...raw, archivedDate: "2026-12-01T00:00:00Z" }, uk), null);
});

test("ESSO: LDAP-hosts van VaultX, exact dezelfde host en poort", () => {
  const { onLdapHost, ldapPassword } = require("../lib/match.js");
  const hosts = ["fw.example.com", "nas.lan:8443"];
  assert.ok(onLdapHost(hosts, "https://fw.example.com/index.php"));
  assert.ok(onLdapHost(hosts, "http://fw.example.com/"));
  assert.ok(!onLdapHost(hosts, "https://fw.example.com:4443/"));
  assert.ok(!onLdapHost(hosts, "https://evil.fw.example.com/"));
  assert.ok(!onLdapHost(hosts, "https://fw.example.com.evil.test/"));
  assert.ok(onLdapHost(hosts, "https://nas.lan:8443/ui/signin"));
  assert.ok(!onLdapHost(hosts, "https://nas.lan/ui/signin"));
  assert.ok(!onLdapHost(["fw.example.com/pad"], "https://fw.example.com/"));
  assert.ok(!onLdapHost(null, "https://fw.example.com/"));
  assert.equal(ldapPassword("geheim", "123456"), "geheim;123456");
  assert.equal(ldapPassword("geheim", undefined), "geheim");
});

test("automatisch invullen: één item, of het item dat je op deze site koos", () => {
  const a = { id: "a", autofill: true, reprompt: false };
  const b = { id: "b", autofill: true, reprompt: false };
  const nee = { id: "n", autofill: false, reprompt: false };
  const vraag = { id: "r", autofill: true, reprompt: true };
  assert.equal(autoPick([a], null, {}), a);
  assert.equal(autoPick([nee], null, {}), null);
  assert.equal(autoPick([vraag], null, {}), null);
  assert.equal(autoPick([a, b], null, {}), null);
  assert.equal(autoPick([a, b], "b", {}), b);
  assert.equal(autoPick([a, nee], "n", {}), null);
  assert.equal(autoPick([a, b], "weg", {}), null);
  assert.equal(autoPick([a], null, { autofill: false }), null);
});

test("Enter: vx:enter in het item wint van de instelling", () => {
  assert.equal(shouldSubmit({ submit: true, enterExplicit: false }, {}), true);
  assert.equal(shouldSubmit({ submit: true, enterExplicit: false }, { autoEnter: false }), false);
  assert.equal(shouldSubmit({ submit: true, enterExplicit: true }, { autoEnter: false }), true);
  assert.equal(shouldSubmit({ submit: false, enterExplicit: true }, { autoEnter: true }), false);
});

test("SSO-beheer: autofill-account per app op host (en poort)", () => {
  const { accountFor } = require("../lib/match.js");
  const accounts = [
    { app: "NPM", cipher_id: "c-npm", hosts: ["npm.example.com"] },
    { app: "PVE", cipher_id: "c-pve", hosts: ["pve.example.com:8006"] },
  ];
  assert.equal(accountFor(accounts, "https://npm.example.com/login"), "c-npm");
  assert.equal(accountFor(accounts, "https://npm.example.com:8443/"), null);
  assert.equal(accountFor(accounts, "https://pve.example.com:8006/"), "c-pve");
  assert.equal(accountFor(accounts, "https://pve.example.com/"), null);
  assert.equal(accountFor(accounts, "https://evil.example/npm.example.com"), null);
  assert.equal(accountFor(null, "https://npm.example.com/"), null);
});

test("VaultX enkel via https; http enkel naar deze computer zelf (Invuller ronde 2, punt 2)", () => {
  for (const ok of [
    "https://vaultx.example.com",
    "https://192.0.2.10:8443/vaultx",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
    "http://127.1.2.3",
    "http://[::1]:8000",
    "http://vaultx.localhost",
    "HTTP://LOCALHOST.",
  ])
    assert.ok(secureUrl(ok), ok);
  for (const bad of [
    "http://vaultx.example.com",
    "http://192.0.2.10",
    "http://10.0.0.5:8080",
    "http://localhost.example.com",
    "http://127.0.0.1.example.com",
    "http://[::2]",
    "ftp://localhost",
    "vaultx.example.com",
    "",
  ])
    assert.ok(!secureUrl(bad), bad);
});
