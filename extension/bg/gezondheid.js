// VaultX Invuller: wachtwoordgezondheid bij het invullen en in het popupvenster (grote update 18/12,
// punt 3). Na het invullen van een login met een gelekt, zwak of hergebruikt wachtwoord toont de
// pagina rechtsonder een kleine melding met *Wachtwoord wijzigen*; die knop opent
// /.well-known/change-password van de site in een nieuw tabblad. In het popupvenster staat hetzelfde
// bij het item. Instelling healthWarnings (standaard aan).
//
// Gelekt komt van VaultX (enkel ids, na de controle in de webkluis; plugin wachtwoordgezondheid),
// zwak en hergebruikt rekent de extensie zelf uit (lib/health.js). De pagina ziet niets: de melding
// staat in een gesloten shadow root en bevat geen naam, gebruikersnaam of wachtwoord.
//
// Geladen na background.js, in dezelfde globale scope.

/* global VXHealth, ext, local, session, api, ApiError, handlers, POPUP_ONLY, settings, items, lockHooks,
   VXMatch, vaultRev, t */

const HEALTH_API = "/api/vaultx/password-health/leaks";
/** Dezelfde melding voor hetzelfde item hoogstens eens per dag (per browsersessie). */
const HEALTH_NOTICE_EVERY_MS = 24 * 3600 * 1000;
/** Na het invullen (en verzenden) de melding ook op de volgende pagina van dat tabblad tonen. */
const HEALTH_FOLLOW_MS = 30 * 1000;

let healthCache = null; // { rev, leaks, problems }: enkel in het geheugen

// ------------------------------------------------------------------ meldingen in de pagina
//
// Een melding rechtsonder met knoppen (content.js, showNotice), ook gebruikt door bg/phishing.js.
// Wat een knop doet, staat hier (per melding een id); de pagina stuurt enkel de naam van de knop.
const pageNotices = new Map(); // id -> { tabId, actions, at }
const NOTICE_TTL_MS = 10 * 60 * 1000;

async function showPageNotice(tabId, view, actions = {}) {
  const now = Date.now();
  for (const [id, n] of pageNotices) if (now - n.at > NOTICE_TTL_MS || n.tabId === tabId) pageNotices.delete(id);
  const id = crypto.randomUUID();
  pageNotices.set(id, { tabId, actions, at: now });
  try {
    await ext.tabs.sendMessage(tabId, { type: "vx-notice", id, close: t("Sluiten"), ...view }, { frameId: 0 });
    return true;
  } catch {
    pageNotices.delete(id);
    return false;
  }
}

async function noticeAction(msg, sender) {
  const n = pageNotices.get(String(msg.id || ""));
  if (!n || n.tabId !== sender.tab.id) return { ok: false };
  pageNotices.delete(String(msg.id));
  const fn = n.actions[String(msg.action || "")];
  if (typeof fn === "function") await fn(sender);
  return { ok: true };
}
const healthPending = new Map(); // tabId -> { itemId, origin, at }
lockHooks.push(() => {
  healthCache = null;
  healthPending.clear();
});

/** Na elke sync: welke items gelekt zijn (enkel ids). Plugin uit of oudere VaultX: geen. */
async function refreshLeaks() {
  const plugins = (await local.get("plugins")) || [];
  if (!plugins.includes("wachtwoordgezondheid")) {
    await local.set("leaks", []);
    healthCache = null;
    return;
  }
  try {
    const data = await api("GET", HEALTH_API);
    await local.set("leaks", Array.isArray(data?.items) ? data.items.filter((x) => typeof x === "string") : []);
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) await local.set("leaks", []);
  }
  healthCache = null;
}

/** { [itemId]: ["gelekt", "zwak", "hergebruikt"] } voor de ontgrendelde kluis, of null als ze dicht is. */
async function healthProblems() {
  const all = await items();
  if (!all) return null;
  const leaks = (await local.get("leaks")) || [];
  const rev = `${vaultRev(await local.get("vault"))}:${leaks.join(",")}`;
  if (healthCache && healthCache.rev === rev) return healthCache.problems;
  const problems = VXHealth.analyze(all, leaks);
  healthCache = { rev, problems };
  return problems;
}

/** Het adres om het wachtwoord te wijzigen: de site waar je bent, anders het eerste adres van het item. */
function changeUrlFor(item, pageUrl) {
  const fromPage = pageUrl ? VXHealth.changePasswordUrl(pageUrl) : null;
  if (fromPage) return fromPage;
  for (const u of item?.uris || []) {
    const url = VXHealth.changePasswordUrl(typeof u === "string" ? u : u?.uri);
    if (url) return url;
  }
  return null;
}

/** Popupvenster: problemen en het wijzig-adres van één item. */
async function itemHealth({ id }) {
  const problems = (await healthProblems()) || {};
  const all = (await items()) || [];
  const item = all.find((i) => i.id === id);
  return { problems: problems[id] || [], changeUrl: item ? changeUrlFor(item, null) : null };
}

function healthText(problems) {
  // Het ergste eerst: gelekt, dan hergebruikt, dan zwak.
  if (problems.includes("gelekt")) return t("Dit wachtwoord staat in een bekend datalek. Wijzig het.");
  if (problems.includes("hergebruikt")) return t("Dit wachtwoord gebruik je ook voor een andere login. Wijzig het.");
  return t("Dit wachtwoord is zwak. Wijzig het in een sterker wachtwoord.");
}

async function showHealthNotice(tabId, itemId) {
  const problems = ((await healthProblems()) || {})[itemId] || [];
  if (!problems.length) return false;
  return showPageNotice(tabId, {
    text: healthText(problems),
    buttons: [{ action: "change", label: t("Wachtwoord wijzigen"), primary: true }, { action: "later", label: t("Later") }],
  }, {
    change: (sender) => openChangePassword(sender),
    later: (sender) => healthPending.delete(sender.tab.id),
    close: (sender) => healthPending.delete(sender.tab.id),
  });
}

/** Na een invulling (background.js, fillAnswer): melden als het wachtwoord een probleem heeft. */
async function healthAfterFill(item, sender) {
  if (!item?.password || sender?.tab?.id == null) return;
  if ((await settings()).healthWarnings === false) return;
  const problems = ((await healthProblems()) || {})[item.id] || [];
  if (!problems.length) return;
  const shown = (await session.get("healthShown")) || {};
  if (Date.now() - (shown[item.id] || 0) < HEALTH_NOTICE_EVERY_MS) return;
  shown[item.id] = Date.now();
  await session.set("healthShown", shown);
  const origin = VXMatch.originOf(sender.tab.url || sender.url);
  healthPending.set(sender.tab.id, { itemId: item.id, origin, at: Date.now() });
  await showHealthNotice(sender.tab.id, item.id);
}

// Na het verzenden laadt de site een nieuwe pagina: de melding daar nog eens (één keer).
ext.tabs.onUpdated.addListener((tabId, info, tab) => {
  if (info.status !== "complete") return;
  const p = healthPending.get(tabId);
  if (!p) return;
  healthPending.delete(tabId);
  if (Date.now() - p.at > HEALTH_FOLLOW_MS || VXMatch.originOf(tab?.url || "") !== p.origin) return;
  showHealthNotice(tabId, p.itemId).catch(() => undefined);
});
ext.tabs.onRemoved.addListener((tabId) => healthPending.delete(tabId));

/**
 * De knop *Wachtwoord wijzigen* in de melding (enkel een echte klik): de wijzigpagina van de site
 * waar je bent (of van pageUrl), in een nieuw tabblad ernaast.
 */
async function openChangePassword(sender, pageUrl) {
  healthPending.delete(sender.tab.id);
  const url = VXHealth.changePasswordUrl(pageUrl || sender.tab.url || "");
  if (!url) return { ok: false };
  await ext.tabs.create({ url, index: (sender.tab.index ?? 0) + 1, openerTabId: sender.tab.id });
  return { ok: true };
}

Object.assign(handlers, {
  "vx-item-health": (m) => itemHealth(m),
  "vx-notice-action": (m, sender) => noticeAction(m, sender),
});
POPUP_ONLY.add("vx-item-health");
