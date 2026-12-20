// VaultX Invuller: de volledige kluis voor het popupvenster, zoals de Bitwarden-extensie: lijst
// met zoeken en filters, items bekijken, aanmaken, bewerken, delen, verwijderen en terugzetten,
// mappen, bijlagen, de geschiedenis van de generator, het klembord leegmaken en "Alles kopiëren"
// (gebruikersnaam, wachtwoord en verificatiecode na elkaar plakken).
//
// Geladen na background.js, in dezelfde globale scope (Chrome: importScripts, Firefox:
// background.scripts); gebruikt dus local, session, api, userKey, ... van daar.
//
// De lijst (vx-vault) bevat enkel namen, gebruikersnamen en hosts. Een volledig item (wachtwoord,
// codes, notities) komt pas met vx-item, en een item met "master password opnieuw vragen" enkel
// met het juiste master password. Alles wordt hier versleuteld voor het naar VaultX gaat, in
// hetzelfde formaat als de webkluis en de Bitwarden-apps.

/* global VXBw, VXVault, VXGenerator, VXTotp, VXCopyQueue, t, nl, ext, local, session, api, ApiError, userKey,
   accessToken, serverUrl, orgKeysFor, vaultRev, lockHooks, handlers, POPUP_ONLY, settings, sync, localGen,
   vaultChanged */

let vaultIndex = null; // { rev, items, folders, collections, orgs }: enkel in het geheugen
let indexing = null;
lockHooks.push(() => {
  vaultIndex = null;
  indexing = null;
});

const GEN_HISTORY_MAX = 100;
const ATTACHMENT_MAX_MB = 100;

function lockedError() {
  return new ApiError(423, t("De kluis is vergrendeld"));
}

/** Met de user key werken; die wordt daarna gewist. */
async function withKey(fn) {
  const key = await userKey();
  if (!key) throw lockedError();
  try {
    return await fn(key);
  } finally {
    key.fill(0);
  }
}

async function vaultData() {
  return (await local.get("vault")) || { ciphers: [], folders: [], collections: [], organizations: [] };
}

function findRaw(vault, id) {
  const raw = (vault.ciphers || []).find((c) => c.id === id);
  if (!raw) throw new ApiError(404, t("Item niet gevonden"));
  return raw;
}

/** Een item uit een antwoord van VaultX in de lokale kopie zetten (de volgende sync bevestigt). */
async function storeCipher(raw) {
  localGen++;
  const vault = await vaultData();
  const ciphers = (vault.ciphers || []).filter((c) => c.id !== raw.id);
  ciphers.push(raw);
  await local.set("vault", { ...vault, ciphers, rev: (vault.rev || 0) + 1 });
  vaultChanged();
}

async function changeVault(fn) {
  localGen++;
  const vault = await vaultData();
  fn(vault);
  await local.set("vault", { ...vault, rev: (vault.rev || 0) + 1 });
  vaultChanged();
}

const byName = (a, b) => a.name.localeCompare(b.name, VXI18n.locale(), { sensitivity: "base" });

// ------------------------------------------------------------------ lijst

async function buildIndex() {
  return withKey(async (key) => {
    const vault = await vaultData();
    const rev = vaultRev(vault);
    if (vaultIndex && vaultIndex.rev === rev) return vaultIndex;
    const keys = await orgKeysFor(vault, key);
    const items = [];
    for (const raw of vault.ciphers || []) items.push(await VXVault.decryptSummary(raw, key, keys));
    const folders = [];
    for (const f of vault.folders || []) folders.push(await VXVault.decryptFolder(f, key));
    const collections = [];
    for (const c of vault.collections || []) collections.push(await VXVault.decryptCollection(c, keys));
    const orgs = (vault.organizations || []).map((o) => ({ id: o.id, name: o.name || "?", open: Boolean(keys[o.id]) }));
    vaultIndex = { rev, items, folders: folders.sort(byName), collections: collections.sort(byName), orgs: orgs.sort(byName) };
    return vaultIndex;
  });
}

async function vaultList() {
  if (!indexing) {
    indexing = buildIndex().finally(() => {
      indexing = null;
    });
  }
  const idx = await indexing;
  const vault = await vaultData();
  const cfg = (await local.get("cfg")) || {};
  return {
    items: idx.items,
    folders: idx.folders,
    collections: idx.collections,
    orgs: idx.orgs,
    syncedAt: vault.syncedAt || null,
    server: cfg.server || "",
    email: cfg.email || "",
  };
}

// ------------------------------------------------------------------ master password opnieuw

/** Klopt dit master password? Zonder server: de user key moet ermee opengaan. */
async function verifyMasterPassword(password) {
  const auth = await local.get("auth");
  if (!auth?.encUserKey) throw new Error(t("Meld je eerst aan"));
  if (!password) throw new Error(t("Geef je master password"));
  const mkey = await VXBw.masterKey(auth.params, String(password));
  try {
    const k = await VXBw.openUserKey(mkey, auth.encUserKey);
    k.fill(0);
  } catch {
    throw new Error(t("Master password klopt niet"));
  } finally {
    mkey.fill(0);
  }
}

// Na het master password blijft dat item 5 minuten open (bekijken, bewerken, invullen), tot de
// kluis vergrendelt. Enkel in het geheugen.
const REPROMPT_GRACE_MS = 5 * 60_000;
const repromptOk = new Map();
lockHooks.push(() => repromptOk.clear());

/** Een item met "master password opnieuw vragen" opent enkel met het master password. */
async function checkReprompt(raw, password) {
  if (raw.reprompt !== 1) return true;
  if ((repromptOk.get(raw.id) || 0) > Date.now()) return true;
  if (!password) return false;
  await verifyMasterPassword(password);
  repromptOk.set(raw.id, Date.now() + REPROMPT_GRACE_MS);
  return true;
}

// ------------------------------------------------------------------ één item

/** Wachtwoord, TOTP en verborgen velden weg (gedeelde kluis met "wachtwoorden verbergen"). */
function hideSecrets(view) {
  view.login.password = "";
  view.login.totp = "";
  view.passwordHistory = [];
  for (const f of view.fields) if (f.type === 1) f.value = "";
}

async function itemView({ id, password }) {
  return withKey(async (key) => {
    const vault = await vaultData();
    const raw = findRaw(vault, id);
    if (!(await checkReprompt(raw, password))) return { needPassword: true, id };
    const keys = await orgKeysFor(vault, key);
    const item = await VXVault.decryptCipher(raw, key, keys);
    if (!item.viewPassword) hideSecrets(item);
    return { item };
  });
}

function cleanView(v) {
  const s = (x) => (typeof x === "string" ? x : "");
  const type = [1, 2, 3, 4, 5].includes(v?.type) ? v.type : 1;
  const out = {
    id: typeof v.id === "string" ? v.id : null,
    type,
    name: s(v.name).trim(),
    notes: s(v.notes),
    folderId: typeof v.folderId === "string" && v.folderId ? v.folderId : null,
    organizationId: typeof v.organizationId === "string" && v.organizationId ? v.organizationId : null,
    favorite: Boolean(v.favorite),
    reprompt: Boolean(v.reprompt),
    fields: (Array.isArray(v.fields) ? v.fields : [])
      .filter((f) => f && (s(f.name) || s(f.value)))
      .map((f) => ({ name: s(f.name), value: s(f.value), type: [0, 1, 2, 3].includes(f.type) ? f.type : 0, linkedId: typeof f.linkedId === "number" ? f.linkedId : null })),
    passwordHistory: [],
    login: { username: "", password: "", totp: "", uris: [] },
    card: {},
    identity: {},
    sshKey: {},
  };
  if (!out.name) throw new Error(t("Geef het item een naam"));
  const l = v.login || {};
  out.login = {
    username: s(l.username),
    password: s(l.password),
    totp: s(l.totp).trim(),
    passwordRevisionDate: typeof l.passwordRevisionDate === "string" ? l.passwordRevisionDate : null,
    uris: (Array.isArray(l.uris) ? l.uris : [])
      .map((u) => ({ uri: s(u?.uri).trim(), match: [0, 1, 2, 3, 4, 5].includes(u?.match) ? u.match : null }))
      .filter((u) => u.uri),
  };
  for (const k of VXVault.CARD_FIELDS) out.card[k] = s((v.card || {})[k]);
  for (const k of VXVault.IDENTITY_FIELDS) out.identity[k] = s((v.identity || {})[k]);
  for (const k of VXVault.SSH_FIELDS) out.sshKey[k] = s((v.sshKey || {})[k]);
  return out;
}

const sameSet = (a, b) => a.length === b.length && a.every((x) => b.includes(x));

/** Nieuw item of een bestaand item opslaan (alle types, ook in een gedeelde kluis). */
async function saveItem({ item, collectionIds }) {
  return withKey(async (key) => {
    const vault = await vaultData();
    const keys = await orgKeysFor(vault, key);
    const view = cleanView(item || {});
    const raw = view.id ? findRaw(vault, view.id) : null;
    const cols = Array.isArray(collectionIds) ? collectionIds.filter((c) => typeof c === "string") : [];
    let res;
    if (raw) {
      if (raw.edit === false) throw new Error(t("Je mag dit item niet bewerken"));
      if (raw.viewPassword === false) throw new Error(t("Je mag dit item niet bewerken"));
      view.organizationId = raw.organizationId || null;
      const original = await VXVault.decryptCipher(raw, key, keys);
      view.passwordHistory = original.passwordHistory;
      const body = await VXVault.encryptCipher(VXVault.withPasswordHistory(view, original), raw, key, keys);
      res = await api("PUT", `/api/ciphers/${raw.id}`, body);
      if (raw.organizationId && cols.length && !sameSet(cols, raw.collectionIds || [])) {
        const moved = await api("PUT", `/api/ciphers/${raw.id}/collections_v2`, { collectionIds: cols });
        if (moved?.cipher) res = moved.cipher;
      }
    } else if (view.organizationId) {
      if (!keys[view.organizationId]) throw new Error(t("De sleutel van deze gedeelde kluis is niet geopend"));
      if (!cols.length) throw new Error(t("Kies minstens één collectie"));
      const body = await VXVault.encryptCipher({ ...view, folderId: null, favorite: false }, null, key, keys);
      res = await api("POST", "/api/ciphers/create", { cipher: body, collectionIds: cols });
    } else {
      const body = await VXVault.encryptCipher(view, null, key, keys);
      res = await api("POST", "/api/ciphers", body);
    }
    await storeCipher(res);
    return { id: res.id };
  });
}

/** Een persoonlijk item naar een gedeelde kluis (opnieuw versleuteld met de organisatiesleutel). */
async function shareItem({ id, organizationId, collectionIds }) {
  return withKey(async (key) => {
    const vault = await vaultData();
    const raw = findRaw(vault, id);
    if (raw.organizationId) throw new Error(t("Dit item zit al in een gedeelde kluis"));
    const keys = await orgKeysFor(vault, key);
    const to = keys[organizationId];
    if (!to) throw new Error(t("De sleutel van deze gedeelde kluis is niet geopend"));
    const cols = Array.isArray(collectionIds) ? collectionIds.filter((c) => typeof c === "string") : [];
    if (!cols.length) throw new Error(t("Kies minstens één collectie"));
    const view = await VXVault.decryptCipher(raw, key, keys);
    // Passkeys gaan mee: ontsleuteld met de oude sleutel, opnieuw versleuteld met die van de organisatie.
    if (view.type === 1) view.login.fido2 = await VXVault.decryptPasskeys(raw, key, keys, true);
    // Een eigen itemsleutel (met je user key versleuteld) valt weg: de velden gaan met de organisatiesleutel.
    const body = await VXVault.encryptCipher({ ...view, organizationId, folderId: null, favorite: false }, { ...raw, key: null }, key, keys);
    const from = await VXVault.itemKey(raw, key, keys);
    const attachments2 = {};
    for (const a of raw.attachments || []) {
      const name = a.fileName ? await VXBw.decryptString(a.fileName, from).catch(() => t("bijlage")) : t("bijlage");
      if (!a.key) throw new Error(t("Bijlage \"{name}\" heeft geen eigen sleutel en kan niet mee; verwijder ze eerst.", { name }));
      const ak = await VXBw.decryptBytes(a.key, from);
      try {
        attachments2[a.id] = { fileName: await VXVault.encryptString(name, to), key: await VXBw.encryptBytes(ak, to) };
      } finally {
        ak.fill(0);
      }
    }
    const res = await api("PUT", `/api/ciphers/${id}/share`, { cipher: { ...body, attachments2 }, collectionIds: cols });
    await storeCipher(res);
    return { id: res.id };
  });
}

async function setFavorite({ id, favorite }) {
  const vault = await vaultData();
  const raw = findRaw(vault, id);
  const res = await api("PUT", `/api/ciphers/${id}/partial`, { folderId: raw.folderId || null, favorite: Boolean(favorite) });
  await storeCipher(res);
  return { ok: true };
}

/** Naar de prullenbak, of definitief (enkel vanuit de prullenbak). */
async function deleteItem({ id, permanent }) {
  const vault = await vaultData();
  const raw = findRaw(vault, id);
  if (raw.edit === false) throw new Error(t("Je mag dit item niet verwijderen"));
  if (permanent) {
    await api("DELETE", `/api/ciphers/${id}`);
    await changeVault((v) => {
      v.ciphers = (v.ciphers || []).filter((c) => c.id !== id);
    });
  } else {
    await api("PUT", `/api/ciphers/${id}/delete`);
    await changeVault((v) => {
      const c = (v.ciphers || []).find((x) => x.id === id);
      if (c) c.deletedDate = new Date().toISOString();
    });
  }
  return { ok: true };
}

async function restoreItem({ id }) {
  const res = await api("PUT", `/api/ciphers/${id}/restore`);
  if (res?.id) await storeCipher(res);
  return { ok: true };
}

// ------------------------------------------------------------------ mappen

async function saveFolder({ id, name }) {
  const clean = String(name || "").trim();
  if (!clean) throw new Error(t("Geef de map een naam"));
  return withKey(async (key) => {
    const body = { name: await VXVault.encryptString(clean, key) };
    const res = id ? await api("PUT", `/api/folders/${id}`, body) : await api("POST", "/api/folders", body);
    await changeVault((v) => {
      v.folders = [...(v.folders || []).filter((f) => f.id !== res.id), res];
    });
    return { id: res.id };
  });
}

async function deleteFolder({ id }) {
  await api("DELETE", `/api/folders/${id}`);
  await changeVault((v) => {
    v.folders = (v.folders || []).filter((f) => f.id !== id);
    for (const c of v.ciphers || []) if (c.folderId === id) c.folderId = null;
  });
  return { ok: true };
}

// ------------------------------------------------------------------ bijlagen

/** Een URL van VaultX (met het publieke adres) op het adres dat in de extensie staat. */
async function onServer(url) {
  const u = new URL(url, await serverUrl());
  return `${new URL(await serverUrl()).origin}${u.pathname}${u.search}`;
}

async function getAttachment({ id, attachmentId, password }) {
  return withKey(async (key) => {
    const vault = await vaultData();
    const raw = findRaw(vault, id);
    if (!(await checkReprompt(raw, password))) return { needPassword: true };
    const keys = await orgKeysFor(vault, key);
    const meta = await api("GET", `/api/ciphers/${id}/attachment/${attachmentId}`);
    const res = await fetch(await onServer(meta.url), { credentials: "omit", cache: "no-store" });
    if (!res.ok) throw new ApiError(res.status, t("Downloaden mislukt ({status})", { status: res.status }));
    const { key: ak, fileName } = await VXVault.attachmentKey(raw, attachmentId, key, keys);
    try {
      const plain = await VXVault.decryptFile(new Uint8Array(await res.arrayBuffer()), ak);
      return { fileName, data: VXBw.toB64(plain), size: plain.length };
    } finally {
      ak.fill(0);
    }
  });
}

async function addAttachment({ id, fileName, data }) {
  const bytes = VXBw.fromB64(String(data || ""));
  if (!bytes.length) throw new Error(t("Kies een bestand"));
  if (bytes.length > ATTACHMENT_MAX_MB * 1024 * 1024) throw new Error(t("Bijlagen mogen maximaal {mb} MB zijn", { mb: ATTACHMENT_MAX_MB }));
  return withKey(async (key) => {
    const vault = await vaultData();
    const raw = findRaw(vault, id);
    if (raw.edit === false) throw new Error(t("Je mag dit item niet bewerken"));
    const keys = await orgKeysFor(vault, key);
    const ik = await VXVault.itemKey(raw, key, keys);
    const ak = globalThis.crypto.getRandomValues(new Uint8Array(64));
    try {
      const blob = await VXVault.encryptFile(bytes, ak);
      const encName = await VXVault.encryptString(String(fileName || t("bijlage")), ik);
      const res = await api("POST", `/api/ciphers/${id}/attachment/v2`, {
        fileName: encName,
        key: await VXBw.encryptBytes(ak, ik),
        fileSize: blob.length,
      });
      const form = new FormData();
      form.append("data", new Blob([blob]), encName);
      const up = await fetch(await onServer(res.url), {
        method: "POST",
        credentials: "omit",
        headers: { Authorization: `Bearer ${await accessToken()}`, Accept: "application/json" },
        body: form,
      });
      if (!up.ok) {
        // Half aangemaakt: weer weg, zoals de Bitwarden-apps doen.
        await api("DELETE", `/api/ciphers/${id}/attachment/${res.attachmentId}`).catch(() => undefined);
        const err = await up.json().catch(() => ({}));
        throw new ApiError(up.status, err?.message || err?.ErrorModel?.Message || t("Uploaden mislukt ({status})", { status: up.status }));
      }
      if (res.cipherResponse) await storeCipher(res.cipherResponse);
      return { ok: true };
    } finally {
      ak.fill(0);
    }
  });
}

async function deleteAttachment({ id, attachmentId }) {
  const res = await api("DELETE", `/api/ciphers/${id}/attachment/${attachmentId}`);
  if (res?.cipher) await storeCipher(res.cipher);
  return { ok: true };
}

// ------------------------------------------------------------------ generator

/** Gegenereerde waarden, versleuteld met de user key (zoals Bitwarden), hoogstens 100. */
async function genHistory() {
  return withKey(async (key) => {
    const enc = await local.get("genHistory");
    if (!enc) return [];
    try {
      const list = JSON.parse(await VXBw.decryptString(enc, key));
      return Array.isArray(list) ? list : [];
    } catch {
      return [];
    }
  });
}

async function addGenHistory({ value, kind }) {
  const v = String(value || "");
  if (!v) return { ok: true };
  const list = await genHistory();
  if (list[0]?.value !== v) list.unshift({ value: v, kind: kind || "password", at: Date.now() });
  await withKey(async (key) => local.set("genHistory", await VXBw.encryptBytes(new TextEncoder().encode(JSON.stringify(list.slice(0, GEN_HISTORY_MAX))), key)));
  return { ok: true };
}

/**
 * Sneltoets of contextmenu: een wachtwoord met de laatst gekozen instellingen, binnen de regels
 * van het veld (field: maxLength, minLength, pattern, passwordrules uit de pagina) als die er zijn.
 */
async function generateWithSaved(field) {
  const opts = VXGenerator.normalize(await local.get("genOptions"));
  // Een wachtwoordveld krijgt nooit een gebruikersnaam, ook als die laatst in de generator gekozen werd.
  if (field?.password && opts.kind === "username") opts.kind = "password";
  if (opts.kind === "username" && !opts.username.email) opts.username.email = ((await local.get("cfg")) || {}).email || "";
  const value = VXGenerator.generate(opts, field ? VXGenerator.fieldRules(field) : null);
  await addGenHistory({ value, kind: opts.kind });
  return value;
}

// ------------------------------------------------------------------ klembord

let clipboardTimer = null;

/** Tekst op het klembord zetten vanuit de achtergrond (Chrome: offscreen-document, Firefox: hier). */
async function writeClipboard(text) {
  if (ext.offscreen?.createDocument) {
    const open = await ext.runtime.getContexts?.({ contextTypes: ["OFFSCREEN_DOCUMENT"] }).catch(() => []);
    if (!open?.length) {
      await ext.offscreen.createDocument({ url: "offscreen.html", reasons: ["CLIPBOARD"], justification: t("Kopiëren en het klembord leegmaken") });
    }
    await ext.runtime.sendMessage({ type: "vx-offscreen-clipboard", text });
    return;
  }
  await navigator.clipboard.writeText(text);
}

/** Het klembord na de ingestelde tijd leegmaken (Instellingen > Klembord leegmaken). */
async function scheduleClipboardClear() {
  const sec = (await settings()).clearClipboard;
  clearTimeout(clipboardTimer);
  ext.alarms.clear("clipboard");
  if (!sec) return;
  // Een service worker kan na 30 s stoppen: langer wachten gaat via een alarm.
  if (sec < 30) clipboardTimer = setTimeout(() => writeClipboard("").catch(() => undefined), sec * 1000);
  else ext.alarms.create("clipboard", { when: Date.now() + sec * 1000 });
}

async function copyFromBackground(text) {
  await stopCopyQueue(false);
  await writeClipboard(String(text || ""));
  await scheduleClipboardClear();
}

// ------------------------------------------------------------------ "Alles kopiëren"

// De klembordrij (lib/copyqueue.js): gebruikersnaam, wachtwoord en verificatiecode van één login na
// elkaar. Ze staat in storage.session (enkel in het geheugen van de browser, zoals de sleutel van
// de kluis), zodat ze een herstart van de service worker overleeft. Weg na de laatste plak, na een
// minuut zonder plakken, bij vergrendelen en afmelden, en zodra je iets anders kopieert (dan blijft
// dat op het klembord staan).
const COPY_QUEUE = "copyQueue";
const COPY_QUEUE_SETTLE_MS = 150;
const COPY_KIND_NAMES = { username: nl("gebruikersnaam"), password: nl("wachtwoord"), totp: nl("verificatiecode") };
let copyQueueChain = Promise.resolve();
let copyQueueTotpTimer = null;
let copyQueueLive = false;

/** Alles over de rij één voor één (twee keer vlak na elkaar plakken, de code die verloopt). */
function serialCopyQueue(fn) {
  const run = copyQueueChain.then(fn);
  copyQueueChain = run.catch(() => undefined);
  return run;
}

/** De stap die aan de beurt is op het klembord. Een verificatiecode pas nu, en opnieuw als ze verloopt. */
async function showCopyStep(q) {
  const step = VXCopyQueue.current(q);
  clearTimeout(copyQueueTotpTimer);
  let value = step.value;
  if (step.kind === "totp") {
    const code = await VXTotp.totpCode(step.secret);
    value = code ? code.code : "";
    if (code) {
      copyQueueTotpTimer = setTimeout(() => {
        serialCopyQueue(async () => {
          const now = await session.get(COPY_QUEUE);
          if (now && now.id === q.id && now.at === q.at && !VXCopyQueue.expired(now, Date.now())) await showCopyStep(now);
        }).catch(() => undefined);
      }, code.remaining * 1000 + 250);
    }
  }
  copyQueueLive = true;
  await writeClipboard(value);
  const shown = VXCopyQueue.shown(q, value);
  await session.set(COPY_QUEUE, shown);
  // Een service worker kan na 30 s stoppen: de time-out gaat via een alarm.
  ext.alarms.create("copy-queue", { when: shown.touched + VXCopyQueue.IDLE_MS + 1000 });
  return shown;
}

/** De rij vergeten; clear: ook het klembord leegmaken (niet als je net zelf iets anders kopieerde). */
function stopCopyQueue(clear) {
  return serialCopyQueue(async () => {
    clearTimeout(copyQueueTotpTimer);
    const had = copyQueueLive || Boolean(await session.get(COPY_QUEUE));
    copyQueueLive = false;
    if (!had) return false;
    await ext.alarms.clear("copy-queue");
    await ext.storage.session.remove(COPY_QUEUE);
    if (clear) await writeClipboard("").catch(() => undefined);
    return true;
  });
}

/** Popupvenster: "Alles kopiëren" voor een login (de stappen uit VXCopyQueue.stepsFor). */
function startCopyQueue(m) {
  return serialCopyQueue(async () => {
    if (!(await session.get("unlock"))) throw lockedError();
    const steps = (Array.isArray(m.steps) ? m.steps : []).filter((s) => s?.kind !== "totp" || VXTotp.parseTotp(s.secret));
    const q = VXCopyQueue.start(steps, Date.now(), crypto.randomUUID());
    if (!q) throw new Error(t("Niets om na elkaar te kopiëren"));
    // De tijd van Instellingen > Klembord leegmaken geldt hier niet: de rij maakt het zelf leeg.
    clearTimeout(clipboardTimer);
    await ext.alarms.clear("clipboard");
    await showCopyStep(q);
    return { ok: true, kinds: q.steps.map((s) => s.kind) };
  });
}

/** Een korte melding in de pagina waar je plakte: wat er nu klaarstaat, nooit iets van het item zelf. */
function copyQueueToast(sender, text) {
  if (sender?.tab?.id == null) return;
  Promise.resolve(ext.tabs.sendMessage(sender.tab.id, { type: "vx-queue-toast", text }, { frameId: 0 })).catch(() => undefined);
}

/** Content script: er werd in een veld van een pagina geplakt (enkel hoeveel tekens, nooit wat). */
function onPasted(m, sender) {
  return serialCopyQueue(async () => {
    const q = await session.get(COPY_QUEUE);
    if (!q) return { ok: true };
    const r = VXCopyQueue.pasted(q, Date.now(), Number(m.length));
    if (r.queue && !r.counted) return { ok: true };
    // De plak is al gebeurd als dit bericht aankomt; toch even wachten voor het klembord verandert.
    await new Promise((res) => setTimeout(res, COPY_QUEUE_SETTLE_MS));
    if (!r.queue) {
      clearTimeout(copyQueueTotpTimer);
      copyQueueLive = false;
      await ext.alarms.clear("copy-queue");
      await ext.storage.session.remove(COPY_QUEUE);
      await writeClipboard("").catch(() => undefined);
      if (r.done) copyQueueToast(sender, t("VaultX: alles geplakt, klembord leeggemaakt"));
      return { ok: true };
    }
    const shown = await showCopyStep(r.queue);
    const what = t(COPY_KIND_NAMES[VXCopyQueue.current(shown).kind]);
    copyQueueToast(sender, t("VaultX: {what} klaar om te plakken ({n}/{total})", { what, n: shown.at + 1, total: shown.steps.length }));
    return { ok: true };
  });
}

// Vergrendeld of afgemeld (niet bij ontgrendelen: dan staat "unlock" er al): klembord leeg.
lockHooks.push(() => {
  session
    .get("unlock")
    .then((open) => (open ? false : stopCopyQueue(true)))
    .catch(() => undefined);
});

ext.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "clipboard") writeClipboard("").catch(() => undefined);
  if (alarm.name === "copy-queue") {
    session
      .get(COPY_QUEUE)
      .then((q) => {
        if (!q) return undefined;
        if (VXCopyQueue.expired(q, Date.now())) return stopCopyQueue(true);
        ext.alarms.create("copy-queue", { when: q.touched + VXCopyQueue.IDLE_MS + 1000 });
        return undefined;
      })
      .catch(() => undefined);
  }
});

// ------------------------------------------------------------------ berichten

Object.assign(handlers, {
  "vx-vault": () => vaultList(),
  "vx-item": (m) => itemView(m),
  "vx-item-save": (m) => saveItem(m),
  "vx-item-share": (m) => shareItem(m),
  "vx-item-favorite": (m) => setFavorite(m),
  "vx-item-delete": (m) => deleteItem(m),
  "vx-item-restore": (m) => restoreItem(m),
  "vx-folder-save": (m) => saveFolder(m),
  "vx-folder-delete": (m) => deleteFolder(m),
  "vx-attachment-get": (m) => getAttachment(m),
  "vx-attachment-add": (m) => addAttachment(m),
  "vx-attachment-delete": (m) => deleteAttachment(m),
  "vx-verify-password": (m) => verifyMasterPassword(m.password).then(() => ({ ok: true })),
  "vx-gen-history": () => genHistory(),
  "vx-gen-history-add": (m) => addGenHistory(m),
  "vx-gen-history-clear": () => local.remove("genHistory").then(() => ({ ok: true })),
  "vx-copied": () => stopCopyQueue(false).then(() => scheduleClipboardClear()).then(() => ({ ok: true })),
  "vx-copy-queue": (m) => startCopyQueue(m),
  // content script (elke pagina): geplakt in een veld, of iets anders gekopieerd
  "vx-pasted": (m, sender) => onPasted(m, sender),
  "vx-page-copy": () => stopCopyQueue(false).then(() => ({ ok: true })),
});
for (const type of [
  "vx-vault", "vx-item", "vx-item-save", "vx-item-share", "vx-item-favorite", "vx-item-delete", "vx-item-restore",
  "vx-folder-save", "vx-folder-delete", "vx-attachment-get", "vx-attachment-add", "vx-attachment-delete",
  "vx-verify-password", "vx-gen-history", "vx-gen-history-add", "vx-gen-history-clear", "vx-copied", "vx-copy-queue",
]) POPUP_ONLY.add(type);
