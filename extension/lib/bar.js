// Bladwijzerbalk in Links (plugin links-bladwijzerbalk in VaultX): de bladwijzerbalk van de browser
// gelijk houden met een collectie in Links, in beide richtingen. Enkel de regels, zonder browser
// (extension/test/bar.test.js); bg/bar.js praat met VaultX en de bladwijzer-API.
//
// Zelfde boom als het VaultX-profiel (lib/profile.js): map { t, c }, bladwijzer { t, u }. Samenvoegen is
// ook hetzelfde (VXProfile.mergeList, drieweg met wat deze browser de vorige keer met VaultX afsprak).
// Het verschil: Links bewaart niet alles wat op een balk kan staan. Een bookmarklet (javascript:), een
// scheidingslijn of slimme map van Firefox (place:) of een map zonder naam blijft enkel in deze browser:
// VaultX ziet het niet en de extensie laat het op zijn plaats staan (lokaal).
(function (root) {
  "use strict";

  const P = root.VXProfile || (typeof require === "function" ? require("./profile.js") : null);

  // Zelfde grenzen als VaultX (backend/app/schemas/links.py: _check_url, BarNode).
  const SCHEMES = new Set(["http", "https", "ftp", "file", "mailto"]);
  const MAX_URL = 8192;
  const MAX_TITLE = 2000;
  const MAX_FOLDER = 255;

  /** Kan dit onderdeel in Links? (Een map: enkel de map zelf; haar inhoud wordt apart bekeken.) */
  function storable(n) {
    if (!n || n.s) return false;
    if (n.c) return typeof n.t === "string" && n.t.trim() !== "" && n.t === n.t.trim() && n.t.length <= MAX_FOLDER;
    if (typeof n.u !== "string" || n.u !== n.u.trim() || n.u.length > MAX_URL) return false;
    if (String(n.t || "").length > MAX_TITLE) return false;
    const i = n.u.indexOf(":");
    return i > 0 && SCHEMES.has(n.u.slice(0, i).toLowerCase());
  }

  /** Wat van deze lijst naar Links gaat (recursief, zonder wat enkel lokaal blijft). */
  function syncable(list) {
    return (list || []).filter(storable).map((n) => (n.c ? { t: n.t, c: syncable(n.c) } : { t: n.t || "", u: n.u }));
  }

  /**
   * Wat enkel lokaal blijft, terugzetten in het samengevoegde resultaat: na hetzelfde onderdeel als
   * ervoor in deze browser (of vooraan). Zo verdwijnt een bookmarklet niet van je balk omdat VaultX hem
   * niet kent.
   */
  function withLocal(merged, local) {
    const localKeyed = P.keyed(local || []);
    const byKey = new Map(localKeyed);
    const out = P.keyed(merged || []).map(([k, n]) => {
      const l = byKey.get(k);
      return [k, n.c && l && l.c ? { t: n.t, c: withLocal(n.c, l.c) } : n];
    });
    let pos = 0;
    for (const [k, n] of localKeyed) {
      if (storable(n)) {
        const idx = out.findIndex(([x]) => x === k);
        if (idx >= 0) pos = idx + 1;
        continue;
      }
      out.splice(pos, 0, [`lokaal\u0000${k}`, n]);
      pos++;
    }
    return out.map(([, n]) => n);
  }

  /**
   * Eén ronde samenvoegen. base = wat deze browser de vorige keer met VaultX afsprak (null = nog
   * nooit, of de collectie is nieuw: dan blijft alles van beide kanten). ok = wat deze browser kan
   * tonen (VXProfile.supported). Geeft { synced: wat naar VaultX gaat, desired: de balk in de browser }.
   */
  function merge(base, local, remote, ok) {
    const synced = P.mergeList(base || [], syncable(local), remote || [], ok);
    return { synced, desired: withLocal(synced, local) };
  }

  const api = { storable, syncable, withLocal, merge };
  root.VXBar = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
