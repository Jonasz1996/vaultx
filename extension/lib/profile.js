// VaultX-profiel: bladwijzers en instellingen van de browser syncen met VaultX (plugin
// vaultx-profiel). Dit bestand heeft geen browser-API's nodig, zodat de regels in Node te testen zijn
// (extension/test/profile.test.js); background.js geeft de bladwijzer-API mee.
//
// Vorm van de bladwijzers (zo staan ze, gecomprimeerd en versleuteld, in VaultX):
//   { balk: [...], andere: [...], mobiel: [...], menu: [...] }
//   map       { t: "titel", c: [...] }
//   bladwijzer { t: "titel", u: "https://..." }
//   scheiding  { s: 1 }                      (enkel Firefox kent scheidingslijnen)
// balk = bladwijzerbalk, andere = andere bladwijzers, mobiel = mobiele bladwijzers, menu = het
// bladwijzermenu van Firefox (Chrome heeft dat niet en laat het ongemoeid).
//
// Samenvoegen is drieweg: basis = wat deze browser de vorige keer met VaultX afsprak, lokaal = de
// browser nu, VaultX = de laatste versie op de server. Per map: een onderdeel blijft als beide
// kanten het hebben, of als één kant het toevoegde (niet in de basis). Wat één kant verwijderde en
// de andere niet aanraakte, verdwijnt. De volgorde komt van VaultX, behalve als VaultX in die map
// niets veranderde: dan wint de volgorde van deze browser.
(function (root) {
  "use strict";

  const ROOTS = ["balk", "andere", "mobiel", "menu"];
  const FIREFOX_ROOTS = { toolbar_____: "balk", unfiled_____: "andere", mobile______: "mobiel", menu________: "menu" };
  const CHROME_TYPES = { "bookmarks-bar": "balk", other: "andere", mobile: "mobiel" };
  const CHROME_IDS = { 1: "balk", 2: "andere", 3: "mobiel" };

  /** Soort van een hoofdmap van de browser, of null (bv. beheerde bladwijzers van een policy). */
  function rootKind(node) {
    if (FIREFOX_ROOTS[node.id]) return FIREFOX_ROOTS[node.id];
    if (node.folderType !== undefined) return CHROME_TYPES[node.folderType] || null;
    return CHROME_IDS[node.id] || null;
  }

  /**
   * De hoofdmappen van de browser: { balk: node, ... }. Chrome kan sinds 2025 per soort twee mappen
   * hebben (in je Google-account en enkel op dit toestel); dan de map waar nieuwe bladwijzers
   * terechtkomen (syncing = true).
   */
  function pickRoots(tree) {
    const top = (tree && tree[0] && tree[0].children) || [];
    const out = {};
    for (const node of top) {
      const kind = rootKind(node);
      if (!kind) continue;
      if (!out[kind] || (node.syncing === true && out[kind].syncing !== true)) out[kind] = node;
    }
    return out;
  }

  function fromBrowser(node) {
    if (node.type === "separator") return { s: 1 };
    if (node.url !== undefined && node.type !== "folder") return { t: node.title || "", u: node.url };
    return { t: node.title || "", c: (node.children || []).map(fromBrowser) };
  }

  /** De bladwijzers van de browser in de vorm hierboven (enkel de hoofdmappen die er zijn). */
  function readTree(tree) {
    const roots = pickRoots(tree);
    const out = {};
    for (const kind of ROOTS) if (roots[kind]) out[kind] = (roots[kind].children || []).map(fromBrowser);
    return out;
  }

  function keyOf(n) {
    if (n.s) return "s";
    if (n.c) return `d\u0000${n.t}`;
    return `l\u0000${n.t}\u0000${n.u}`;
  }

  /** [[sleutel, node]] met een volgnummer, zodat twee gelijke bladwijzers in een map elk meetellen. */
  function keyed(list) {
    const seen = new Map();
    return (list || []).map((n) => {
      const k = keyOf(n);
      const i = seen.get(k) || 0;
      seen.set(k, i + 1);
      return [`${k}\u0000${i}`, n];
    });
  }

  const sameKeys = (a, b) => a.length === b.length && a.every(([k], i) => k === b[i][0]);

  /**
   * Eén map drieweg samenvoegen. ``ok(node)`` zegt of deze browser het onderdeel kan tonen; wat hij
   * niet kan tonen (een scheidingslijn in Chrome, een place:-adres), neemt hij over van VaultX.
   */
  function mergeList(base, local, remote, ok) {
    const kb = keyed(base);
    const kl = keyed(local);
    const kr = keyed(remote);
    const B = new Map(kb);
    const L = new Map(kl);
    const R = new Map(kr);
    for (const [k, n] of kr) if (!L.has(k) && !ok(n)) L.set(k, n);
    const present = (k) => (L.has(k) && R.has(k)) || (L.has(k) && !B.has(k)) || (R.has(k) && !B.has(k));
    const take = (k) => {
      const l = L.get(k);
      const r = R.get(k);
      const n = r || l;
      if (!n.c) return n;
      const b = B.get(k);
      return { t: n.t, c: mergeList((b && b.c) || [], (l || r).c || [], (r || l).c || [], ok) };
    };
    // VaultX veranderde in deze map niets (zelfde onderdelen in dezelfde volgorde als de basis):
    // dan geldt de volgorde van deze browser.
    const localFirst = sameKeys(kr, kb);
    const primary = localFirst ? kl : kr;
    const secondary = localFirst ? kr : kl;
    const out = [];
    const at = (k) => out.findIndex(([x]) => x === k);
    for (const [k] of primary) if (present(k) && at(k) < 0) out.push([k, take(k)]);
    for (let i = 0; i < secondary.length; i++) {
      const k = secondary[i][0];
      if (at(k) >= 0 || !present(k)) continue;
      let pos = -1;
      for (let j = i - 1; j >= 0 && pos < 0; j--) {
        const idx = at(secondary[j][0]);
        if (idx >= 0) pos = idx + 1;
      }
      for (let j = i + 1; j < secondary.length && pos < 0; j++) {
        const idx = at(secondary[j][0]);
        if (idx >= 0) pos = idx;
      }
      out.splice(pos < 0 ? out.length : pos, 0, [k, take(k)]);
    }
    return out.map(([, n]) => n);
  }

  /** Alle hoofdmappen samenvoegen; een hoofdmap die deze browser niet heeft, blijft zoals in VaultX. */
  function mergeTree(base, local, remote, ok) {
    const out = {};
    for (const kind of ROOTS) {
      const r = (remote && remote[kind]) || [];
      const b = (base && base[kind]) || [];
      const l = local && local[kind] !== undefined ? local[kind] : r;
      const merged = mergeList(b, l, r, ok);
      if (merged.length || (local && local[kind] !== undefined) || (remote && remote[kind] !== undefined)) out[kind] = merged;
    }
    return out;
  }

  /** Wat deze browser kan tonen (filter per browser, zie supported). */
  function visible(list, ok) {
    return (list || []).filter(ok).map((n) => (n.c ? { t: n.t, c: visible(n.c, ok) } : n));
  }

  function countLinks(list) {
    let n = 0;
    for (const x of list || []) n += x.c ? countLinks(x.c) : x.u !== undefined ? 1 : 0;
    return n;
  }

  function countTree(tree) {
    let n = 0;
    for (const kind of ROOTS) n += countLinks(tree && tree[kind]);
    return n;
  }

  /**
   * Wat een browser kan aanmaken. Chrome kent geen scheidingslijnen en geen place:-adressen
   * (slimme mappen van Firefox); Firefox weigert interne adressen van andere browsers en
   * javascript:/data:/file:. ``failed`` = adressen die het aanmaken eerder weigerde.
   */
  function supported(browser, failed) {
    const bad = new Set(failed || []);
    const firefoxBad = /^(chrome|chrome-extension|edge|brave|opera|vivaldi|javascript|data|file):/i;
    return (n) => {
      if (n.c) return true;
      if (n.s) return browser === "firefox";
      if (bad.has(n.u)) return false;
      if (browser === "firefox") return !firefoxBad.test(n.u) && !(/^about:/i.test(n.u) && n.u !== "about:blank");
      return !/^place:/i.test(n.u);
    };
  }

  /**
   * De bladwijzers van één map in de browser gelijkzetten met ``desired`` (enkel wat ok is), met zo
   * weinig mogelijk wijzigingen: wat al klopt, blijft staan (ook de favicons); daarna verplaatsen,
   * aanmaken en verwijderen. ``api`` = browser.bookmarks (of een namaak in de tests).
   * Geeft de adressen terug die de browser weigerde aan te maken.
   */
  async function applyList(api, parentId, desired, ok, failed = []) {
    const want = keyed((desired || []).filter(ok));
    const children = await api.getChildren(parentId);
    const have = keyed(children.map((c) => fromBrowser({ ...c, children: [] })));
    const ids = new Map();
    have.forEach(([k], i) => ids.set(k, children[i]));
    const keep = new Set(want.map(([k]) => k));
    for (const [k] of have) {
      if (keep.has(k)) continue;
      const node = ids.get(k);
      const folder = node.type ? node.type === "folder" : node.url === undefined;
      if (folder) await api.removeTree(node.id);
      else await api.remove(node.id);
    }
    const order = have.filter(([k]) => keep.has(k)).map(([k]) => ids.get(k).id);
    let index = 0;
    for (const [k, n] of want) {
      const existing = ids.get(k);
      let id;
      if (existing) {
        id = existing.id;
        const cur = order.indexOf(id);
        if (cur !== index) {
          await api.move(id, { parentId, index });
          order.splice(cur, 1);
          order.splice(index, 0, id);
        }
      } else {
        const details = n.s
          ? { parentId, index, type: "separator" }
          : n.c
            ? { parentId, index, title: n.t }
            : { parentId, index, title: n.t, url: n.u };
        try {
          id = (await api.create(details)).id;
        } catch {
          if (n.u !== undefined) failed.push(n.u);
          continue;
        }
        order.splice(index, 0, id);
      }
      index++;
      if (n.c) await applyList(api, id, n.c, ok, failed);
    }
    return failed;
  }

  /**
   * De hele boom toepassen op de hoofdmappen die de browser heeft. ``skip``: hoofdmappen die iets
   * anders synct (de balk met de plugin links-bladwijzerbalk, bg/bar.js).
   */
  async function applyTree(api, tree, desired, ok, skip = []) {
    const roots = pickRoots(tree);
    const failed = [];
    for (const kind of ROOTS) if (roots[kind] && !skip.includes(kind)) await applyList(api, roots[kind].id, desired[kind] || [], ok, failed);
    return failed;
  }

  /**
   * Instellingen samenvoegen: per sleutel wint de laatste wijziging ({ v, at }). v = null betekent
   * verwijderd (bv. een vergeten keuze voor een site).
   */
  function mergeSettings(local, remote) {
    const out = { ...(remote || {}) };
    for (const [k, e] of Object.entries(local || {})) {
      if (!out[k] || (e && e.at > out[k].at)) out[k] = e;
    }
    return out;
  }

  async function pipe(bytes, stream) {
    const s = new Blob([bytes]).stream().pipeThrough(stream);
    return new Uint8Array(await new Response(s).arrayBuffer());
  }

  /** JSON -> gzip -> EncString met de user key (de server ziet enkel de blob). */
  async function seal(obj, key, bw) {
    const raw = new TextEncoder().encode(JSON.stringify(obj));
    return bw.encryptBytes(await pipe(raw, new CompressionStream("gzip")), key);
  }

  async function unseal(enc, key, bw) {
    const gz = await bw.decryptBytes(enc, key);
    return JSON.parse(new TextDecoder().decode(await pipe(gz, new DecompressionStream("gzip"))));
  }

  const api = {
    ROOTS,
    rootKind,
    pickRoots,
    readTree,
    keyed,
    mergeList,
    mergeTree,
    visible,
    countLinks,
    countTree,
    supported,
    applyList,
    applyTree,
    mergeSettings,
    seal,
    unseal,
  };
  root.VXProfile = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
