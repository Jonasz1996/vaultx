// VaultX Invuller: aanmelden met een passkey uit de kluis (plugin passkeys), zoals de
// Bitwarden-extensie. passkey/page.js vangt navigator.credentials.get op in de pagina en
// passkey/bridge.js geeft de vraag door; hier zoeken we de passkey, vraagt een eigen venster
// (passkey.html) of je je aanmeldt, en ondertekenen we met lib/passkey.js.
//
// Geladen na background.js en bg/kluis.js, in dezelfde globale scope.
//
// Regels:
//   - enkel het hoofdframe van een tabblad, op https of http://localhost (zoals de browser);
//   - origin en host komen van de browser (sender), nooit van de pagina; het rpId moet de host
//     zijn of een domein erboven;
//   - niets zonder een klik in het venster; een item met "master password opnieuw vragen" enkel
//     met het master password;
//   - geen passkey voor deze site in de kluis, kluis vergrendeld, instelling of plugin uit: de
//     browser doet het zelf (de pagina merkt geen verschil);
//   - Annuleren of het venster sluiten = NotAllowedError, zoals in de browser; "Andere sleutel"
//     geeft de vraag terug aan de browser (beveiligingssleutel, telefoon, Windows Hello).
//   - De private key verlaat de achtergrond nooit; het venster ziet enkel namen.

/* global VXPasskey, VXVault, VXBw, t, ext, local, settings, handlers, POPUP_ONLY, lockHooks, withKey, vaultData,
   orgKeysFor, vaultRev, findRaw, checkReprompt, storeCipher, api, reportFill, touch, userKey, unlockWithAuthentik,
   items, candidatesFor */
//
// Aanmaken (grote update 18/12, punt 1): navigator.credentials.create. Het venster vraagt waar de
// nieuwe passkey komt: bij een bestaande login voor deze site (dezelfde gebruikersnaam staat
// bovenaan) of in een nieuwe login. Pas na *Bewaren* maakt de achtergrond het sleutelpaar, bewaart
// het in de kluis en krijgt de site haar antwoord. Lukt bewaren niet, dan krijgt de site
// "niet toegestaan" en staat er niets half in de kluis.

const PASSKEY_WAIT_MIN_MS = 30_000;
const PASSKEY_WAIT_MAX_MS = 180_000;
// Na Annuleren: even geen venster meer voor die site in dat tabblad (een pagina die blijft vragen).
const PASSKEY_COOLDOWN_MS = 30_000;
const PASSKEY_ID = /^[A-Za-z0-9-]{8,64}$/;

const passkeyRequests = new Map(); // ref -> open vraag (enkel in het geheugen)
const passkeyCooldown = new Map(); // "tabId|origin" -> tot wanneer
let passkeyCache = null; // { rev, list } zonder private keys; weg bij vergrendelen

lockHooks.push(() => {
  passkeyCache = null;
  for (const r of [...passkeyRequests.values()]) finishPasskey(r, { error: "NotAllowedError" });
});

async function passkeysEnabled() {
  if (!(await settings()).passkeys) return false;
  const on = await local.get("plugins");
  return Array.isArray(on) && on.includes("passkeys");
}

/** Alle passkeys in de kluis (zonder private key), met het item waarin ze staan. */
async function passkeyIndex() {
  return withKey(async (key) => {
    const vault = await vaultData();
    const rev = vaultRev(vault);
    if (passkeyCache && passkeyCache.rev === rev) return passkeyCache.list;
    const keys = await orgKeysFor(vault, key);
    const list = [];
    for (const raw of vault.ciphers || []) {
      const creds = raw.login && raw.login.fido2Credentials;
      if (raw.type !== 1 || raw.deletedDate || raw.archivedDate || !Array.isArray(creds) || !creds.length) continue;
      try {
        const views = await VXVault.decryptPasskeys(raw, key, keys);
        const name = raw.name ? await VXBw.decryptString(raw.name, await VXVault.itemKey(raw, key, keys)) : "";
        views.forEach((cred, index) => list.push({ itemId: raw.id, index, name, reprompt: raw.reprompt === 1, cred }));
      } catch {
        /* item dat niet opengaat (kapotte sleutel, gedeelde kluis zonder sleutel): overslaan */
      }
    }
    passkeyCache = { rev, list };
    return list;
  });
}

async function findPasskeys(rpId, allow) {
  if (!(await userKey()) && !(await unlockWithAuthentik().catch(() => false))) return [];
  return (await passkeyIndex()).filter((p) => VXPasskey.credentialMatches(p.cred, rpId, allow));
}

/** De pagina vraagt een passkey (content script passkey/bridge.js). */
async function passkeyGet(msg, sender) {
  const fallback = { fallback: true };
  try {
    if (!sender.tab || sender.frameId !== 0 || typeof msg.id !== "string" || !PASSKEY_ID.test(msg.id)) return fallback;
    if (!VXPasskey.secureOrigin(sender.url) || !(await passkeysEnabled())) return fallback;
    const url = new URL(sender.url);
    const req = VXPasskey.cleanRequest(msg.request, url.hostname);
    if (!req) return fallback;
    if ((passkeyCooldown.get(`${sender.tab.id}|${url.origin}`) || 0) > Date.now()) return fallback;
    // Eén vraag per tabblad tegelijk, zoals de browser.
    for (const r of passkeyRequests.values()) if (r.tabId === sender.tab.id) return { error: "NotAllowedError" };
    const matches = await findPasskeys(req.rpId, req.allow);
    if (!matches.length) return fallback;
    return await askPasskey({ pageId: msg.id, tabId: sender.tab.id, tabWindowId: sender.tab.windowId, origin: url.origin, host: url.host, req, matches, sender });
  } catch {
    return fallback;
  }
}

function askPasskey(st) {
  return new Promise((resolve) => {
    const wait = Math.min(Math.max(st.req.timeout || PASSKEY_WAIT_MAX_MS, PASSKEY_WAIT_MIN_MS), PASSKEY_WAIT_MAX_MS);
    const r = { ...st, ref: crypto.randomUUID(), resolve, windowId: null, done: false, expires: Date.now() + wait };
    r.timer = setTimeout(() => finishPasskey(r, { error: "NotAllowedError" }), wait);
    passkeyRequests.set(r.ref, r);
    Promise.resolve(ext.windows.create({ url: ext.runtime.getURL(`passkey.html?ref=${r.ref}`), type: "popup", width: 400, height: 540, focused: true }))
      .then((w) => {
        r.windowId = w && w.id != null ? w.id : null;
        if (r.done && r.windowId != null) ext.windows.remove(r.windowId).catch(() => undefined);
      })
      .catch(() => finishPasskey(r, { fallback: true }));
  });
}

function finishPasskey(r, answer) {
  if (r.done) return;
  r.done = true;
  clearTimeout(r.timer);
  passkeyRequests.delete(r.ref);
  if (r.windowId != null) Promise.resolve(ext.windows.remove(r.windowId)).catch(() => undefined);
  r.resolve(answer);
}

function cancelPasskeys(test, error = "NotAllowedError") {
  for (const r of [...passkeyRequests.values()]) if (test(r)) finishPasskey(r, { error });
}

// Venster dicht = geannuleerd; tabblad dicht of naar een andere pagina = de vraag is weg.
ext.windows?.onRemoved?.addListener((windowId) => {
  for (const r of [...passkeyRequests.values()]) {
    if (r.windowId !== windowId) continue;
    passkeyCooldown.set(`${r.tabId}|${r.origin}`, Date.now() + PASSKEY_COOLDOWN_MS);
    finishPasskey(r, { error: "NotAllowedError" });
  }
});
ext.tabs?.onRemoved?.addListener((tabId) => cancelPasskeys((r) => r.tabId === tabId));
ext.webNavigation?.onCommitted?.addListener((d) => {
  if (d.frameId === 0) cancelPasskeys((r) => r.tabId === d.tabId);
});

/** De pagina brak haar vraag af (AbortSignal). */
function passkeyAbort(msg, sender) {
  if (sender.tab) cancelPasskeys((r) => r.tabId === sender.tab.id && r.pageId === msg.id, "AbortError");
  return { ok: true };
}

/** De pagina wil een nieuwe passkey (content script passkey/bridge.js). */
async function passkeyCreate(msg, sender) {
  const fallback = { fallback: true };
  try {
    if (!sender.tab || sender.frameId !== 0 || typeof msg.id !== "string" || !PASSKEY_ID.test(msg.id)) return fallback;
    if (!VXPasskey.secureOrigin(sender.url) || !(await passkeysEnabled())) return fallback;
    const url = new URL(sender.url);
    const req = VXPasskey.cleanCreateRequest(msg.request, url.hostname);
    if (!req) return fallback;
    if ((passkeyCooldown.get(`${sender.tab.id}|${url.origin}`) || 0) > Date.now()) return fallback;
    for (const r of passkeyRequests.values()) if (r.tabId === sender.tab.id) return { error: "NotAllowedError" };
    // Vergrendeld (en Authentik opent niet): de browser doet het zelf, zoals bij aanmelden.
    if (!(await userKey()) && !(await unlockWithAuthentik().catch(() => false))) return fallback;
    // De site kent al een passkey uit deze kluis: niet nog eens (InvalidStateError, zoals de browser).
    if (VXPasskey.excluded((await passkeyIndex()).map((p) => p.cred), req.rpId, req.exclude)) return { error: "InvalidStateError" };
    const all = (await items()) || [];
    const vault = await vaultData();
    const { candidates } = await candidatesFor(all, sender.url, "password");
    const user = String(req.user.name || "").toLowerCase();
    const targets = candidates
      .filter((i) => {
        const raw = findRaw(vault, i.id);
        return raw && raw.edit !== false && raw.viewPassword !== false;
      })
      .sort((a, b) => Number(String(b.username || "").toLowerCase() === user) - Number(String(a.username || "").toLowerCase() === user) || String(a.name).localeCompare(String(b.name)))
      .slice(0, 20)
      .map((i) => {
        const raw = findRaw(vault, i.id);
        const has = Array.isArray(raw.login?.fido2Credentials) && raw.login.fido2Credentials.length > 0;
        return { itemId: i.id, name: i.name || "", username: i.username || "", reprompt: raw.reprompt === 1, hasPasskey: has };
      });
    return await askPasskey({ mode: "create", pageId: msg.id, tabId: sender.tab.id, tabWindowId: sender.tab.windowId, origin: url.origin, host: url.host, req, matches: [], targets, sender });
  } catch {
    return fallback;
  }
}

/** De nieuwe passkey maken en bewaren: bij item itemId, of in een nieuwe login (itemId null). */
async function savePasskey(r, itemId) {
  const { cred, credential } = await VXPasskey.createPasskey({ req: r.req, origin: r.origin, userVerified: true });
  try {
    await withKey(async (key) => {
      const vault = await vaultData();
      const keys = await orgKeysFor(vault, key);
      let res;
      if (itemId) {
        const raw = findRaw(vault, itemId);
        if (!raw || raw.edit === false) throw new Error(t("Je mag dit item niet bewerken"));
        const view = await VXVault.decryptCipher(raw, key, keys);
        // Eén passkey per site in een item (zoals Bitwarden): een oude voor dezelfde site maakt plaats.
        const existing = (await VXVault.decryptPasskeys(raw, key, keys, true)).filter((c) => String(c.rpId).toLowerCase() !== r.req.rpId);
        view.login.fido2 = [...existing, cred];
        res = await api("PUT", `/api/ciphers/${raw.id}`, await VXVault.encryptCipher(view, raw, key, keys));
        for (const c of existing) c.keyValue = "";
      } else {
        const view = {
          type: 1,
          name: r.req.rpName || r.req.rpId,
          notes: "",
          favorite: false,
          reprompt: false,
          folderId: null,
          organizationId: null,
          fields: [],
          passwordHistory: [],
          login: { username: r.req.user.name || "", password: "", totp: "", uris: [{ uri: r.origin, match: null }], fido2: [cred] },
        };
        res = await api("POST", "/api/ciphers", await VXVault.encryptCipher(view, null, key, keys));
      }
      await storeCipher(res);
      passkeyCache = null;
      reportFill({ id: res.id }, r.sender, "passkey").catch(() => undefined);
    });
  } finally {
    cred.keyValue = "";
  }
  return credential;
}

/** Het venster vraagt wat het moet tonen (en houdt zo de achtergrond wakker). */
function passkeyRequest({ ref }) {
  const r = passkeyRequests.get(ref);
  if (!r) return { gone: true };
  if (r.mode === "create") {
    return {
      mode: "create",
      host: r.host,
      rpId: r.req.rpId,
      rpName: r.req.rpName,
      userName: r.req.user.name || r.req.user.displayName || "",
      expires: r.expires,
      targets: r.targets.map((x, n) => ({ n, name: x.name || t("(zonder naam)"), username: x.username, reprompt: x.reprompt, hasPasskey: x.hasPasskey })),
    };
  }
  return {
    host: r.host,
    rpId: r.req.rpId,
    expires: r.expires,
    matches: r.matches.map((m, n) => ({ n, name: m.name || t("(zonder naam)"), userName: m.cred.userName || "", userDisplayName: m.cred.userDisplayName || "", rpName: m.cred.rpName || "", reprompt: m.reprompt })),
  };
}

async function signPasskey(r, m) {
  return withKey(async (key) => {
    const vault = await vaultData();
    const raw = findRaw(vault, m.itemId);
    const keys = await orgKeysFor(vault, key);
    const creds = await VXVault.decryptPasskeys(raw, key, keys, true);
    try {
      const cred = creds[m.index];
      if (!cred || !VXPasskey.credentialMatches(cred, r.req.rpId, r.req.allow)) throw new Error(t("De passkey is intussen gewijzigd"));
      const counter = VXPasskey.nextCounter(cred.counter);
      if (counter > 0) {
        // Enkel geïmporteerde passkeys hebben een teller (Bitwarden maakt ze met 0): ophogen en bewaren.
        creds[m.index] = { ...cred, counter: String(counter) };
        try {
          const view = await VXVault.decryptCipher(raw, key, keys);
          view.login.fido2 = creds;
          await storeCipher(await api("PUT", `/api/ciphers/${raw.id}`, await VXVault.encryptCipher(view, raw, key, keys)));
        } catch {
          /* niet bewaard (offline, alleen lezen): de site ziet een teller die deze keer niet stijgt */
        }
      }
      return await VXPasskey.assertion({
        cred,
        rpId: r.req.rpId,
        origin: r.origin,
        challenge: r.req.challenge,
        counter,
        userVerified: r.req.userVerification !== "discouraged",
      });
    } finally {
      for (const c of creds) c.keyValue = "";
    }
  });
}

/** Het antwoord uit het venster: aanmelden met passkey n, de browser zelf, of annuleren. */
async function passkeyAnswer({ ref, action, n, password }) {
  const r = passkeyRequests.get(ref);
  if (!r) throw new Error(t("Deze vraag is verlopen of al beantwoord."));
  if (action === "cancel") {
    passkeyCooldown.set(`${r.tabId}|${r.origin}`, Date.now() + PASSKEY_COOLDOWN_MS);
    finishPasskey(r, { error: "NotAllowedError" });
    return { ok: true };
  }
  if (action === "fallback") {
    // De browser vraagt enkel in een tabblad met focus: eerst het venster dicht en de site vooraan.
    if (r.windowId != null) await Promise.resolve(ext.windows.remove(r.windowId)).catch(() => undefined);
    r.windowId = null;
    if (r.tabWindowId != null) await Promise.resolve(ext.windows.update(r.tabWindowId, { focused: true })).catch(() => undefined);
    await new Promise((done) => setTimeout(done, 150));
    finishPasskey(r, { fallback: true });
    return { ok: true };
  }
  if (r.mode === "create") {
    if (action !== "save") throw new Error(t("Kies waar de passkey komt"));
    const target = n === "new" || n == null ? null : r.targets[Number(n)];
    if (n !== "new" && n != null && !target) throw new Error(t("Kies waar de passkey komt"));
    if (target && target.reprompt && !(await checkReprompt(findRaw(await vaultData(), target.itemId), password))) return { needPassword: true };
    const credential = await savePasskey(r, target ? target.itemId : null);
    finishPasskey(r, { credential });
    touch().catch(() => undefined);
    return { ok: true };
  }
  const m = r.matches[Number(n)];
  if (action !== "use" || !m) throw new Error(t("Kies een passkey"));
  const vault = await vaultData();
  if (!(await checkReprompt(findRaw(vault, m.itemId), password))) return { needPassword: true };
  const credential = await signPasskey(r, m);
  finishPasskey(r, { credential });
  reportFill({ id: m.itemId }, r.sender, "passkey").catch(() => undefined);
  touch().catch(() => undefined);
  return { ok: true };
}

Object.assign(handlers, {
  // content script (passkey/bridge.js)
  "vx-passkey-get": passkeyGet,
  "vx-passkey-create": passkeyCreate,
  "vx-passkey-abort": passkeyAbort,
  // venster passkey.html
  "vx-passkey-request": (m) => passkeyRequest(m),
  "vx-passkey-answer": (m) => passkeyAnswer(m),
});
for (const type of ["vx-passkey-request", "vx-passkey-answer"]) POPUP_ONLY.add(type);
