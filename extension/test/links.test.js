// Bewaren in Links (lib/links.js, backlog 211): wat het contextmenu bewaart, collecties met hun pad,
// tags zoals VaultX ze leest (node --test extension/test/)
const test = require("node:test");
const assert = require("node:assert/strict");
const L = require("../lib/links.js");

test("enkel http(s)-pagina's", () => {
  assert.ok(L.savable("https://example.com/a?b=1#c"));
  assert.ok(L.savable("http://192.168.1.10:8080/"));
  for (const bad of ["", "chrome://extensions", "about:blank", "file:///etc/hosts", "javascript:alert(1)", "moz-extension://x/popup.html", "geen adres"]) {
    assert.equal(L.savable(bad), false, bad);
  }
});

test("contextmenu: de pagina met de selectie als beschrijving, of de link onder de muis", () => {
  const tab = { url: "https://wiki.example.com/start", title: "  Start \n pagina " };
  assert.deepEqual(L.draftFromMenu("page", { pageUrl: tab.url, selectionText: "  een stuk tekst  " }, tab), {
    url: "https://wiki.example.com/start",
    name: "Start pagina",
    description: "een stuk tekst",
  });
  // Vanuit een iframe: het adres van het tabblad, niet dat van het frame.
  const fromFrame = L.draftFromMenu("page", { pageUrl: tab.url, frameUrl: "https://ads.example.net/x" }, tab);
  assert.equal(fromFrame.url, tab.url);
  // Een lange selectie wordt ingekort.
  assert.equal(L.draftFromMenu("page", { selectionText: "x".repeat(5000) }, tab).description.length, L.MAX_SELECTION);
  // Link: zijn eigen adres; de selectie (kan elders op de pagina staan) wordt geen titel.
  assert.deepEqual(L.draftFromMenu("link", { linkUrl: "https://docs.example.com/a", selectionText: "iets anders" }, tab), {
    url: "https://docs.example.com/a",
    name: "",
    description: "",
  });
  assert.equal(L.draftFromMenu("link", { linkUrl: "https://docs.example.com/a", linkText: " Docs " }, tab).name, "Docs");
  // Niets te bewaren: een interne pagina of een javascript:-link.
  assert.equal(L.draftFromMenu("page", {}, { url: "chrome://newtab", title: "Nieuw tabblad" }), null);
  assert.equal(L.draftFromMenu("link", { linkUrl: "javascript:void(0)" }, tab), null);
});

test("een draft van het contextmenu blijft 10 minuten", () => {
  const now = 1_000_000_000;
  const d = { url: "https://example.com/", name: "Voorbeeld", description: "tekst", at: now - 60_000 };
  assert.deepEqual(L.freshDraft(d, now), { url: "https://example.com/", name: "Voorbeeld", description: "tekst" });
  assert.equal(L.freshDraft({ ...d, at: now - L.DRAFT_TTL_MS - 1 }, now), null);
  assert.equal(L.freshDraft({ ...d, at: now + 5 * 60_000 }, now), null, "uit de toekomst");
  assert.equal(L.freshDraft({ ...d, url: "about:blank" }, now), null);
  assert.equal(L.freshDraft(null, now), null);
  assert.equal(L.freshDraft({ url: d.url }, now), null, "zonder tijdstip");
});

test("collecties: met hun pad, op pad gesorteerd, ook met een lus of een verdwenen ouder", () => {
  const cols = [
    { id: "p", name: "Proxmox", parent_id: "h" },
    { id: "h", name: "Homelab", parent_id: null },
    { id: "a", name: "archief", parent_id: null },
    { id: "n", name: "Nodes 10", parent_id: "p" },
    { id: "m", name: "Nodes 9", parent_id: "p" },
    { id: "w", name: "Wees", parent_id: "weg" },
  ];
  assert.deepEqual(L.collectionOptions(cols), [
    ["a", "archief"],
    ["h", "Homelab"],
    ["p", "Homelab › Proxmox"],
    ["m", "Homelab › Proxmox › Nodes 9"],
    ["n", "Homelab › Proxmox › Nodes 10"],
    ["w", "Wees"],
  ]);
  const loop = [
    { id: "x", name: "X", parent_id: "y" },
    { id: "y", name: "Y", parent_id: "x" },
  ];
  assert.deepEqual(L.collectionOptions(loop).map(([id]) => id).sort(), ["x", "y"]);
  assert.deepEqual(L.collectionOptions(null), []);
});

test("de collectie die het formulier kiest", () => {
  const cols = [{ id: "h" }, { id: "p" }];
  assert.equal(L.preselect({ collection_id: "p" }, "h", cols), "p", "die van de bestaande link");
  assert.equal(L.preselect({ collection_id: null }, "h", cols), "", "bestaande link zonder collectie");
  assert.equal(L.preselect(null, "h", cols), "h", "de vorige keuze");
  assert.equal(L.preselect(null, "weg", cols), "", "vorige keuze bestaat niet meer");
  assert.equal(L.preselect(null, "", cols), "");
});

test("tags zoals VaultX ze leest, en suggesties om aan te klikken", () => {
  assert.deepEqual(L.parseTags(" #lezen, homelab ,,  ##twee  woorden ,lezen\nnieuw "), ["lezen", "homelab", "twee woorden", "nieuw"]);
  assert.deepEqual(L.parseTags(""), []);
  assert.equal(L.parseTags("x".repeat(300))[0].length, 100);
  assert.equal(L.parseTags(Array.from({ length: 80 }, (_, i) => `t${i}`).join(",")).length, 50);
  assert.deepEqual(L.suggestions(["docs", "Lezen", "homelab", "", 5], "lezen, nieuw"), ["docs", "homelab"]);
  assert.equal(L.suggestions(Array.from({ length: 40 }, (_, i) => `t${i}`), "").length, 12);
  assert.equal(L.addTag("lezen, nieuw", "docs"), "lezen, nieuw, docs");
  assert.equal(L.addTag("Docs", "docs"), "Docs", "niet twee keer");
  assert.equal(L.addTag("", "docs"), "docs");
});

test("wat naar VaultX gaat, en Openen in VaultX", () => {
  assert.deepEqual(
    L.linkBody({ url: " https://example.com/ ", name: " Een \n titel ", description: "regel 1\nregel 2", collectionId: "", tags: "#a, b" }),
    { url: "https://example.com/", name: "Een titel", description: "regel 1\nregel 2", collection_id: null, tags: ["a", "b"] },
  );
  assert.equal(L.linkBody({ collectionId: "c1" }).collection_id, "c1");
  assert.equal(L.linkBody({ description: "x".repeat(30000) }).description.length, 20000);
  assert.equal(L.linksPage("https://vaultx.example.com/", "c1"), "https://vaultx.example.com/links?c=c1");
  assert.equal(L.linksPage("https://vaultx.example.com", null), "https://vaultx.example.com/links?c=unsorted");
});
