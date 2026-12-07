// VaultX-profiel: samenvoegen, toepassen en versleutelen (node --test extension/test/)
const test = require("node:test");
const assert = require("node:assert/strict");
const P = require("../lib/profile.js");
const bw = require("../lib/bw.js");

const L = (t, u) => ({ t, u: u || `https://${t.toLowerCase()}.example/` });
const D = (t, ...c) => ({ t, c });
const S = { s: 1 };
const chrome = P.supported("chromium");
const firefox = P.supported("firefox");
const titles = (list) => list.map((n) => (n.s ? "|" : n.c ? `${n.t}/` : n.t));

test("hoofdmappen van Chrome (folderType, twee opslagplaatsen) en Firefox", () => {
  const chromeTree = [
    {
      id: "0",
      children: [
        { id: "1", folderType: "bookmarks-bar", syncing: false, children: [{ id: "10", title: "Lokaal", url: "https://l/" }] },
        { id: "2", folderType: "other", syncing: false, children: [] },
        { id: "5", folderType: "bookmarks-bar", syncing: true, children: [{ id: "11", title: "Account", url: "https://a/" }] },
        { id: "9", folderType: "managed", children: [{ id: "12", title: "Beheerd", url: "https://m/" }] },
      ],
    },
  ];
  const t = P.readTree(chromeTree);
  assert.deepEqual(Object.keys(t).sort(), ["andere", "balk"]);
  assert.deepEqual(titles(t.balk), ["Account"]); // nieuwe bladwijzers gaan naar het account
  // Oudere Chromium zonder folderType: vaste ids.
  const old = P.readTree([{ id: "0", children: [{ id: "1", children: [] }, { id: "2", children: [] }, { id: "3", children: [] }] }]);
  assert.deepEqual(Object.keys(old).sort(), ["andere", "balk", "mobiel"]);

  const ff = P.readTree([
    {
      id: "root________",
      children: [
        { id: "menu________", type: "folder", children: [{ id: "a", type: "separator", url: "data:" }, { id: "b", type: "bookmark", title: "X", url: "https://x/" }] },
        { id: "toolbar_____", type: "folder", children: [{ id: "c", type: "folder", title: "Map", children: [] }] },
        { id: "unfiled_____", type: "folder", children: [] },
        { id: "mobile______", type: "folder", children: [] },
      ],
    },
  ]);
  assert.deepEqual(ff.menu, [S, { t: "X", u: "https://x/" }]);
  assert.deepEqual(ff.balk, [D("Map")]);
});

test("drieweg: toevoegen en weghalen aan beide kanten", () => {
  const base = [L("A"), L("B"), D("Werk", L("C"))];
  const local = [L("A"), D("Werk", L("C"), L("Lokaal")), L("Nieuw")]; // B weg, Lokaal + Nieuw erbij
  const remote = [L("A"), L("B"), D("Werk"), L("Ver")]; // C weg in Werk, Ver erbij
  const m = P.mergeList(base, local, remote, chrome);
  // Nieuw komt na zijn buur in deze browser (Werk).
  assert.deepEqual(titles(m), ["A", "Werk/", "Nieuw", "Ver"]);
  assert.deepEqual(titles(m[1].c), ["Lokaal"]);
});

test("eerste keer (geen basis): alles van beide kanten, dubbele niet twee keer", () => {
  const m = P.mergeList(null, [L("A"), L("Enkel lokaal")], [L("A"), L("Enkel VaultX")], chrome);
  assert.deepEqual(titles(m), ["A", "Enkel lokaal", "Enkel VaultX"]);
});

test("volgorde: van deze browser als VaultX niets veranderde, anders die van VaultX", () => {
  const base = [L("A"), L("B"), L("C")];
  assert.deepEqual(titles(P.mergeList(base, [L("C"), L("A"), L("B")], base, chrome)), ["C", "A", "B"]);
  assert.deepEqual(titles(P.mergeList(base, base, [L("B"), L("C"), L("A")], chrome)), ["B", "C", "A"]);
  // Nieuw lokaal item komt na zijn buur van deze browser.
  assert.deepEqual(titles(P.mergeList(base, [L("A"), L("X"), L("B"), L("C")], [L("C"), L("B"), L("A")], chrome)), ["C", "B", "A", "X"]);
  assert.deepEqual(titles(P.mergeList(base, [L("X"), L("A"), L("B"), L("C")], [L("C"), L("B"), L("A")], chrome)), ["C", "B", "X", "A"]);
});

test("wat Chrome niet kan tonen (scheidingslijn, place:) blijft in VaultX staan", () => {
  const smart = L("Meest bezocht", "place:sort=8&maxResults=10");
  const remote = [L("A"), S, smart, L("B")];
  const base = remote;
  const local = [L("A"), L("B"), L("Nieuw")]; // zo ziet Chrome het
  const m = P.mergeList(base, local, remote, chrome);
  assert.deepEqual(titles(m), ["A", "|", "Meest bezocht", "B", "Nieuw"]);
  // Firefox ziet ze wel en kan ze weghalen.
  assert.deepEqual(titles(P.mergeList(base, [L("A"), L("B")], remote, firefox)), ["A", "B"]);
  assert.equal(firefox(L("Instellingen", "chrome://settings/")), false);
  assert.equal(firefox(L("Leeg", "about:blank")), true);
  assert.equal(P.supported("firefox", ["https://kapot/"])(L("K", "https://kapot/")), false);
});

test("hoofdmap die deze browser niet heeft (menu in Chrome) blijft zoals in VaultX", () => {
  const remote = { balk: [L("A")], menu: [L("M")] };
  const m = P.mergeTree(remote, { balk: [L("A"), L("B")], andere: [] }, remote, chrome);
  assert.deepEqual(titles(m.balk), ["A", "B"]);
  assert.deepEqual(titles(m.menu), ["M"]);
  assert.deepEqual(m.andere, []);
  assert.equal(P.countTree(m), 3);
});

/** Namaak van browser.bookmarks (enkel wat applyList gebruikt), met een teller per bewerking. */
function fakeBookmarks(rootChildren, { refuse = () => false } = {}) {
  let next = 100;
  const nodes = new Map();
  const ops = [];
  function add(parentId, n) {
    const id = String(next++);
    const node = { id, parentId, title: n.t || "", ...(n.u !== undefined ? { url: n.u } : {}), ...(n.s ? { type: "separator" } : {}), children: n.c || n.s || n.u !== undefined ? undefined : [] };
    if (n.c) node.children = [];
    nodes.set(id, node);
    for (const c of n.c || []) nodes.get(id).children.push(add(id, c));
    return id;
  }
  nodes.set("1", { id: "1", folderType: "bookmarks-bar", children: [] });
  for (const c of rootChildren) nodes.get("1").children.push(add("1", c));
  const view = (id) => {
    const n = nodes.get(id);
    return { id: n.id, title: n.title, ...(n.url !== undefined ? { url: n.url } : {}), ...(n.type ? { type: n.type } : {}) };
  };
  const detach = (id) => {
    const p = nodes.get(nodes.get(id).parentId);
    p.children.splice(p.children.indexOf(id), 1);
  };
  return {
    ops,
    nodes,
    async getChildren(id) {
      return nodes.get(id).children.map(view);
    },
    async create(d) {
      ops.push("create");
      if (refuse(d)) throw new Error("Invalid bookmark");
      const id = add(d.parentId, d.type === "separator" ? { s: 1 } : d.url !== undefined ? { t: d.title, u: d.url } : { t: d.title, c: [] });
      nodes.get(d.parentId).children.splice(d.index, 0, id);
      return view(id);
    },
    async move(id, d) {
      ops.push("move");
      detach(id);
      nodes.get(id).parentId = d.parentId;
      nodes.get(d.parentId).children.splice(d.index, 0, id);
    },
    async remove(id) {
      ops.push("remove");
      assert.ok(nodes.get(id).url !== undefined || nodes.get(id).type === "separator", "remove op een map");
      detach(id);
    },
    async removeTree(id) {
      ops.push("removeTree");
      detach(id);
    },
    tree() {
      const conv = (id) => {
        const n = nodes.get(id);
        return n.children ? { ...view(id), children: n.children.map(conv) } : view(id);
      };
      return [{ id: "0", children: [conv("1")] }];
    },
  };
}

test("toepassen: zo weinig mogelijk wijzigingen, bestaande bladwijzers blijven (zelfde id)", async () => {
  const fake = fakeBookmarks([L("A"), L("B"), D("Werk", L("C"), L("D")), L("Weg")]);
  const idOf = (t) => [...fake.nodes.values()].find((n) => n.title === t).id;
  const keepA = idOf("A");
  const keepWerk = idOf("Werk");
  const want = { balk: [D("Werk", L("D"), L("C"), L("E")), L("A"), L("B"), L("Nieuw")] };
  const failed = await P.applyTree(fake, fake.tree(), want, chrome);
  assert.deepEqual(failed, []);
  assert.deepEqual(P.readTree(fake.tree()), want);
  assert.equal(idOf("A"), keepA);
  assert.equal(idOf("Werk"), keepWerk);
  assert.deepEqual(fake.ops.sort(), ["create", "create", "move", "move", "remove"].sort());
  // Nog eens: niets meer te doen.
  fake.ops.length = 0;
  await P.applyTree(fake, fake.tree(), want, chrome);
  assert.deepEqual(fake.ops, []);
});

test("toepassen: wat de browser weigert, komt terug als 'failed' en de rest gaat door", async () => {
  const fake = fakeBookmarks([], { refuse: (d) => String(d.url || "").startsWith("javascript:") });
  const want = { balk: [L("Bookmarklet", "javascript:alert(1)"), L("A")] };
  const failed = await P.applyTree(fake, fake.tree(), want, chrome);
  assert.deepEqual(failed, ["javascript:alert(1)"]);
  assert.deepEqual(titles(P.readTree(fake.tree()).balk), ["A"]);
  // De volgende ronde verbergt ze voor deze browser, maar ze blijven bij het samenvoegen staan.
  const ok = P.supported("chromium", failed);
  const m = P.mergeTree(want, P.readTree(fake.tree()), want, ok);
  assert.deepEqual(m, want);
});

test("instellingen: per sleutel wint de laatste wijziging", () => {
  const local = { "set:autofill": { v: false, at: 20 }, "pref:https://a": { v: "id1", at: 5 }, "pref:https://b": { v: null, at: 30 } };
  const remote = { "set:autofill": { v: true, at: 10 }, "pref:https://a": { v: "id2", at: 6 }, "pref:https://b": { v: "id3", at: 25 }, "set:notices": { v: true, at: 1 } };
  assert.deepEqual(P.mergeSettings(local, remote), {
    "set:autofill": { v: false, at: 20 },
    "pref:https://a": { v: "id2", at: 6 },
    "pref:https://b": { v: null, at: 30 },
    "set:notices": { v: true, at: 1 },
  });
});

test("versleutelen: gzip + EncString met de user key, enkel met dezelfde sleutel te lezen", async () => {
  const key = globalThis.crypto.getRandomValues(new Uint8Array(64));
  const roots = { balk: Array.from({ length: 300 }, (_, i) => L(`Site ${i}`)) };
  const enc = await P.seal({ v: 1, roots }, key, bw);
  assert.match(enc, /^2\./);
  assert.ok(enc.length < JSON.stringify(roots).length / 3, "gecomprimeerd");
  assert.deepEqual((await P.unseal(enc, key, bw)).roots, roots);
  const other = globalThis.crypto.getRandomValues(new Uint8Array(64));
  await assert.rejects(P.unseal(enc, other, bw));
});
