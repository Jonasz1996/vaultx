// VaultX Invuller: de bladwijzerbalk van de browser als collectie in Links (plugin links-bladwijzerbalk
// in VaultX), in beide richtingen. Per browser aan te zetten in het popupvenster (instelling barSync).
//
// Elke ronde: de balk ophalen uit VaultX (GET /api/vaultx/links/bar, met een revisie), drieweg
// samenvoegen met wat deze browser de vorige keer afsprak (lib/bar.js), het resultaat op de balk zetten
// en, als er iets veranderde, terugschrijven met die revisie. Veranderde de balk in Links intussen (ook
// in de webinterface), dan geeft VaultX 409 en begint de ronde opnieuw. Een halve minuut na elke
// wijziging aan je bladwijzers en bij elke synchronisatie (om de 5 minuten).
//
// Anders dan het VaultX-profiel is dit niet end-to-end versleuteld: Links kan de adressen lezen (dat is
// de bedoeling: archiveren, zoeken, tags). Staan beide aan, dan synct het profiel de balk niet meer.
//
// Geladen na background.js, in dezelfde globale scope.

/* global VXBar, VXProfile, ext, local, api, ApiError, handlers, POPUP_ONLY, t, settings, browserFamily,
   bookmarksSupported, PROFILE_HOLD_MIN, PROFILE_HOLD_SHARE, applyingBookmarks:writable, bookmarkEdits */

const BAR_API = "/api/vaultx/links/bar";
let barRunning = null;

function scheduleBar(minutes = 0.5) {
  ext.alarms.create("bar", { delayInMinutes: minutes });
}

async function barEnabledInVaultX() {
  const on = (await local.get("plugins")) || [];
  return on.includes("links") && on.includes("links-bladwijzerbalk");
}

async function barStatus() {
  const cfg = await settings();
  const st = (await local.get("bar")) || {};
  let count = 0;
  if (ext.bookmarks) count = VXProfile.countLinks(VXProfile.readTree(await ext.bookmarks.getTree()).balk);
  return {
    on: cfg.barSync === true,
    locked: cfg.locked.includes("barSync"),
    available: Boolean(ext.bookmarks) || (await bookmarksSupported()),
    bookmarksAllowed: Boolean(ext.bookmarks),
    pluginOn: await barEnabledInVaultX(),
    collectionId: st.collectionId || null,
    name: st.name || null,
    syncedAt: st.syncedAt || null,
    error: st.error || null,
    errorCode: st.errorCode || null,
    hold: st.hold || null,
    bookmarks: count,
    localOnly: st.localOnly || 0,
  };
}

/**
 * Eén ronde, hoogstens drie keer bij 409. opts.confirm: een grote verwijdering toch doorvoeren.
 * opts.fromVaultX: de basis vergeten (wat in Links staat, komt terug op de balk).
 */
async function barSync(opts = {}) {
  if (barRunning) return barRunning;
  barRunning = (async () => {
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        return await barRound(opts);
      } catch (e) {
        if (e.status !== 409) throw e; // de balk in Links veranderde net: opnieuw samenvoegen
      }
    }
    throw new Error(t("Bladwijzerbalk: te veel gelijktijdige wijzigingen, probeer zo opnieuw"));
  })();
  try {
    return await barRunning;
  } catch (e) {
    const st = (await local.get("bar")) || {};
    await local.set("bar", { ...st, error: e.message || String(e), errorCode: e.code || null });
    throw e;
  } finally {
    barRunning = null;
  }
}

function countLocalOnly(list) {
  let n = 0;
  for (const x of list || []) {
    if (!VXBar.storable(x)) n += x.s ? 0 : 1;
    else if (x.c) n += countLocalOnly(x.c);
  }
  return n;
}

async function barRound(opts) {
  const cfg = await settings();
  if (!cfg.barSync || !ext.bookmarks) return barStatus();
  const st = { ...((await local.get("bar")) || {}) };
  let remote;
  try {
    remote = await api("GET", BAR_API);
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) {
      await local.set("bar", { ...st, error: t("De bladwijzerbalk in Links staat uit in VaultX (Instellingen > Plugins)."), errorCode: "plugin-off" });
      return barStatus();
    }
    throw e;
  }
  const edits = bookmarkEdits;
  const tree = await ext.bookmarks.getTree();
  const balk = VXProfile.pickRoots(tree).balk;
  if (!balk) throw new Error(t("Deze browser heeft geen bladwijzerbalk."));
  const localList = VXProfile.readTree(tree).balk || [];
  const ok = VXProfile.supported(browserFamily(), st.failed);
  // Een andere collectie dan vorige keer (eerste keer, of verwijderd in Links): niets weghalen, alles
  // van beide kanten samen.
  const same = st.collectionId && remote.collection_id && st.collectionId === remote.collection_id;
  const base = opts.fromVaultX || !same ? null : st.base || null;
  const { synced, desired } = VXBar.merge(base, localList, remote.tree || [], ok);
  const before = VXProfile.countLinks(remote.tree);
  const after = VXProfile.countLinks(synced);
  if (remote.collection_id && !opts.confirm && before - after >= PROFILE_HOLD_MIN && after < before * PROFILE_HOLD_SHARE) {
    await local.set("bar", { ...st, hold: { removed: before - after, total: before }, error: null });
    return barStatus();
  }
  const show = (list) => JSON.stringify(VXProfile.visible(list, ok));
  if (show(localList) !== show(desired)) {
    if (bookmarkEdits !== edits) return barRound(opts); // je wijzigde net iets: opnieuw lezen
    applyingBookmarks = true;
    try {
      const failed = await VXProfile.applyList(ext.bookmarks, balk.id, desired, ok);
      if (failed.length) st.failed = [...new Set([...(st.failed || []), ...failed])].slice(-500);
    } finally {
      applyingBookmarks = false;
    }
  }
  let res = remote;
  if (!remote.collection_id || JSON.stringify(synced) !== JSON.stringify(remote.tree || [])) {
    res = await api("PUT", BAR_API, { base_revision: remote.revision, tree: synced });
  }
  await local.set("bar", {
    ...st,
    collectionId: res.collection_id,
    name: res.name,
    base: res.tree || [],
    localOnly: countLocalOnly(localList),
    hold: null,
    error: null,
    errorCode: null,
    syncedAt: Date.now(),
  });
  return barStatus();
}

Object.assign(handlers, {
  "vx-bar": () => barStatus(),
  "vx-bar-sync": (m) => barSync({ confirm: m.confirm === true, fromVaultX: m.fromVaultX === true }),
});
for (const type of ["vx-bar", "vx-bar-sync"]) POPUP_ONLY.add(type);
