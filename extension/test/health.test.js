// Wachtwoordgezondheid in de Invuller (lib/health.js): zelfde schatting als de webkluis, problemen
// per item en het adres om het wachtwoord te wijzigen.
const test = require("node:test");
const assert = require("node:assert/strict");
const H = require("../lib/health.js");

test("zwak zoals in de webkluis", () => {
  assert.ok(H.isWeak("password"));
  assert.ok(H.isWeak("qwerty2024"));
  assert.ok(H.isWeak("123456789"));
  assert.ok(!H.isWeak("vT7#qL9!xZ2@mK4$"));
  assert.ok(!H.isWeak(""));
});

test("problemen per item: gelekt, zwak, hergebruikt", () => {
  const items = [
    { id: "a", password: "vT7#qL9!xZ2@mK4$" },
    { id: "b", password: "vT7#qL9!xZ2@mK4$" },
    { id: "c", password: "welkom" },
    { id: "d", password: "Nw8$kP3!rQ6@yT1#" },
    { id: "e", password: "" },
    { id: "f", password: "welkom", deletedDate: "2026-01-01" },
  ];
  assert.deepEqual(H.analyze(items, ["d"]), {
    a: ["hergebruikt"],
    b: ["hergebruikt"],
    c: ["zwak"],
    d: ["gelekt"],
  });
});

test("adres om het wachtwoord te wijzigen", () => {
  assert.equal(H.changePasswordUrl("https://github.com/login?x=1"), "https://github.com/.well-known/change-password");
  assert.equal(H.changePasswordUrl("nas.lan:5001"), "https://nas.lan:5001/.well-known/change-password");
  assert.equal(H.changePasswordUrl("http://192.168.1.1/"), "http://192.168.1.1/.well-known/change-password");
  assert.equal(H.changePasswordUrl("androidapp://com.example"), null);
  assert.equal(H.changePasswordUrl(""), null);
});
