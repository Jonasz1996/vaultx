// Generator van de extensie (lib/generator.js): wachtwoord, wachtzin en gebruikersnaam zoals de
// Bitwarden-extensie, met dezelfde tekensets als de webkluis (node --test extension/test/)
const test = require("node:test");
const assert = require("node:assert/strict");
require("../lib/vendor/eff-words.js");
const G = require("../lib/generator.js");

const CLEAR = { upper: "ABCDEFGHJKLMNPQRSTUVWXYZ", lower: "abcdefghijkmnopqrstuvwxyz", digits: "23456789", symbols: "!@#$%^&*-_=+?" };
const count = (s, set) => [...s].filter((c) => set.includes(c)).length;

test("wachtwoord: lengte, elke gekozen groep, minima, geen tekens die op elkaar lijken", () => {
  for (let i = 0; i < 200; i++) {
    const p = G.password({});
    assert.equal(p.length, 20);
    for (const set of Object.values(CLEAR)) assert.ok(count(p, set) >= 1, p);
    assert.equal(count(p, Object.values(CLEAR).join("")), 20, `enkel heldere tekens: ${p}`);
  }
  const p = G.password({ length: 10, minDigits: 4, minSymbols: 3 });
  assert.equal(p.length, 10);
  assert.ok(count(p, CLEAR.digits) >= 4 && count(p, CLEAR.symbols) >= 3, p);
  // Zoals Bitwarden: de lengte is minstens de som van de minima (1 + 1 + 4 + 3).
  assert.equal(G.password({ length: 8, minDigits: 4, minSymbols: 3 }).length, 9);
  // Minima langer dan de lengte: het wachtwoord groeit mee.
  assert.equal(G.password({ length: 5, minDigits: 9, minSymbols: 9 }).length, 20);
  assert.match(G.password({ upper: false, digits: false, symbols: false, length: 30 }), /^[a-km-z]{30}$/);
  // Alles uit: toch kleine letters, nooit een leeg wachtwoord.
  assert.match(G.password({ upper: false, lower: false, digits: false, symbols: false }), /^[a-z]{20}$/);
  assert.equal(G.password({ length: 1000 }).length, 128);
  assert.equal(G.password({ length: 1 }).length, 5);
  assert.match(G.password({ avoidAmbiguous: false, symbols: false, length: 128 }), /^[A-Za-z0-9]{128}$/);
});

test("wachtzin: EFF-woorden, scheidingsteken, hoofdletter en één cijfer", () => {
  const words = new Set(globalThis.VXWords);
  assert.equal(words.size, 7776);
  const p = G.passphrase({ words: 6, separator: ".", capitalize: false, number: false });
  const parts = p.split(".");
  assert.equal(parts.length, 6);
  for (const w of parts) assert.ok(words.has(w), w);
  // Standaard "-", maar de EFF-lijst heeft vier woorden met een koppelteken (felt-tip, t-shirt, yo-yo,
  // drop-down): tel daarom met een ander scheidingsteken.
  assert.equal(G.normalize({}).passphrase.separator, "-");
  const q = G.passphrase({ separator: "_" });
  const qp = q.split("_");
  assert.equal(qp.length, 5);
  assert.ok(qp.every((w) => /^[A-Z]/.test(w)), q);
  assert.equal(qp.filter((w) => /\d$/.test(w)).length, 1, q);
  assert.equal(G.passphrase({ words: 1, separator: "_" }).split("_").length, 3);
  assert.equal(G.passphrase({ separator: "+++++" }).split("+++").length, 5);
});

test("gebruikersnaam: woord, plus-adres, catch-all; leeg zonder e-mail of domein", () => {
  assert.match(G.username({}), /^[a-z-]+\d{4}$/);
  assert.match(G.username({ capitalize: true, number: false }), /^[A-Z][a-z-]*$/);
  assert.match(G.username({ type: "plus", email: "jonas@example.com" }), /^jonas\+[a-z0-9]{8}@example\.com$/);
  assert.equal(G.username({ type: "plus", email: "geen-adres" }), "");
  assert.match(G.username({ type: "catchall", domain: "@example.com" }), /^[a-z0-9]{8}@example\.com$/);
  assert.equal(G.username({ type: "catchall", domain: "" }), "");
});

test("opties: oude of kapotte waarden worden begrensd, generate volgt de soort, sterkte in bits", () => {
  const o = G.normalize({ kind: "x", password: { length: "abc", minDigits: -3 }, passphrase: { words: 99 }, username: { type: "?" } });
  assert.equal(o.kind, "password");
  assert.equal(o.password.length, 20);
  assert.equal(o.password.minDigits, 0);
  assert.equal(o.passphrase.words, 20);
  assert.equal(o.username.type, "word");
  assert.deepEqual(G.normalize(null), G.normalize(G.DEFAULTS));
  assert.equal(G.generate({ kind: "passphrase", passphrase: { words: 4, separator: " " } }).split(" ").length, 4);
  assert.match(G.generate({ kind: "username", username: { type: "catchall", domain: "x.be" } }), /@x\.be$/);
  assert.equal(G.generate({}).length, 20);
  assert.equal(G.bits({}), Math.floor(20 * Math.log2(24 + 25 + 8 + 13)));
  assert.equal(G.bits({ kind: "passphrase" }), Math.floor(5 * Math.log2(7776) + Math.log2(50)));
  assert.equal(G.bits({ kind: "username" }), 0);
  const seen = new Set();
  for (let i = 0; i < 2000; i++) {
    const n = G.randomBelow(7);
    assert.ok(n >= 0 && n < 7 && Number.isInteger(n));
    seen.add(n);
  }
  assert.equal(seen.size, 7);
});

test("passwordrules lezen", () => {
  const r = G.parsePasswordRules("minlength: 8; maxlength: 16; required: lower; required: upper, digit; allowed: [-_!]; max-consecutive: 2; onbekend: x");
  assert.equal(r.minLength, 8);
  assert.equal(r.maxLength, 16);
  assert.equal(r.maxConsecutive, 2);
  assert.equal(r.required.length, 2);
  assert.match(r.required[1], /A/);
  assert.match(r.required[1], /7/);
  assert.equal(r.allowed, "-_!");
  assert.deepEqual(G.parsePasswordRules(""), { required: [] });
});

test("generator volgt de regels van het veld", () => {
  for (let i = 0; i < 200; i++) {
    const rules = G.fieldRules({ maxLength: 12, passwordrules: "required: upper; required: digit; allowed: lower; max-consecutive: 1" });
    const v = G.generate({ kind: "password", password: { length: 30 } }, rules);
    assert.equal(v.length, 12);
    assert.match(v, /[A-Z]/);
    assert.match(v, /[0-9]/);
    assert.match(v, /^[A-Za-z0-9]+$/);
    assert.ok(!/(.)\1/.test(v));
  }
  // Enkel maxlength: je eigen tekensets, korter.
  const v = G.generate({ kind: "password", password: { length: 30 } }, G.fieldRules({ maxLength: 10 }));
  assert.equal(v.length, 10);
  // Pattern: enkel cijfers.
  const pin = G.generate({ kind: "password" }, G.fieldRules({ pattern: "[0-9]{6}", maxLength: 6, passwordrules: "required: digit" }));
  assert.match(pin, /^[0-9]{6}$/);
  // Wachtzin te lang voor het veld: dan een wachtwoord dat past.
  const short = G.generate({ kind: "passphrase" }, G.fieldRules({ maxLength: 15 }));
  assert.ok(short.length <= 15);
  // Zonder regels: zoals altijd.
  assert.equal(G.generate({ kind: "password", password: { length: 22 } }, null).length, 22);
  assert.equal(G.passwordForRules({ length: 20 }, {}).adjusted, false);
});
