// Bladwijzerbalk in Links (lib/bar.js, plugin links-bladwijzerbalk): wat naar Links gaat, wat lokaal
// blijft en het samenvoegen in beide richtingen (node --test extension/test/)
const test = require("node:test");
const assert = require("node:assert/strict");
const P = require("../lib/profile.js");
globalThis.VXProfile = P;
const B = require("../lib/bar.js");

const L = (t, u) => ({ t, u: u || `https://${t.toLowerCase()}.example/` });
const D = (t, ...c) => ({ t, c });
const S = { s: 1 };
const chrome = P.supported("chromium");
const firefox = P.supported("firefox");
const titles = (list) => list.map((n) => (n.s ? "|" : n.c ? `${n.t}/[${titles(n.c).join(",")}]` : n.t));

test("wat Links kan bewaren (zelfde regels als VaultX)", () => {
  assert.ok(B.storable(L("A")));
  assert.ok(B.storable(L("Mail", "mailto:jij@example.com")));
  assert.ok(B.storable(L("Leeg", "https://x.example/")) && B.storable({ t: "", u: "https://x.example/" }));
  assert.ok(B.storable(D("Werk")));
  for (const n of [
    S,
    L("Bookmarklet", "javascript:void(0)"),
    L("Slim", "place:sort=8"),
    L("Intern", "chrome://settings"),
    L("Spatie", " https://x.example/"),
    D(""),
    D(" Werk "),
    D("x".repeat(256)),
    L("x".repeat(2001)),
  ]) {
    assert.equal(B.storable(n), false, JSON.stringify(n).slice(0, 60));
  }
});

test("syncable: enkel wat Links kan bewaren, ook in mappen", () => {
  const local = [L("A"), S, D("Werk", L("B"), L("Js", "javascript:x()")), D("", L("C"))];
  assert.deepEqual(B.syncable(local), [L("A"), D("Werk", L("B"))]);
});

test("wat lokaal blijft, staat na hetzelfde onderdeel als ervoor", () => {
  const local = [L("Js", "javascript:a()"), L("A"), S, L("B"), D("Werk", L("C"), L("Js2", "javascript:b()"))];
  // Links gaf een andere volgorde en een nieuwe link; B is weg.
  const merged = [L("Nieuw"), D("Werk", L("C"), L("D")), L("A")];
  assert.deepEqual(titles(B.withLocal(merged, local)), ["Js", "Nieuw", "Werk/[C,Js2,D]", "A", "|"]);
});

test("eerste keer (geen basis): alles van beide kanten blijft, dubbels één keer", () => {
  const local = [L("A"), L("Js", "javascript:a()"), L("B")];
  const remote = [L("B"), L("C")];
  const { synced, desired } = B.merge(null, local, remote, chrome);
  assert.deepEqual(new Set(titles(synced)), new Set(["A", "B", "C"]));
  assert.ok(titles(desired).includes("Js"));
  assert.equal(synced.some((n) => n.u && n.u.startsWith("javascript:")), false);
});

test("twee richtingen: weg in Links = weg op de balk, nieuw op de balk = nieuw in Links", () => {
  const base = [L("A"), L("B"), D("Werk", L("C"))];
  // In de webinterface: B verwijderd, D in Werk toegevoegd.
  const remote = [L("A"), D("Werk", L("C"), L("D"))];
  // In de browser intussen: E toegevoegd en een bookmarklet.
  const local = [L("A"), L("B"), L("E"), L("Js", "javascript:x()"), D("Werk", L("C"))];
  const { synced, desired } = B.merge(base, local, remote, chrome);
  assert.deepEqual(titles(synced), ["A", "E", "Werk/[C,D]"]);
  assert.deepEqual(titles(desired), ["A", "E", "Js", "Werk/[C,D]"]);
  // Volgende ronde met het resultaat als basis: niets meer te doen.
  const again = B.merge(synced, desired, synced, chrome);
  assert.deepEqual(again.synced, synced);
  assert.deepEqual(again.desired, desired);
});

test("Firefox: scheidingslijnen blijven lokaal en op hun plaats", () => {
  const local = [L("A"), S, L("B")];
  const { synced, desired } = B.merge(null, local, [], firefox);
  assert.deepEqual(titles(synced), ["A", "B"]);
  assert.deepEqual(titles(desired), ["A", "|", "B"]);
});

test("een adres dat de browser niet kan tonen, blijft in Links staan", () => {
  // file: kan Firefox niet aanmaken; Links mag het wel bewaren.
  const remote = [L("Bestand", "file:///tmp/x.html"), L("A")];
  const { synced, desired } = B.merge(remote, [L("A")], remote, firefox);
  assert.deepEqual(synced, remote);
  assert.deepEqual(P.visible(desired, firefox), [L("A")]);
});
