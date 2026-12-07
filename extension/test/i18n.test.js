// Talen van de extensie (lib/i18n.js): elke tekst in de broncode heeft een Engelse vertaling met
// dezelfde {plaatshouders}, en de taal volgt de browser tenzij je ze kiest (node --test extension/test/)
const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync, readdirSync, statSync } = require("node:fs");
const { join, relative } = require("node:path");
const i18n = require("../lib/i18n.js");

const ROOT = join(__dirname, "..");
const SKIP = new Set(["test", "node_modules", "vendor", "_locales", "icons", "dist"]);

function sources(dir = ROOT, out = []) {
  for (const n of readdirSync(dir).sort()) {
    if (SKIP.has(n)) continue;
    const f = join(dir, n);
    if (statSync(f).isDirectory()) sources(f, out);
    else if (n.endsWith(".js") && f !== join(ROOT, "lib", "i18n.js")) out.push(f);
  }
  return out;
}

const STR = String.raw`"((?:[^"\\]|\\.)*)"`;

/** Alle teksten in t("..."), nl("...") en tn(n, "...", "..."): { tekst: bestand }. */
function texts() {
  const found = new Map();
  for (const f of sources()) {
    const src = readFileSync(f, "utf8");
    const add = (s) => found.set(JSON.parse(`"${s}"`), relative(ROOT, f));
    for (const m of src.matchAll(new RegExp(String.raw`\b(?:t|nl)\(\s*` + STR, "g"))) add(m[1]);
    for (const m of src.matchAll(new RegExp(String.raw`\btn\([^,]+,\s*` + STR + String.raw`\s*,\s*` + STR, "g"))) {
      add(m[1]);
      add(m[2]);
    }
  }
  return found;
}

const vars = (s) => [...s.matchAll(/\{(\w+)\}/g)].map((m) => m[1]).sort();

test("elke tekst in de code heeft een Engelse vertaling, en geen vertaling blijft over", () => {
  const found = texts();
  assert.ok(found.size > 300, `${found.size} teksten gevonden`);
  const missing = [...found].filter(([s]) => !Object.prototype.hasOwnProperty.call(i18n.EN, s)).map(([s, f]) => `${f}: ${s}`);
  assert.deepEqual(missing, [], "zonder Engelse vertaling");
  const unused = Object.keys(i18n.EN).filter((s) => !found.has(s));
  assert.deepEqual(unused, [], "vertaling die de code niet meer gebruikt");
});

test("vertalingen: dezelfde plaatshouders, niet leeg", () => {
  for (const [nl, en] of Object.entries(i18n.EN)) {
    assert.ok(typeof en === "string" && en.trim(), `lege vertaling voor ${nl}`);
    assert.deepEqual(vars(en), vars(nl), `plaatshouders in ${JSON.stringify(nl)}`);
  }
});

test("teksten staan letterlijk tussen dubbele aanhalingstekens (anders vindt de test ze niet)", () => {
  const bad = [];
  for (const f of sources()) {
    const src = readFileSync(f, "utf8");
    for (const re of [/\b(?:t|nl)\(\s*['`]/g, /\btn\([^,()]+,\s*['`]/g]) {
      for (const m of src.matchAll(re)) bad.push(`${relative(ROOT, f)}: ${src.slice(m.index, m.index + 40)}`);
    }
  }
  assert.deepEqual(bad, []);
});

test("taal: keuze in Instellingen wint, anders die van de browser (Nederlands of anders Engels)", () => {
  const saved = globalThis.chrome;
  try {
    const ui = (l) => (globalThis.chrome = { i18n: { getUILanguage: () => l } });
    ui("nl-BE");
    assert.equal(i18n.detect("auto"), "nl");
    assert.equal(i18n.detect("en"), "en");
    ui("en-US");
    assert.equal(i18n.detect("auto"), "en");
    assert.equal(i18n.detect("nl"), "nl");
    ui("de-DE");
    assert.equal(i18n.detect(undefined), "en");
    ui("nl");
    assert.equal(i18n.detect("fr"), "nl");

    assert.equal(i18n.setLang("en"), "en");
    ui("en-US");
    assert.equal(i18n.locale(), "en-us");
    ui("de-DE");
    assert.equal(i18n.locale(), "en-GB");
    assert.equal(i18n.setLang("nl"), "nl");
    assert.equal(i18n.locale(), "nl-BE");
  } finally {
    globalThis.chrome = saved;
    i18n.setLang("nl");
  }
});

test("t en tn: vertalen, invullen, enkelvoud en meervoud", () => {
  const warn = console.warn;
  const warnings = [];
  console.warn = (...a) => warnings.push(a.join(" "));
  try {
    i18n.setLang("nl");
    assert.equal(i18n.t("Kluis"), "Kluis");
    assert.equal(i18n.tn(1, "{n} item", "{n} items"), "1 item");
    assert.equal(i18n.t("Fout {status}", { status: 502 }), "Fout 502");
    i18n.setLang("en");
    assert.equal(i18n.t("Kluis"), "Vault");
    assert.equal(i18n.tn(1, "{n} bladwijzer", "{n} bladwijzers"), "1 bookmark");
    assert.equal(i18n.tn(3, "{n} bladwijzer", "{n} bladwijzers"), "3 bookmarks");
    assert.equal(i18n.t("Fout {status}", { status: 502 }), "Error 502");
    // Onbekende plaatshouder blijft staan; nl() geeft de tekst ongewijzigd terug.
    assert.equal(i18n.t("Fout {status}"), "Error {status}");
    assert.equal(i18n.nl("Kluis"), "Kluis");
    // Zonder vertaling: de Nederlandse tekst, met één waarschuwing (de e2e-test let daarop).
    assert.equal(warnings.length, 0);
    assert.equal(i18n.t("Iets zonder vertaling"), "Iets zonder vertaling");
    i18n.t("Iets zonder vertaling");
    assert.equal(warnings.length, 1);
    assert.match(warnings[0], /geen Engelse vertaling/);
  } finally {
    console.warn = warn;
    i18n.setLang("nl");
  }
});

test("_locales: Nederlands en Engels met dezelfde sleutels, alles uit het manifest bestaat", () => {
  const manifest = readFileSync(join(ROOT, "manifest.json"), "utf8");
  const nl = JSON.parse(readFileSync(join(ROOT, "_locales", "nl", "messages.json"), "utf8"));
  const en = JSON.parse(readFileSync(join(ROOT, "_locales", "en", "messages.json"), "utf8"));
  assert.deepEqual(Object.keys(nl).sort(), Object.keys(en).sort());
  for (const m of manifest.matchAll(/__MSG_(\w+)__/g)) {
    assert.ok(en[m[1]] && en[m[1]].message, `en: ${m[1]}`);
    assert.ok(nl[m[1]] && nl[m[1]].message, `nl: ${m[1]}`);
  }
  assert.equal(JSON.parse(manifest).default_locale, "en");
});
