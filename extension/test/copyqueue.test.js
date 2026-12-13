// "Alles kopiëren" (lib/copyqueue.js): de volgorde, wanneer een plak telt en wanneer de rij stopt
// (node --test extension/test/)
const test = require("node:test");
const assert = require("node:assert/strict");
const Q = require("../lib/copyqueue.js");

const LOGIN = { username: "alex@example.com", password: "correct horse", totp: "JBSWY3DPEHPK3PXP" };
const T0 = 1_700_000_000_000;

test("de stappen volgen een aanmelding: gebruikersnaam, wachtwoord, verificatiecode", () => {
  assert.deepEqual(Q.stepsFor(LOGIN), [
    { kind: "username", value: "alex@example.com" },
    { kind: "password", value: "correct horse" },
    { kind: "totp", secret: "JBSWY3DPEHPK3PXP" },
  ]);
  assert.deepEqual(Q.stepsFor({ username: "", password: "pw", totp: "S" }).map((s) => s.kind), ["password", "totp"]);
  assert.deepEqual(Q.stepsFor(null), []);
});

test("een rij heeft minstens twee stappen; wat van het popupvenster komt wordt nagekeken", () => {
  assert.equal(Q.start([{ kind: "password", value: "pw" }], T0, "a"), null);
  assert.equal(Q.start("rommel", T0, "a"), null);
  // Elke soort hooguit één keer, in de vaste volgorde, lege en onbekende weg.
  const q = Q.start([
    { kind: "totp", secret: "S" },
    { kind: "evil", value: "x" },
    { kind: "password", value: "" },
    { kind: "username", value: "u" },
    { kind: "username", value: "tweede" },
  ], T0, "a");
  assert.deepEqual(q.steps, [{ kind: "username", value: "u" }, { kind: "totp", secret: "S" }]);
  assert.equal(q.at, 0);
  assert.equal(q.id, "a");
  assert.equal(Q.start([{ kind: "username", value: "u" }, { kind: "password", value: "x".repeat(10_001) }], T0, "a"), null);
});

test("elke plak van wat klaarstond zet de volgende klaar; na de laatste is de rij voorbij", () => {
  let q = Q.shown(Q.start(Q.stepsFor(LOGIN), T0, "a"), LOGIN.username);
  assert.equal(Q.current(q).kind, "username");
  let r = Q.pasted(q, T0 + 2000, LOGIN.username.length);
  assert.ok(r.counted);
  assert.equal(r.step.kind, "password");
  q = Q.shown(r.queue, LOGIN.password);
  r = Q.pasted(q, T0 + 4000, LOGIN.password.length);
  assert.equal(r.step.kind, "totp");
  q = Q.shown(r.queue, "123456");
  r = Q.pasted(q, T0 + 9000, 6);
  assert.deepEqual(r, { queue: null, step: null, done: true, counted: true });
});

test("iets anders plakken of twee keer vlak na elkaar telt niet", () => {
  const q = Q.shown(Q.start(Q.stepsFor(LOGIN), T0, "a"), LOGIN.username);
  // Intussen iets anders gekopieerd (andere lengte): de rij blijft waar ze is.
  let r = Q.pasted(q, T0 + 2000, 3);
  assert.equal(r.counted, false);
  assert.equal(r.queue, q);
  // Twee keer plakken binnen 300 ms (toets ingedrukt): enkel de eerste telt.
  r = Q.pasted(q, T0 + 2000, LOGIN.username.length);
  const again = Q.pasted(Q.shown(r.queue, LOGIN.password), T0 + 2100, LOGIN.password.length);
  assert.equal(again.counted, false);
  assert.equal(again.queue.at, 1);
});

test("na een minuut zonder plakken is de rij voorbij (elke plak begint opnieuw te tellen)", () => {
  const q = Q.shown(Q.start(Q.stepsFor(LOGIN), T0, "a"), LOGIN.username);
  assert.equal(Q.expired(q, T0 + Q.IDLE_MS), false);
  assert.equal(Q.expired(q, T0 + Q.IDLE_MS + 1), true);
  const r = Q.pasted(q, T0 + 50_000, LOGIN.username.length);
  assert.equal(Q.expired(r.queue, T0 + 50_000 + Q.IDLE_MS), false);
  assert.deepEqual(Q.pasted(q, T0 + Q.IDLE_MS + 1, LOGIN.username.length), { queue: null, step: null, done: false, counted: false });
  assert.equal(Q.pasted(null, T0, 3).queue, null);
});

test("een \\r die het systeem bij het plakken toevoegt, telt niet mee", () => {
  assert.equal(Q.pasteLength("a\r\nb"), 3);
  const q = Q.shown(Q.start([{ kind: "username", value: "a\nb" }, { kind: "password", value: "pw" }], T0, "a"), "a\nb");
  assert.equal(Q.pasted(q, T0 + 1000, Q.pasteLength("a\r\nb")).counted, true);
});
