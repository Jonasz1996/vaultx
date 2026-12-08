// Login opslaan of bijwerken na een login die je zelf typte (lib/save.js): wanneer wel, wanneer niet.
const test = require("node:test");
const assert = require("node:assert/strict");
const { propose, isNever, promptState, promptView, PROMPT_WINDOW_MS } = require("../lib/save.js");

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

test("vraag in de pagina: kort na de login, niet als het loginformulier terugkwam", () => {
  const at = 1_000_000;
  const p = { id: "v1", kind: "add", origin: "https://a.example", host: "a.example", username: "jonas", at };
  const page = (extra = {}) => ({ origin: "https://a.example", login: false, otp: false, ...extra });
  assert.equal(promptState(p, page(), at + 500), "show");
  assert.equal(promptState(p, page({ origin: "https://app.example" }), at + 500), "show", "na een redirect naar de app");
  assert.equal(promptState(p, page({ login: true }), at + 500), "failed", "zelfde site toont het formulier weer");
  assert.equal(promptState(p, page({ origin: "https://b.example", login: true }), at + 500), "wait");
  assert.equal(promptState(p, page({ otp: true }), at + 500), "wait", "eerst de tweestapscode");
  assert.equal(promptState(p, page(), at + PROMPT_WINDOW_MS + 1), "no", "te lang geleden");
  assert.equal(promptState(p, page(), at - 1), "no");
  assert.equal(promptState({ ...p, quiet: true }, page(), at + 500), "no", "na een mislukte login");
  assert.equal(promptState(p, page(), at + 500, { askInPage: false }), "no", "instelling uit");
  assert.equal(promptState(null, page(), at), "no");
});

test("vraag in de pagina: nooit het wachtwoord, op een andere site enkel de host", () => {
  const p = {
    id: "v1", kind: "update", itemId: "i1", itemName: "Mijn NAS", origin: "https://a.example",
    host: "a.example", hostname: "a.example", username: "jonas", password: "geheim", at: 5,
  };
  const same = promptView(p, "https://a.example");
  assert.deepEqual(same, { id: "v1", kind: "update", host: "a.example", username: "jonas", itemName: "Mijn NAS" });
  assert.deepEqual(promptView(p, "https://app.example"), { id: "v1", kind: "update", host: "a.example", username: "", itemName: "" });
  assert.ok(!JSON.stringify(promptView(p, "https://a.example")).includes("geheim"));
  assert.equal(promptView({ ...p, id: undefined }, null).id, "5", "oud voorstel zonder id");
});
