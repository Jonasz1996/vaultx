// VaultX Invuller: alles rond de open pagina, zoals in de Bitwarden-extensie:
//   - login opslaan of bijwerken na een login die je zelf typte (badge + kaart op het tabblad Tab,
//     en na een geslaagde login de vraag "Opslaan in VaultX?" in de pagina zelf)
//   - het aantal passende logins op het icoon van de extensie
//   - kaarten en identiteiten invullen in een formulier (afrekenen, adres)
//   - het contextmenu (rechtermuisknop) en de sneltoetsen; "Bewaren in Links" staat in bg/links.js
//
// Geladen na background.js en bg/kluis.js, in dezelfde globale scope.
//
// Zelfde regels als het automatisch invullen: enkel in het hoofdframe of frames van dezelfde
// origin (nooit in een vreemd iframe), en een item met "master password opnieuw vragen" enkel na
// het master password in het popupvenster.

/* global VXMatch, VXSave, VXTotp, VXVault, VXI18n, t, nl, ext, local, session, settings, items, candidatesFor,
   preferredFor, frameIsTrusted, serverUrl, fillTab, lock, unlockWithAuthentik, handlers, POPUP_ONLY, lockHooks,
   changeHooks, withKey, vaultData, findRaw, orgKeysFor, checkReprompt, saveItem, copyFromBackground,
   generateWithSaved, touch, browserName, ApiError, addLinkMenus, saveFromMenu, phishCheck */

const PROPOSAL_TTL_MS = 10 * 60_000;
const USERNAME_TTL_MS = 10 * 60_000;
const MENU_MAX = 25;
const BADGE_COUNT_COLOR = "#2f5bea";
const BADGE_PROPOSAL_COLOR = "#c2410c";
const BADGE_UPDATE_COLOR = "#b45309";
const action = () => ext.action || ext.browserAction;
const menus = () => ext.contextMenus || ext.menus;

// ------------------------------------------------------------------ login opslaan of bijwerken

const lastUsername = new Map(); // tabId -> { origin, username, at } (stap 1 van een login in twee stappen)
const lastSubmit = new Map(); // tabId -> { sig, at } (één verzending, ook als meerdere events komen)
// tabId -> lopende onSubmitted. De volgende pagina kan sneller vragen of er iets op te slaan is dan
// de achtergrond het voorstel bewaarde: die vraag wacht erop.
const submitting = new Map();

async function allProposals() {
  return (await session.get("proposals")) || {};
}

async function proposalFor(tabId) {
  const p = (await allProposals())[tabId];
  return p && Date.now() - p.at < PROPOSAL_TTL_MS ? p : null;
}

async function setProposal(tabId, p) {
  const all = await allProposals();
  for (const [k, v] of Object.entries(all)) if (!v || Date.now() - v.at >= PROPOSAL_TTL_MS) delete all[k];
  if (p) all[tabId] = p;
  else delete all[tabId];
  await session.set("proposals", all);
}

async function neverDomains() {
  const list = await local.get("neverDomains");
  return Array.isArray(list) ? list : [];
}

/**
 * De content script meldt een verstuurde login (enkel wat in de velden stond). Past er geen
 * item, of een item met een ander wachtwoord: een voorstel voor dit tabblad (badge, kaart op Tab).
 */
async function onSubmitted(msg, sender) {
  if (!(await frameIsTrusted(sender))) return { ok: false };
  const url = String(sender.url || "");
  const origin = VXMatch.originOf(url);
  if (!origin || !/^https?:/i.test(url)) return { ok: false };
  const tabId = sender.tab.id;
  const username = String(msg.username || "").trim().slice(0, 512);
  if (msg.stage === "username") {
    if (username) lastUsername.set(tabId, { origin, username, at: Date.now() });
    return { ok: true };
  }
  const password = String(msg.password || "").slice(0, 2048);
  const newPassword = String(msg.newPassword || "").slice(0, 2048);
  if (!password && !newPassword) return { ok: false };
  // Een kluiswachtwoord op een andere site (bg/phishing.js): waarschuwen, los van opslaan.
  if (password && typeof phishCheck === "function") phishCheck(password, sender);
  // Eén verzending kan als submit, Enter en klik binnenkomen: maar één keer bekijken.
  const sig = `${origin}|${username}|${password}|${newPassword}`;
  const prev = lastSubmit.get(tabId);
  if (prev && prev.sig === sig && Date.now() - prev.at < 5000) return { ok: true };
  lastSubmit.set(tabId, { sig, at: Date.now() });

  const s = await settings();
  if (!s.askAdd && !s.askUpdate) return { ok: false };
  const page = new URL(url);
  if (VXSave.isNever(await neverDomains(), page.hostname)) return { ok: false };
  // Je master password op VaultX zelf hoort niet in de kluis.
  const server = await serverUrl().catch(() => null);
  if (server && new URL(server).origin === page.origin) return { ok: false };
  const all = await items();
  if (!all) return { ok: false }; // vergrendeld: niets voorstellen
  const { candidates, ldap } = await candidatesFor(all, url, "password");
  if (ldap) return { ok: false }; // ESSO vult "wachtwoord;code" in, dat is geen nieuw wachtwoord

  let user = username;
  if (!user) {
    const lu = lastUsername.get(tabId);
    if (lu && lu.origin === origin && Date.now() - lu.at < USERNAME_TTL_MS) user = lu.username;
  }
  const vault = await local.get("vault");
  const raws = new Map((vault?.ciphers || []).map((c) => [c.id, c]));
  const list = candidates.map((i) => {
    const raw = raws.get(i.id);
    return { ...i, editable: Boolean(raw) && raw.edit !== false && raw.viewPassword !== false };
  });
  const p = VXSave.propose(list, { username: user, password, newPassword }, s);
  if (!p) {
    await setProposal(tabId, null);
    updateBadge(tabId);
    return { ok: true };
  }
  const target = p.itemId ? list.find((i) => i.id === p.itemId) : null;
  await setProposal(tabId, {
    id: crypto.randomUUID(),
    kind: p.kind,
    itemId: p.itemId || null,
    itemName: target ? target.name : null,
    origin: page.origin,
    host: page.host,
    hostname: page.hostname,
    username: user || (target ? target.username : ""),
    password: newPassword || password,
    at: Date.now(),
  });
  updateBadge(tabId);
  return { ok: true, proposal: true };
}

/** onSubmitted, en onthouden dat die loopt (zie submitting). */
function trackSubmitted(msg, sender) {
  const job = onSubmitted(msg, sender);
  const tabId = sender.tab?.id;
  if (tabId != null) {
    const jobs = submitting.get(tabId) || new Set();
    const done = job.catch(() => undefined);
    jobs.add(done);
    submitting.set(tabId, jobs);
    done.then(() => {
      jobs.delete(done);
      if (!jobs.size && submitting.get(tabId) === jobs) submitting.delete(tabId);
    });
  }
  return job;
}

async function submitted(tabId) {
  await Promise.all([...(submitting.get(tabId) || [])]);
}

/** Voor het popupvenster: het voorstel zonder het wachtwoord. */
async function proposalView({ tabId }) {
  const p = await proposalFor(tabId);
  if (!p) return null;
  return { kind: p.kind, itemId: p.itemId, itemName: p.itemName, host: p.host, username: p.username };
}

async function clearProposal(tabId) {
  await setProposal(tabId, null);
  updateBadge(tabId);
  // Ook beantwoord in het popupvenster: de vraag in de pagina gaat weg.
  ext.tabs.sendMessage(tabId, { type: "vx-save-prompt-close" }, { frameId: 0 }).catch(() => undefined);
}

/** "Opslaan" of "Bijwerken" op de kaart. Een item met "opnieuw vragen" wil het master password. */
async function acceptProposal({ tabId, password }) {
  const p = await proposalFor(tabId);
  if (!p) throw new Error(t("Dit voorstel is verlopen"));
  if (p.kind === "add") {
    const res = await saveItem({
      item: { type: 1, name: p.hostname, login: { username: p.username, password: p.password, uris: [{ uri: p.origin, match: null }] } },
    });
    await clearProposal(tabId);
    return { id: res.id, kind: "add" };
  }
  const result = await withKey(async (key) => {
    const vault = await vaultData();
    const raw = findRaw(vault, p.itemId);
    if (!(await checkReprompt(raw, password))) return { needPassword: true };
    const keys = await orgKeysFor(vault, key);
    const view = await VXVault.decryptCipher(raw, key, keys);
    return { view };
  });
  if (result.needPassword) return { needPassword: true };
  const view = result.view;
  view.login.password = p.password;
  if (!view.login.username && p.username) view.login.username = p.username;
  const res = await saveItem({ item: view, collectionIds: view.collectionIds });
  await clearProposal(tabId);
  return { id: res.id, kind: "update" };
}

/** "Bewerken": de gegevens naar het formulier in het venster (het voorstel zelf is dan klaar). */
async function proposalDraft({ tabId }) {
  const p = await proposalFor(tabId);
  if (!p) throw new Error(t("Dit voorstel is verlopen"));
  await clearProposal(tabId);
  return { name: p.hostname, uri: p.origin, username: p.username, password: p.password };
}

async function neverForSite({ tabId }) {
  const p = await proposalFor(tabId);
  if (p) {
    const list = await neverDomains();
    if (!VXSave.isNever(list, p.hostname)) await local.set("neverDomains", [...list, p.hostname].slice(-500));
  }
  await clearProposal(tabId);
  return { ok: true };
}

// ------------------------------------------------------------------ de vraag in de pagina

/** Het hoofdframe van een pagina van de site zelf (nooit een iframe of een vreemde pagina). */
async function topFrame(sender) {
  return sender.frameId === 0 && sender.tab?.id != null && (await frameIsTrusted(sender));
}

/**
 * Een pagina is geladen (het hoofdframe vraagt het): is er net ingelogd met iets dat nog niet in de
 * kluis staat, dan de vraag "Opslaan in VaultX?". msg.login: het loginformulier staat er (weer),
 * msg.otp: een veld voor een tweestapscode. Staat het formulier van dezelfde site er weer, dan
 * lukte de login niet: geen vraag in de pagina voor dit voorstel (de kaart op Tab blijft).
 */
async function savePromptGet(msg, sender) {
  if (!(await topFrame(sender))) return null;
  const tabId = sender.tab.id;
  await submitted(tabId);
  const p = await proposalFor(tabId);
  if (!p) return null;
  const origin = VXMatch.originOf(sender.url);
  const page = { origin, login: msg.login === true, otp: msg.otp === true };
  const state = VXSave.promptState(p, page, Date.now(), await settings());
  if (state === "failed") {
    const now = await proposalFor(tabId);
    if (now && now.at === p.at) await setProposal(tabId, { ...now, quiet: true });
    return null;
  }
  if (state !== "show") return null;
  return { view: VXSave.promptView(p, origin), lang: VXI18n.getLang() };
}

/**
 * Een app zonder nieuwe pagina (SPA): na het versturen verdween het loginformulier, zonder een
 * nieuw formulier of een veld voor een code. Dan de vraag in het hoofdframe.
 */
async function loginDone(msg, sender) {
  if (!(await frameIsTrusted(sender))) return { ok: false };
  const tabId = sender.tab.id;
  await submitted(tabId);
  const p = await proposalFor(tabId);
  const origin = VXMatch.originOf(sender.url);
  if (!p || origin !== p.origin) return { ok: false };
  const page = { origin, login: false, otp: false };
  if (VXSave.promptState(p, page, Date.now(), await settings()) !== "show") return { ok: false };
  try {
    await ext.tabs.sendMessage(
      tabId,
      { type: "vx-save-prompt", view: VXSave.promptView(p, origin), lang: VXI18n.getLang() },
      { frameId: 0 },
    );
  } catch {
    return { ok: false }; // geen content script in het hoofdframe
  }
  return { ok: true };
}

/**
 * Het antwoord op de vraag in de pagina: save (Opslaan/Bijwerken), later (Niet nu, ×) of never
 * (Nooit voor deze site). Enkel voor het voorstel dat getoond werd (id).
 */
async function savePromptAnswer(msg, sender) {
  if (!(await topFrame(sender))) return { gone: true };
  const tabId = sender.tab.id;
  const p = await proposalFor(tabId);
  if (!p || String(p.id || p.at) !== String(msg.id || "")) return { gone: true };
  if (msg.choice === "save") {
    // Een item met "master password opnieuw vragen": dat kan enkel in het popupvenster.
    const res = await acceptProposal({ tabId });
    if (res.needPassword) return { needPopup: true };
    return { saved: res.kind };
  }
  if (msg.choice === "never") await neverForSite({ tabId });
  else await clearProposal(tabId);
  return { ok: true };
}

async function setNeverDomains({ domains }) {
  const clean = (Array.isArray(domains) ? domains : [])
    .map((d) => String(d || "").trim().toLowerCase().replace(/^https?:\/\//, "").replace(/[/:].*$/, ""))
    .filter((d) => /^[a-z0-9.-]+$/.test(d));
  await local.set("neverDomains", [...new Set(clean)].slice(-500));
  return { domains: await neverDomains() };
}

// ------------------------------------------------------------------ badge

// Per tabblad een volgnummer: een oudere berekening (bv. van tabs.onUpdated, nog zonder het
// voorstel) mag de badge van een nieuwere niet overschrijven.
const badgeRounds = new Map();

/** Op het icoon: "+" bij een voorstel, anders het aantal passende logins (Instellingen). */
async function updateBadge(tabId) {
  const a = action();
  if (!a?.setBadgeText || tabId == null || tabId < 0) return;
  const round = (badgeRounds.get(tabId) || 0) + 1;
  badgeRounds.set(tabId, round);
  try {
    let text = "";
    let color = BADGE_COUNT_COLOR;
    if (await proposalFor(tabId)) {
      text = "+";
      color = BADGE_PROPOSAL_COLOR;
    } else if ((await settings()).badgeCount) {
      const tab = await ext.tabs.get(tabId);
      if (tab?.url && /^https?:/i.test(tab.url)) {
        const all = await items();
        if (all) {
          const { candidates } = await candidatesFor(all, tab.url, "password");
          if (candidates.length) text = candidates.length > 9 ? "9+" : String(candidates.length);
        }
      }
    }
    // Niets anders te melden en een nieuwere versie op VaultX: "↑" (client-apps 14/12, punt 1).
    if (!text && (await updateAvailable())) {
      text = "↑";
      color = BADGE_UPDATE_COLOR;
    }
    if (badgeRounds.get(tabId) !== round) return;
    await a.setBadgeText({ tabId, text });
    if (text) await a.setBadgeBackgroundColor({ tabId, color });
  } catch {
    /* tabblad intussen dicht */
  }
}

async function refreshActiveBadges() {
  const tabs = await ext.tabs.query({ active: true }).catch(() => []);
  for (const tab of tabs) await updateBadge(tab.id);
}

// ------------------------------------------------------------------ kaarten en identiteiten invullen

/** Het hoofdframe en frames van dezelfde origin (tot bovenaan), nooit een vreemd iframe. */
async function sameOriginFrames(tabId) {
  const tab = await ext.tabs.get(tabId);
  const top = VXMatch.originOf(tab?.url);
  if (!top) return [];
  if (!ext.webNavigation?.getAllFrames) return [0];
  const frames = (await ext.webNavigation.getAllFrames({ tabId })) || [];
  const byId = new Map(frames.map((f) => [f.frameId, f]));
  const ok = [];
  for (const f of frames) {
    let cur = f;
    let good = true;
    for (let guard = 0; cur && guard < 50; guard++) {
      if (VXMatch.originOf(cur.url) !== top) {
        good = false;
        break;
      }
      if (cur.frameId === 0) break;
      cur = byId.get(cur.parentFrameId);
    }
    if (good && cur) ok.push(f.frameId);
  }
  return ok;
}

/** Een kaart of identiteit in de formulieren van het tabblad (popupvenster, contextmenu). */
async function fillForm({ tabId, itemId, password }) {
  const filled = await withKey(async (key) => {
    const vault = await vaultData();
    const raw = findRaw(vault, itemId);
    if (raw.type !== 3 && raw.type !== 4) throw new Error(t("Enkel kaarten en identiteiten vul je zo in"));
    if (!(await checkReprompt(raw, password))) return null;
    const keys = await orgKeysFor(vault, key);
    const item = await VXVault.decryptCipher(raw, key, keys);
    const kind = item.type === 3 ? "card" : "identity";
    const values = { ...(kind === "card" ? item.card : item.identity) };
    let count = 0;
    for (const frameId of await sameOriginFrames(tabId)) {
      try {
        const r = await ext.tabs.sendMessage(tabId, { type: "vx-fill-fields", kind, values }, { frameId });
        count += Number(r?.filled) || 0;
      } catch {
        /* frame zonder content script */
      }
    }
    return count;
  });
  if (filled === null) return { needPassword: true };
  touch().catch(() => undefined);
  return { filled };
}

// ------------------------------------------------------------------ eigen venster openen

/** Het popupvenster in een eigen venster (contextmenu en sneltoetsen kunnen geen popup openen). */
async function openPopout(params = {}) {
  const q = new URLSearchParams({ popout: "1", ...params });
  await ext.windows.create({ url: ext.runtime.getURL(`popup.html?${q}`), type: "popup", width: 420, height: 640 });
}

// ------------------------------------------------------------------ contextmenu

let menuTimer = null;
let menuChain = Promise.resolve();

function scheduleMenus() {
  clearTimeout(menuTimer);
  menuTimer = setTimeout(() => {
    menuChain = menuChain.then(buildMenus, buildMenus);
  }, 250);
}

function menuTitle(s) {
  const text = String(s || "").slice(0, 80);
  // Firefox: & is een sneltoets in een menu, && een gewone &.
  return browserName() === "firefox" ? text.replace(/&/g, "&&") : text;
}

function addMenu(props) {
  const m = menus();
  return new Promise((resolve) => {
    m.create(
      { contexts: ["page", "frame", "editable", "selection", "link", "image"], documentUrlPatterns: ["http://*/*", "https://*/*"], ...props },
      () => {
        void ext.runtime.lastError; // dubbel id na een herstart van de service worker: negeren
        resolve();
      },
    );
  });
}

const itemLabel = (i) => (i.username ? `${i.name || t("(zonder naam)")} (${i.username})` : i.name || t("(zonder naam)"));

async function buildMenus() {
  const m = menus();
  if (!m?.create) return;
  await m.removeAll();
  const s = await settings();
  if (!s.contextMenu || !(await local.get("auth"))) return;
  await addMenu({ id: "vx", title: "VaultX" });
  const all = await items();
  // Bewaren in Links (bg/links.js): het venster vraagt eerst te ontgrendelen als het moet.
  const linkMenus = () => (typeof addLinkMenus === "function" ? addLinkMenus() : undefined);
  if (!all) {
    await addMenu({ id: "vx-unlock", parentId: "vx", title: menuTitle(t("Kluis ontgrendelen…")) });
    await linkMenus();
    return;
  }
  const [tab] = await ext.tabs.query({ active: true, lastFocusedWindow: true }).catch(() => []);
  const url = tab?.url && /^https?:/i.test(tab.url) ? tab.url : null;
  const logins = url ? (await candidatesFor(all, url, "password")).candidates.slice(0, MENU_MAX) : [];
  const sub = async (id, title, list, prefix, empty) => {
    await addMenu({ id, parentId: "vx", title: menuTitle(title) });
    if (!list.length) {
      await addMenu({ id: `${id}-none`, parentId: id, title: menuTitle(empty), enabled: false });
      return;
    }
    for (const i of list) await addMenu({ id: `${prefix}:${i.id}`, parentId: id, title: menuTitle(itemLabel(i)) });
  };
  const none = t("Geen logins voor deze pagina");
  await sub("vx-fill", t("Automatisch invullen"), logins, "fill", none);
  await sub("vx-user", t("Gebruikersnaam kopiëren"), logins.filter((i) => i.username), "user", none);
  await sub("vx-pass", t("Wachtwoord kopiëren"), logins.filter((i) => i.password), "pass", none);
  const withTotp = logins.filter((i) => i.totp);
  if (withTotp.length) await sub("vx-totp", t("Verificatiecode kopiëren"), withTotp, "totp", none);
  await addMenu({ id: "vx-sep", parentId: "vx", type: "separator" });
  await addMenu({ id: "vx-gen", parentId: "vx", title: menuTitle(t("Wachtwoord genereren (gekopieerd)")) });
  const vault = await local.get("vault");
  const live = (vault?.ciphers || []).filter((c) => !c.deletedDate && !c.archivedDate);
  if (live.some((c) => c.type === 3) || live.some((c) => c.type === 4)) {
    const list = (await withKey(async (key) => {
      const keys = await orgKeysFor(vault, key);
      const out = [];
      for (const raw of live.filter((c) => c.type === 3 || c.type === 4)) {
        try {
          out.push(await VXVault.decryptSummary(raw, key, keys));
        } catch {
          /* overslaan */
        }
      }
      return out;
    }).catch(() => [])).sort((a, b) => a.name.localeCompare(b.name, VXI18n.locale(), { sensitivity: "base" }));
    const cards = list.filter((i) => i.type === 3).slice(0, MENU_MAX);
    const idents = list.filter((i) => i.type === 4).slice(0, MENU_MAX);
    if (cards.length) {
      await addMenu({ id: "vx-cards", parentId: "vx", title: menuTitle(t("Kaart invullen")) });
      for (const i of cards) await addMenu({ id: `form:${i.id}`, parentId: "vx-cards", title: menuTitle(i.sub ? `${i.name} (${i.sub})` : i.name) });
    }
    if (idents.length) {
      await addMenu({ id: "vx-idents", parentId: "vx", title: menuTitle(t("Identiteit invullen")) });
      for (const i of idents) await addMenu({ id: `form:${i.id}`, parentId: "vx-idents", title: menuTitle(i.sub ? `${i.name} (${i.sub})` : i.name) });
    }
  }
  await linkMenus();
}

/** De regels van het veld met de cursor (maxlength, passwordrules ...), of null. */
async function fieldRulesIn(tabId, frameId) {
  try {
    const opts = typeof frameId === "number" ? { frameId } : undefined;
    const r = await ext.tabs.sendMessage(tabId, { type: "vx-field-rules" }, opts);
    return r && typeof r === "object" ? r : null;
  } catch {
    return null;
  }
}

/** Een gegenereerd wachtwoord in het veld waar de cursor staat (en een leeg bevestigingsveld). */
async function insertValue(tabId, value, frameId) {
  try {
    const opts = typeof frameId === "number" ? { frameId } : undefined;
    await ext.tabs.sendMessage(tabId, { type: "vx-insert", value }, opts);
  } catch {
    /* geen content script */
  }
}

async function onMenuClick(info, tab) {
  const id = String(info.menuItemId || "");
  if (id === "vx-unlock") return openPopout();
  if (id === "vx-links-page" || id === "vx-links-link") return saveFromMenu(id === "vx-links-link" ? "link" : "page", info, tab);
  if (id === "vx-gen") {
    const field = info.editable && tab?.id != null ? await fieldRulesIn(tab.id, info.frameId) : null;
    const value = await generateWithSaved(field);
    if (info.editable && tab?.id != null) await insertValue(tab.id, value, info.frameId);
    await copyFromBackground(value).catch(() => undefined);
    return undefined;
  }
  const [kind, itemId] = id.split(":");
  if (!itemId || !tab?.id) return undefined;
  const vault = await local.get("vault");
  const raw = (vault?.ciphers || []).find((c) => c.id === itemId);
  if (!raw) return undefined;
  // "Master password opnieuw vragen": in een eigen venster, bij het item.
  if (raw.reprompt === 1 && !(await checkReprompt(raw, null))) return openPopout({ item: itemId });
  if (kind === "form") return fillForm({ tabId: tab.id, itemId });
  if (kind === "fill") return fillTab(tab.id, itemId);
  const all = await items();
  const item = (all || []).find((i) => i.id === itemId);
  if (!item) return undefined;
  if (kind === "user") return copyFromBackground(item.username);
  if (kind === "pass") {
    if (raw.viewPassword === false) return undefined;
    return copyFromBackground(item.password);
  }
  if (kind === "totp") {
    const code = await VXTotp.totpCode(item.totp);
    if (code) await copyFromBackground(code.code);
  }
  return undefined;
}

// ------------------------------------------------------------------ sneltoetsen

async function onCommand(command, tab) {
  if (command === "lock_vault") return lock(null, { manual: true });
  let target = tab;
  if (!target?.id) [target] = await ext.tabs.query({ active: true, lastFocusedWindow: true }).catch(() => []);
  if (!target?.id || !/^https?:/i.test(target.url || "")) return undefined;
  if (command === "generate_password") {
    const value = await generateWithSaved(await fieldRulesIn(target.id));
    await insertValue(target.id, value);
    return copyFromBackground(value).catch(() => undefined);
  }
  if (command !== "autofill_login") return undefined;
  let all = await items();
  if (!all && (await unlockWithAuthentik())) all = await items();
  if (!all) return openPopout();
  const { candidates } = await candidatesFor(all, target.url, "password");
  if (!candidates.length) return undefined;
  const preferred = await preferredFor(target.url);
  const item = candidates.find((i) => i.id === preferred) || (candidates.length === 1 ? candidates[0] : null);
  if (item?.reprompt) return openPopout({ item: item.id });
  if (item) return fillTab(target.id, item.id);
  // Meerdere logins: het keuzemenu bij het veld.
  try {
    await ext.tabs.sendMessage(target.id, { type: "vx-fill-now" }, { frameId: 0 });
  } catch {
    /* geen content script */
  }
  return undefined;
}

// ------------------------------------------------------------------ aansluiten

function pageChanged(tabId) {
  if (tabId != null) updateBadge(tabId);
  scheduleMenus();
}

ext.tabs.onActivated.addListener(({ tabId }) => pageChanged(tabId));
ext.tabs.onUpdated.addListener((tabId, change, tab) => {
  if (!change.url && change.status !== "complete") return;
  if (tab?.active) pageChanged(tabId);
  else updateBadge(tabId);
});
ext.tabs.onRemoved.addListener((tabId) => {
  lastUsername.delete(tabId);
  lastSubmit.delete(tabId);
  submitting.delete(tabId);
  badgeRounds.delete(tabId);
  setProposal(tabId, null).catch(() => undefined);
});
ext.windows?.onFocusChanged?.addListener(() => scheduleMenus());
menus()?.onClicked?.addListener((info, tab) => {
  onMenuClick(info, tab).catch(() => undefined);
});
ext.commands?.onCommand?.addListener((command, tab) => {
  onCommand(command, tab).catch(() => undefined);
});
lockHooks.push(() => {
  refreshActiveBadges().catch(() => undefined);
  scheduleMenus();
});
changeHooks.push(() => {
  refreshActiveBadges().catch(() => undefined);
  scheduleMenus();
});
scheduleMenus();

Object.assign(handlers, {
  // content scripts
  "vx-submitted": trackSubmitted,
  "vx-save-prompt-get": savePromptGet,
  "vx-login-done": loginDone,
  "vx-save-prompt-answer": savePromptAnswer,
  // popupvenster
  "vx-proposal": (m) => proposalView(m),
  "vx-proposal-save": (m) => acceptProposal(m),
  "vx-proposal-draft": (m) => proposalDraft(m),
  "vx-proposal-never": (m) => neverForSite(m),
  "vx-proposal-dismiss": (m) => clearProposal(m.tabId).then(() => ({ ok: true })),
  "vx-never-domains": () => neverDomains().then((domains) => ({ domains })),
  "vx-set-never-domains": (m) => setNeverDomains(m),
  "vx-fill-form": (m) => fillForm(m),
  "vx-shortcuts": async () => ((await ext.commands?.getAll?.()) || []).map((c) => ({ name: c.name, shortcut: c.shortcut || "", description: c.description || "" })),
});
for (const type of [
  "vx-proposal", "vx-proposal-save", "vx-proposal-draft", "vx-proposal-never", "vx-proposal-dismiss",
  "vx-never-domains", "vx-set-never-domains", "vx-fill-form", "vx-shortcuts",
]) POPUP_ONLY.add(type);
