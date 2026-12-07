// Login opslaan of bijwerken na een login die je zelf typte (lib/save.js): wanneer wel, wanneer niet.
const test = require("node:test");
const assert = require("node:assert/strict");
const { propose, isNever } = require("../lib/save.js");

const item = (id, username, password, extra = {}) => ({ id, username, password, editable: true, ...extra });

test("nieuwe site of nieuwe gebruiker: opslaan; zelfde gegevens: niets", () => {
  assert.deepEqual(propose([], { username: "jonas", password: "pw" }), { kind: "add" });
  const list = [item("a", "jonas", "pw")];
  assert.equal(propose(list, { username: "jonas", password: "pw" }), null);
  assert.equal(propose(list, { username: "JONAS ", password: "pw" }), null, "hoofdletters en spaties tellen niet");
  assert.deepEqual(propose(list, { username: "ander", password: "pw2" }), { kind: "add" });
  assert.equal(propose([], { username: "jonas", password: "" }), null, "zonder wachtwoord niets");
});

test("ander wachtwoord voor een bekende gebruiker: bijwerken (niet als het item niet bewerkbaar is)", () => {
  const list = [item("a", "jonas", "oud"), item("b", "piet", "x")];
  assert.deepEqual(propose(list, { username: "jonas", password: "nieuw" }), { kind: "update", itemId: "a" });
  assert.equal(propose([item("a", "jonas", "oud", { editable: false })], { username: "jonas", password: "nieuw" }), null);
  // Twee items met dezelfde gebruikersnaam: niet raden.
  assert.equal(propose([item("a", "jonas", "1"), item("b", "jonas", "2")], { username: "jonas", password: "3" }), null);
});

test("zonder gebruikersnaam (enkel een wachtwoordveld): één item bijwerken, bij meerdere niets", () => {
  assert.deepEqual(propose([item("a", "jonas", "oud")], { username: "", password: "nieuw" }), { kind: "update", itemId: "a" });
  assert.equal(propose([item("a", "jonas", "oud")], { username: "", password: "oud" }), null);
  assert.equal(propose([item("a", "j", "1"), item("b", "p", "2")], { username: "", password: "3" }), null);
  assert.deepEqual(propose([], { username: "", password: "x" }), { kind: "add" });
});

test("wachtwoord wijzigen (oud, nieuw) en registreren (nieuw, bevestigen)", () => {
  const list = [item("a", "jonas", "oud"), item("b", "piet", "ander")];
  assert.deepEqual(propose(list, { username: "", password: "oud", newPassword: "nieuw" }), { kind: "update", itemId: "a" });
  assert.deepEqual(propose(list, { username: "piet", password: "", newPassword: "nieuw" }), { kind: "update", itemId: "b" });
  assert.equal(propose(list, { username: "jonas", password: "oud", newPassword: "oud" }), null, "zelfde wachtwoord");
  assert.deepEqual(propose([], { username: "nieuw", password: "", newPassword: "pw" }), { kind: "add" });
});

test("instellingen: niet vragen om op te slaan of bij te werken", () => {
  assert.equal(propose([], { username: "j", password: "p" }, { askAdd: false }), null);
  assert.equal(propose([item("a", "j", "oud")], { username: "j", password: "nieuw" }, { askUpdate: false }), null);
  assert.deepEqual(propose([item("a", "j", "oud")], { username: "j", password: "nieuw" }, { askAdd: false }), { kind: "update", itemId: "a" });
});

test("nooit voor deze site: het domein en zijn subdomeinen", () => {
  const list = ["voorbeeld.be", "Bank.example"];
  assert.ok(isNever(list, "voorbeeld.be"));
  assert.ok(isNever(list, "login.voorbeeld.be"));
  assert.ok(isNever(list, "bank.example"));
  assert.ok(!isNever(list, "nietvoorbeeld.be"));
  assert.ok(!isNever(list, "voorbeeld.be.evil.com"));
  assert.ok(!isNever(null, "voorbeeld.be"));
});
