// VaultX Invuller: achtergrond (service worker in Chrome/Edge, achtergrondscript in Firefox).
//
// Hier leeft alles wat geheim is. De content scripts in de pagina's krijgen enkel de gegevens
// van één item, en enkel als de browser zelf (niet de pagina) bevestigt dat het frame exact op
// een host van dat item staat en niet in een vreemd iframe zit.
//
// Opslag:
//   storage.local    instellingen, refresh token, versleutelde kluis (zoals /api/sync ze gaf),
//                    versleutelde user key en KDF-instellingen (offline ontgrendelen)
//   storage.session  de ontsleutelde user key en het access token; weg als de browser sluit
//
// Valt VaultX weg, dan blijft de laatst gesynchroniseerde (versleutelde) kluis bruikbaar en
// ontgrendel je met je master password, zonder server.
//
// De volledige kluis voor het popupvenster (lijst, bekijken, bewerken, mappen, bijlagen, generator)
// staat in bg/kluis.js; dat script laadt na dit bestand in dezelfde scope.

/* global importScripts, VXBw, VXMatch, VXTotp, VXProfile, VXVault, VXI18n, pinStatus, scheduleMenus, refreshLeaks, healthAfterFill, bioStatus */
if (typeof importScripts === "function") {
  importScripts(
    "lib/vendor/argon2.umd.min.js",
    "lib/vendor/eff-words.js",
    "lib/i18n.js",
    "lib/bw.js",
    "lib/match.js",
    "lib/totp.js",
    "lib/profile.js",
    "lib/vault.js",
    "lib/generator.js",
    "lib/save.js",
    "lib/export.js",
    "lib/passkey.js",
    "lib/links.js",
    "lib/bar.js",
    "lib/copyqueue.js",
    "lib/health.js",
  );
}

const ext = globalThis.browser ?? globalThis.chrome;
const { t, nl } = VXI18n;
// Eigen meldingen worden in het Nederlands bewaard (nl) en pas bij het tonen vertaald; meldingen
// van de server (Nederlands) blijven zoals ze zijn.
const known = (s) => (s && Object.prototype.hasOwnProperty.call(VXI18n.EN, s) ? t(s) : s);
const SYNC_MINUTES = 5;
/** Om de zoveel minuten kijken of VaultX een nieuwere Invuller aanbiedt, ook zonder aanmelding. */
const VERSION_MINUTES = 360;
const SUBMIT_PAUSE_MS = 30 * 1000;
const DEVICE_TYPES = { chrome: 2, firefox: 3, edge: 5, opera: 4 };

// ------------------------------------------------------------------ opslag

const local = {
  get: async (k) => (await ext.storage.local.get(k))[k],
  set: (k, v) => ext.storage.local.set({ [k]: v }),
  remove: (k) => ext.storage.local.remove(k),
};
const session = {
  get: async (k) => (await ext.storage.session.get(k))[k],
  set: (k, v) => ext.storage.session.set({ [k]: v }),
  clear: () => ext.storage.session.clear(),
};

function browserName() {
  const ua = navigator.userAgent;
  if (/Edg\//.test(ua)) return "edge";
  if (/Firefox\//.test(ua)) return "firefox";
  if (/OPR\//.test(ua)) return "opera";
  return "chrome";
}

async function deviceId() {
  let id = await local.get("deviceId");
  if (!id) {
    id = crypto.randomUUID();
    await local.set("deviceId", id);
  }
  return id;
}

// ------------------------------------------------------------------ server

class ApiError extends Error {
  constructor(status, message, data) {
    super(message);
    this.status = status;
    this.data = data;
  }
}

function errorMessage(data, fallback) {
  const model = data?.ErrorModel ?? data?.errorModel;
  if (typeof model?.Message === "string") return model.Message;
  if (typeof data?.message === "string") return data.message;
  if (typeof data?.error_description === "string") return data.error_description;
  return fallback;
}

// Invuller ronde 2 (14/12, punt 2): VaultX enkel via https. Over http gaan de loginhash, het token
// en de (versleutelde) kluis onversleuteld over het netwerk. Enkel deze computer zelf mag zonder:
// localhost, *.localhost, 127.0.0.0/8 en ::1 (een VaultX om te testen of achter een lokale tunnel).
const HTTP_REFUSED = nl(
  "VaultX moet via https bereikbaar zijn. Over http gaan je login en je token onversleuteld over het netwerk; enkel localhost en 127.0.0.1 mogen zonder.",
);

async function serverUrl() {
  const cfg = await local.get("cfg");
  if (!cfg?.server) throw new ApiError(0, t("Nog niet ingesteld"));
  // Een http-adres van vóór 0.9.9: niets meer sturen, ook geen token. Afmelden en opnieuw
  // aanmelden met https; ontgrendelen met het master password lukt intussen wel (lokaal).
  if (!VXMatch.secureUrl(cfg.server)) throw new ApiError(0, t(HTTP_REFUSED));
  return cfg.server;
}

// Naam en versie van deze client: VaultX toont ze per apparaat (Mijn kluis, Browserextensies) en
// weet zo welke browsers een update nodig hebben. Geen geheim.
const CLIENT_HEADERS = { "Bitwarden-Client-Name": "vaultx-invuller", "Bitwarden-Client-Version": ext.runtime.getManifest().version };

async function tokenRequest(form) {
  const res = await fetch(`${await serverUrl()}/identity/connect/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json", ...CLIENT_HEADERS },
    body: new URLSearchParams(form).toString(),
    credentials: "omit",
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new ApiError(res.status, errorMessage(data, t("Fout {status}", { status: res.status })), data);
  return data;
}

async function saveAccess(data) {
  await session.set("access", { token: data.access_token, exp: Date.now() + (Number(data.expires_in) || 3600) * 1000 });
  if (data.refresh_token) {
    const auth = (await local.get("auth")) || {};
    await local.set("auth", { ...auth, refresh: data.refresh_token });
  }
}

// VaultX kent dit apparaat niet meer: na een nieuw master password, een nieuwe sleutel voor de kluis
// (sleutelrotatie), "Overal afmelden" of als je het apparaat verwijderde. De lokale kopie (versleuteld
// met de vorige sleutel) en het token zijn dan niets meer waard: netjes afmelden en zeggen waarom.
const SIGNED_OUT = nl(
  "Je bent afgemeld bij VaultX: nieuw master password, een nieuwe sleutel voor je kluis of Overal afmelden. Meld opnieuw aan.",
);

async function signedOut() {
  await logout();
  await session.set("signedOut", SIGNED_OUT);
}

async function accessToken(force = false) {
  const cur = await session.get("access");
  if (!force && cur && cur.exp - Date.now() > 60_000) return cur.token;
  const auth = await local.get("auth");
  if (!auth?.refresh) throw new ApiError(401, t("Afgemeld bij VaultX"));
  let data;
  try {
    data = await tokenRequest({ grant_type: "refresh_token", refresh_token: auth.refresh, client_id: "browser" });
  } catch (err) {
    if (err instanceof ApiError && err.data?.error === "invalid_grant") {
      await signedOut();
      throw new ApiError(401, t(SIGNED_OUT));
    }
    throw err;
  }
  await saveAccess(data);
  return data.access_token;
}

async function api(method, path, body) {
  const send = async (token) =>
    fetch(`${await serverUrl()}${path}`, {
      method,
      credentials: "omit",
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${token}`,
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  let res = await send(await accessToken());
  if (res.status === 401) res = await send(await accessToken(true));
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) throw new ApiError(res.status, errorMessage(data, t("Fout {status}", { status: res.status })), data);
  return data;
}

// ------------------------------------------------------------------ aanmelden en ontgrendelen

async function prelogin(server, email) {
  const res = await fetch(`${server}/identity/accounts/prelogin/password`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ email }),
    credentials: "omit",
  });
  if (!res.ok) throw new ApiError(res.status, t("VaultX antwoordt niet zoals verwacht ({status})", { status: res.status }));
  const d = await res.json();
  return {
    salt: d.salt || email,
    kdf: d.kdf,
    iterations: d.kdfIterations,
    memory: d.kdfMemory,
    parallelism: d.kdfParallelism,
  };
}

function normalizeServer(raw) {
  let s = String(raw || "").trim().replace(/\/+$/, "");
  if (!/^https?:\/\//i.test(s)) s = "https://" + s;
  const u = new URL(s);
  const server = `${u.protocol}//${u.host}${u.pathname.replace(/\/+$/, "")}`;
  if (!VXMatch.secureUrl(server)) throw new ApiError(0, t(HTTP_REFUSED));
  return server;
}

/** Eerste keer: aanmelden met e-mail + master password (+ tweestapscode) via de Bitwarden-API. */
async function login({ server, email, password, code, remember }) {
  server = normalizeServer(server);
  email = String(email || "").trim().toLowerCase();
  const params = await prelogin(server, email);
  const mkey = await VXBw.masterKey(params, password);
  try {
    const hash = await VXBw.loginHash(mkey, password);
    await local.set("cfg", { server, email });
    const name = browserName();
    const form = {
      grant_type: "password",
      username: email,
      password: hash,
      scope: "api offline_access",
      client_id: "browser",
      deviceType: String(DEVICE_TYPES[name] ?? 2),
      deviceIdentifier: await deviceId(),
      deviceName: `VaultX Invuller (${name[0].toUpperCase()}${name.slice(1)})`,
    };
    const remembered = (await local.get("twoFactorRemember"))?.[email];
    if (code) {
      const c = String(code).replace(/\s+/g, "");
      Object.assign(form, {
        twoFactorToken: c,
        twoFactorProvider: /^\d{6,8}$/.test(c) ? "0" : "8",
        twoFactorRemember: remember ? "1" : "0",
      });
    } else if (remembered) {
      Object.assign(form, { twoFactorToken: remembered, twoFactorProvider: "5", twoFactorRemember: "0" });
    }
    let data;
    try {
      data = await tokenRequest(form);
    } catch (err) {
      const providers = err.data?.TwoFactorProviders2 ?? err.data?.twoFactorProviders2;
      if (providers) {
        if (remembered && !code) await local.set("twoFactorRemember", { [email]: undefined });
        return { twoFactor: true, authenticator: "0" in providers, securityKeyOnly: !("0" in providers) };
      }
      throw err;
    }
    if (data.TwoFactorToken) await local.set("twoFactorRemember", { [email]: data.TwoFactorToken });
    const encUserKey = String(data.Key ?? data.key ?? "");
    const userKey = await VXBw.openUserKey(mkey, encUserKey);
    await local.set("auth", { refresh: data.refresh_token, encUserKey, params });
    await saveAccess(data);
    await setUnlocked(userKey);
    await sync().catch(() => undefined);
    return { ok: true };
  } finally {
    mkey.fill(0);
  }
}

/** Ontgrendelen met het master password, zonder server (de user key staat versleuteld lokaal). */
async function unlockWithPassword(password) {
  const auth = await local.get("auth");
  if (!auth?.encUserKey) throw new Error(t("Meld je eerst aan"));
  const mkey = await VXBw.masterKey(auth.params, password);
  try {
    let userKey;
    try {
      userKey = await VXBw.openUserKey(mkey, auth.encUserKey);
    } catch {
      throw new Error(t("Master password klopt niet"));
    }
    await setUnlocked(userKey);
  } finally {
    mkey.fill(0);
  }
  sync().catch(() => undefined);
  return { ok: true };
}

async function setUnlocked(userKey, via = "password") {
  const now = Date.now();
  await session.set("unlock", { key: VXBw.toB64(userKey), at: now, via });
  await session.set("activity", now);
  await ext.storage.session.remove(["lockReason", "manualLock", "signedOut"]);
  // Na een ontgrendeling met het master password of de pincode: dit apparaat (weer) laten
  // ontgrendelen met Authentik, als dat kan. Na een herstart van de browser is de toestelhelft weg
  // (enkel in storage.session) en komt er hier een nieuwe. Op de achtergrond; mislukt het, dan
  // blijft alles gewoon werken.
  if (via === "password" || via === "pin" || via === "biometrie") registerDevice(userKey.slice()).catch(() => undefined);
  userKey.fill(0);
  clearCaches();
  await scheduleLock();
  connectHub();
  scheduleProfile(0.05);
  for (const f of unlockHooks) Promise.resolve().then(f).catch(() => undefined);
}

// Na elke ontgrendeling (pincode opnieuw klaarzetten in bg/beveiliging.js).
const unlockHooks = [];

// ------------------------------------------------------------------ vergrendelen na een tijd
//
// Zoals de Bitwarden-extensie: na een tijd zonder activiteit (popupvenster, invullen) vergrendelt
// de kluis (of meldt ze af, Instellingen > Na de time-out). -1 = pas als de browser sluit
// (storage.session is dan weg), -2 = als de computer vergrendelt.

const LOCK_ON_SYSTEM_LOCK = -2;
let lastTouch = 0;

async function scheduleLock() {
  const min = (await settings()).lockAfter;
  if (min > 0) ext.alarms.create("lock", { when: ((await session.get("activity")) || Date.now()) + min * 60_000 });
  else ext.alarms.clear("lock");
}

/** Activiteit: de vergrendeltimer begint opnieuw (hoogstens om de 15 s naar de opslag). */
async function touch() {
  const now = Date.now();
  if (now - lastTouch < 15_000) return;
  lastTouch = now;
  if (!(await session.get("unlock"))) return;
  await session.set("activity", now);
  await scheduleLock();
}

async function timedOut() {
  const u = await session.get("unlock");
  if (!u) return false;
  const min = (await settings()).lockAfter;
  if (!(min > 0)) return false;
  return Date.now() - ((await session.get("activity")) || u.at) >= min * 60_000;
}

async function timeoutLock() {
  if ((await settings()).lockAction === "logout") await logout();
  else await lock();
}

async function userKey() {
  const u = await session.get("unlock");
  if (!u) return null;
  if (await timedOut()) {
    await timeoutLock();
    return null;
  }
  return VXBw.fromB64(u.key);
}

// Na een sync of een eigen wijziging (badge, contextmenu in bg/pagina.js).
const changeHooks = [];
function vaultChanged() {
  for (const f of changeHooks) {
    try {
      f();
    } catch {
      /* een haak mag de rest niet tegenhouden */
    }
  }
}

// Ontsleutelde gegevens in het geheugen (enkel zolang de kluis open is).
const lockHooks = [];
function clearCaches() {
  cache = null;
  orgKeyCache = null;
  for (const f of lockHooks) f();
}

async function lock(reason, { manual = false } = {}) {
  await ext.storage.session.remove(["unlock", "activity"]);
  if (reason) await session.set("lockReason", reason);
  // Zelf vergrendeld: niet meteen weer openen met Authentik, pas na een klik op de knop.
  if (manual) await session.set("manualLock", true);
  clearCaches();
  pending.clear();
}

async function logout() {
  try {
    const du = await local.get("deviceUnlock");
    if (du) await webRequest("DELETE", `${UNLOCK_API}/${du.id}`).catch(() => undefined);
    await forgetDevice();
    await local.remove("deviceUnlockInfo");
    await flushFills().catch(() => undefined);
    await local.remove("fillLog");
    await local.remove("preferred");
    await local.remove("autofillAccounts");
    // VaultX-profiel: de afspraak met VaultX vergeten (de bladwijzers zelf blijven staan).
    await local.remove("profile");
    await local.remove("settingsLog");
    await ext.storage.session.clear();
    await local.remove("auth");
    await local.remove("vault");
    await local.remove("sends");
    await local.remove("domains");
    await local.remove("pin");
    await local.remove("bio");
    await local.remove("leaks");
    await local.remove("phishOk");
    await local.remove("genHistory");
    // "Dit apparaat 30 dagen onthouden" (tweestapsverificatie van de kluis) geldt niet na afmelden:
    // wie daarna aanmeldt, typt de code opnieuw (Invuller ronde 2, punt 6).
    await local.remove("twoFactorRemember");
  } finally {
    clearCaches();
    disconnectHub();
  }
}

// ------------------------------------------------------------------ ontgrendelen met Authentik
//
// De helft van de sleutel op dit apparaat (D), de helft in VaultX (de user key versleuteld met D).
// Openen vraagt een VaultX-sessie die via Authentik begon, met MFA. De extensie gebruikt de sessie
// van de browser (cookie); is die er niet, dan meldt ze zich stil aan via Authentik (prompt=none),
// net zoals de VaultX-webpagina. Lukt dat niet (Authentik plat, geen MFA, apparaat ingetrokken),
// dan vraagt ze gewoon het master password.
//
// Sinds 0.9.12 (Invuller ronde 2, punt 3) staat D enkel nog in storage.session: in het geheugen
// van de browser, nooit op schijf. Wie het browserprofiel kopieert (met de cookies van de
// Authentik-sessie), heeft D dus niet. Na een herstart van de browser opent Authentik de kluis
// pas weer na één keer ontgrendelen met het master password of de pincode; dan komt er een nieuwe
// D (en een nieuwe blob in VaultX). In storage.local staat enkel het nummer van het apparaat.

const UNLOCK_API = "/api/v1/vault/device-unlock";
let lastAuthentikTry = 0;

/** Tot 0.9.11 stond D in storage.local: meteen weg van de schijf. Deze browsersessie werkt het nog. */
async function moveDeviceKey() {
  const du = await local.get("deviceUnlock");
  if (!du?.key) return;
  if (!(await session.get("deviceKey"))) await session.set("deviceKey", du.key);
  await local.set("deviceUnlock", { id: du.id });
}
const deviceKeyMoved = moveDeviceKey().catch(() => undefined);

/** Is D er (in het geheugen van deze browsersessie)? */
async function hasDeviceKey() {
  await deviceKeyMoved;
  return Boolean(await session.get("deviceKey"));
}

async function forgetDevice() {
  await local.remove("deviceUnlock");
  await ext.storage.session.remove("deviceKey");
}

/** Request naar VaultX met de browsersessie (cookie), niet met het Bitwarden-token. */
async function webRequest(method, path, body) {
  const res = await fetch(`${await serverUrl()}${path}`, {
    method,
    credentials: "include",
    headers: {
      Accept: "application/json",
      "X-VaultX-CSRF": "1",
      ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const text = await res.text();
  let data = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) throw new ApiError(res.status, data?.detail || t("Fout {status}", { status: res.status }), data);
  return data;
}

/**
 * Stil aanmelden bij VaultX via Authentik (prompt=none) in een tabblad op de achtergrond. Een
 * gewone fetch kan dat niet: de cookies van een login over twee sites heen (VaultX -> Authentik ->
 * VaultX) bewaart de browser enkel bij een echte navigatie. Het tabblad toont nooit het
 * aanmeldscherm van Authentik (silent=only) en sluit vanzelf.
 */
async function silentLogin() {
  const server = await serverUrl();
  const url = `${server}/auth/login?silent=only&next=${encodeURIComponent("/api/v1/me")}`;
  const tab = await ext.tabs.create({ url, active: false });
  try {
    await new Promise((resolve) => {
      const done = () => {
        ext.tabs.onUpdated.removeListener(listener);
        clearTimeout(timer);
        resolve();
      };
      const listener = (id, info, t) => {
        if (id !== tab.id || !t.url || info.status !== "complete") return;
        const u = new URL(t.url);
        if (u.origin === new URL(server).origin && !u.pathname.startsWith("/auth/")) done();
      };
      const timer = setTimeout(done, 20_000);
      ext.tabs.onUpdated.addListener(listener);
    });
  } finally {
    await ext.tabs.remove(tab.id).catch(() => undefined);
  }
}

/** Zelfde als webRequest, maar zonder sessie eerst stil aanmelden via Authentik. */
async function withWebSession(method, path, body) {
  try {
    return await webRequest(method, path, body);
  } catch (err) {
    if (err.status !== 401) throw err;
  }
  await silentLogin();
  return webRequest(method, path, body);
}

async function registerDevice(userKey) {
  try {
    const existing = await local.get("deviceUnlock");
    if (existing && (await hasDeviceKey())) return;
    const st = await withWebSession("GET", UNLOCK_API);
    if (!st?.eligible) {
      await local.set("deviceUnlockInfo", { reason: st?.reason, message: st?.message, at: Date.now() });
      return;
    }
    const d = crypto.getRandomValues(new Uint8Array(64));
    const blob = await VXBw.encryptBytes(userKey, d);
    const name = browserName();
    const res = await webRequest("POST", UNLOCK_API, {
      device_identifier: await deviceId(),
      name: `VaultX Invuller (${name[0].toUpperCase()}${name.slice(1)})`,
      blob,
    });
    await session.set("deviceKey", VXBw.toB64(d));
    await local.set("deviceUnlock", { id: res.id });
    await local.remove("deviceUnlockInfo");
    d.fill(0);
  } catch (err) {
    // Eigen melding als code: het venster toont ze in de taal van dat moment.
    if (err?.status === 401) await local.set("deviceUnlockInfo", { code: "no-session", at: Date.now() });
    else await local.set("deviceUnlockInfo", { message: err?.message || String(err), at: Date.now() });
  } finally {
    userKey.fill(0);
  }
}

/**
 * Kluis openen met Authentik. Geeft true als het lukte. Loopt er al een poging (bv. het
 * popupvenster en een formulier tegelijk), dan wacht deze op dezelfde.
 * force: niet wachten op de pauze van 60 s; explicit: ook na zelf vergrendelen (de knop).
 */
let authentikUnlocking = null;
function unlockWithAuthentik(opts = {}) {
  if (!authentikUnlocking) {
    authentikUnlocking = tryAuthentikUnlock(opts).finally(() => {
      authentikUnlocking = null;
    });
  }
  return authentikUnlocking;
}

async function tryAuthentikUnlock({ force = false, explicit = false } = {}) {
  const du = await local.get("deviceUnlock");
  if (!du || (await session.get("unlock"))) return Boolean(du && (await session.get("unlock")));
  // Na een herstart van de browser: eerst het master password of de pincode (nieuwe D).
  if (!(await hasDeviceKey())) return false;
  if (!explicit && (await session.get("manualLock"))) return false;
  if (!force && Date.now() - lastAuthentikTry < 60_000) return false;
  lastAuthentikTry = Date.now();
  let res;
  try {
    res = await withWebSession("POST", `${UNLOCK_API}/${du.id}/open`, {});
  } catch (err) {
    if (err.status === 403 || err.status === 404) {
      await local.set("deviceUnlockInfo", { message: err.message, at: Date.now() });
      // Ingetrokken of weg: de apparaatsleutel is waardeloos geworden.
      if (err.status === 404 || /ingetrokken/i.test(err.message)) await forgetDevice();
    }
    return false;
  }
  const stored = await session.get("deviceKey");
  if (!stored) return false;
  const d = VXBw.fromB64(stored);
  try {
    const userKey = await VXBw.decryptBytes(res.blob, d);
    if (userKey.length !== 64) throw new Error(t("Onverwachte sleutel"));
    await local.remove("deviceUnlockInfo");
    await setUnlocked(userKey, "authentik");
    sync().catch(() => undefined);
    return true;
  } catch {
    await forgetDevice();
    return false;
  } finally {
    d.fill(0);
  }
}

/**
 * Ontgrendeld via Authentik: blijft dat zo? Eindigde de Authentik-sessie (afmelden, back-channel
 * logout) of werd het apparaat ingetrokken, dan vergrendelt de extensie. Is VaultX gewoon
 * onbereikbaar, dan niet (standalone).
 */
async function checkAuthentikUnlock() {
  const u = await session.get("unlock");
  const du = await local.get("deviceUnlock");
  if (!u || u.via !== "authentik" || !du) return;
  try {
    const st = await withWebSession("GET", `${UNLOCK_API}/${du.id}`);
    if (!st.active || !st.eligible) await lock(st.message || nl("Ontgrendelen met Authentik geldt niet meer."));
  } catch (err) {
    if (err.status === 401) await lock(nl("Je bent afgemeld bij Authentik."));
    else if (err.status === 404) {
      await forgetDevice();
      await lock(nl("Dit apparaat werd ingetrokken."));
    }
  }
}

// ------------------------------------------------------------------ kluis

let cache = null; // { rev, items } ontsleutelde login-items, enkel in het geheugen
let orgKeyCache = null; // { rev, keys } sleutels van je gedeelde kluizen, enkel in het geheugen
let syncing = null;
let syncAgain = false;
// Telt lokale wijzigingen (opslaan in het popupvenster, bg/kluis.js). Een sync die liep terwijl
// er iets opgeslagen werd, kan dat missen: dan schrijft ze niets en haalt ze opnieuw op.
let localGen = 0;

/**
 * De hele kluis zoals /api/sync ze gaf, versleuteld: alle items (ook kaarten, identiteiten,
 * notities, SSH-sleutels en items van gedeelde kluizen), mappen, collecties, de organisaties met
 * hun (versleutelde) sleutel, je versleutelde private key en je Sends. Vraagt iemand een sync
 * terwijl er een loopt, dan volgt er nog één (die ziet ook wat intussen veranderde).
 */
async function sync() {
  if (syncing) {
    syncAgain = true;
    return syncing;
  }
  syncing = (async () => {
    for (let i = 0; i < 4; i++) {
      syncAgain = false;
      const res = await syncOnce();
      if (res && !syncAgain) return res;
    }
    const vault = await local.get("vault");
    return { count: (vault?.ciphers || []).filter((c) => !c.deletedDate).length };
  })();
  try {
    return await syncing;
  } finally {
    syncing = null;
  }
}

async function syncOnce() {
  const gen = localGen;
  // Met de equivalente domeinen (plugin domeinen): VaultX stuurt enkel je eigen groepen, geen vaste lijst.
  const data = await api("GET", "/api/sync");
  if (gen !== localGen) return null;
  const p = data.profile || {};
  const ciphers = data.ciphers || data.Ciphers || [];
  await local.set("vault", {
    ciphers,
    folders: data.folders || [],
    collections: data.collections || [],
    organizations: (p.organizations || []).map((o) => ({ id: o.id, name: o.name, key: o.key, type: o.type, enabled: o.enabled !== false })),
    privateKey: p.privateKey || null,
    profile: { id: p.id || null, email: p.email || null, name: p.name || null },
    syncedAt: Date.now(),
    rev: 0,
  });
  const key = p.key;
  const auth = await local.get("auth");
  if (key && auth && key !== auth.encUserKey) await local.set("auth", { ...auth, encUserKey: key });
  // Sends apart (bg/send.js leest en schrijft ze zonder de items opnieuw te laten ontsleutelen).
  await local.set("sends", data.sends || []);
  await local.set("domains", VXMatch.domainGroups(data.domains));
  cache = null;
  vaultChanged();
  await refreshLdapHosts();
  await refreshAutofillAccounts();
  await refreshPlugins();
  // Welke items gelekt zijn (bg/gezondheid.js, plugin wachtwoordgezondheid).
  if (typeof refreshLeaks === "function") await refreshLeaks();
  await refreshLatestVersion();
  return { count: ciphers.filter((c) => !c.deletedDate).length };
}

/** ESSO: hosts van apps die via de LDAP-outpost aanmelden (enkel hostnamen, van VaultX). */
async function refreshLdapHosts() {
  try {
    const data = await api("GET", "/api/vaultx/ldap-hosts");
    await local.set("ldapHosts", (data.apps || []).flatMap((a) => a.hosts || []));
  } catch {
    /* oudere VaultX zonder deze route: geen ESSO */
  }
}

/** Welke plugins aan staan in VaultX (bv. passkeys); een oudere VaultX zonder deze route: geen. */
async function refreshPlugins() {
  const before = JSON.stringify((await local.get("plugins")) || []);
  try {
    const data = await api("GET", "/api/vaultx/plugins");
    await local.set("plugins", Array.isArray(data.enabled) ? data.enabled.filter((k) => typeof k === "string") : []);
  } catch (err) {
    if (err instanceof ApiError && err.status === 404) await local.set("plugins", []);
  }
  // Bv. Links aan of uit: het contextmenu meteen bijwerken (bg/pagina.js).
  if (JSON.stringify((await local.get("plugins")) || []) !== before && typeof scheduleMenus === "function") scheduleMenus();
}

/**
 * Browserextensies: de versie die VaultX aanbiedt (/extensies/versie.json, openbaar). Bij elke
 * synchronisatie, bij het starten en om de 6 uur (ook vergrendeld of afgemeld, client-apps 14/12,
 * punt 1); een nieuwere geeft "↑" op het icoon en een melding bovenaan het popupvenster.
 */
async function refreshLatestVersion() {
  try {
    const res = await fetch(`${await serverUrl()}/extensies/versie.json`, { credentials: "omit", cache: "no-store" });
    const data = res.ok ? await res.json() : null;
    if (data && /^\d+\.\d+\.\d+$/.test(data.version || "") && data.version !== (await local.get("latestVersion"))) {
      await local.set("latestVersion", data.version);
      if (typeof refreshActiveBadges === "function") await refreshActiveBadges();
    }
  } catch {
    /* nog niet ingesteld, of een oudere VaultX zonder downloads: geen melding */
  }
}

/** De nieuwere versie die VaultX aanbiedt, of null (ook na het bijwerken zelf). */
async function updateAvailable() {
  const latest = (await local.get("latestVersion")) || "";
  return newer(latest, ext.runtime.getManifest().version) ? latest : null;
}

/** SSO-beheer: per app het kluisitem dat je in VaultX koos (enkel hosts en ids). */
async function refreshAutofillAccounts() {
  try {
    const data = await api("GET", "/api/vaultx/autofill-accounts");
    await local.set("autofillAccounts", data.accounts || []);
  } catch {
    /* oudere VaultX zonder deze route */
  }
}

/** Het kluisitem dat VaultX (SSO-beheer) voor deze pagina vastlegde, of null. */
async function accountFor(url) {
  return VXMatch.accountFor(await local.get("autofillAccounts"), url);
}

/**
 * Items voor deze pagina. Eerst de gewone regels (URI van het item, met je equivalente domeinen); past er geen, dan het
 * autofill-account uit SSO-beheer, en is dit een LDAP-app, je Authentik-login (items met "vx:ldap").
 */
async function candidatesFor(all, url, stage) {
  const direct = VXMatch.matchingItems(all, url, await local.get("domains"));
  if (direct.length) return { candidates: direct, ldap: false };
  const account = await accountFor(url);
  const chosen = account ? all.filter((i) => i.id === account) : [];
  if (chosen.length || stage === "totp") return { candidates: chosen, ldap: false };
  if (!VXMatch.onLdapHost(await local.get("ldapHosts"), url)) return { candidates: [], ldap: false };
  return { candidates: all.filter((i) => i.ldap), ldap: true };
}

/** Versie van de lokale kopie: elke sync en elke wijziging vanuit de extensie maakt een nieuwe. */
function vaultRev(vault) {
  return `${vault?.syncedAt ?? 0}|${vault?.rev ?? 0}`;
}

/** { orgId: sleutel } van je gedeelde kluizen (je private key opent ze). */
async function orgKeysFor(vault, key) {
  const rev = `${vault?.privateKey || ""}|${(vault?.organizations || []).map((o) => `${o.id}:${o.key}`).join(",")}`;
  if (orgKeyCache && orgKeyCache.rev === rev) return orgKeyCache.keys;
  const keys = await VXVault.orgKeys({ organizations: vault?.organizations || [], privateKey: vault?.privateKey }, key);
  orgKeyCache = { rev, keys };
  return keys;
}

/** Login-items om in te vullen, ook die van je gedeelde kluizen. Niet die in de prullenbak. */
async function items() {
  const key = await userKey();
  if (!key) return null;
  try {
    const vault = await local.get("vault");
    const rev = vaultRev(vault);
    if (cache && cache.rev === rev) return cache.items;
    const keys = await orgKeysFor(vault, key);
    const out = [];
    for (const raw of vault?.ciphers || []) {
      if (raw.type !== 1 || raw.deletedDate || raw.archivedDate) continue;
      try {
        const item = await VXBw.decryptLogin(raw, VXVault.baseKey(raw.organizationId, key, keys));
        if (item) out.push(item);
      } catch {
        /* item met een kapotte sleutel of een gedeelde kluis die niet opengaat: overslaan */
      }
    }
    cache = { rev, items: out };
    return out;
  } finally {
    key.fill(0);
  }
}

// ------------------------------------------------------------------ live sync (SignalR, json)

let hub = null;
let hubRetry = 0;

async function connectHub() {
  if (hub || !(await local.get("auth"))) return;
  let token;
  try {
    token = await accessToken();
  } catch {
    return;
  }
  let ws;
  try {
    const url = (await serverUrl()).replace(/^http/, "ws") + `/notifications/hub?access_token=${encodeURIComponent(token)}`;
    ws = new WebSocket(url);
  } catch {
    return; // geen (veilig) adres of geen WebSocket
  }
  hub = ws;
  ws.onopen = () => ws.send('{"protocol":"json","version":1}\x1e');
  ws.onmessage = (ev) => {
    hubRetry = 0;
    for (const part of String(ev.data).split("\x1e")) {
      if (!part.trim()) continue;
      let msg;
      try {
        msg = JSON.parse(part);
      } catch {
        continue;
      }
      if (msg.type === 1 && Array.isArray(msg.arguments)) {
        const type = msg.arguments[0]?.Type;
        if (type === 11) signedOut(); // LogOut: dit apparaat werd afgemeld
        else sync().catch(() => undefined);
      } else if (msg.type === 6) {
        ws.send('{"type":6}\x1e');
      }
    }
  };
  ws.onclose = () => {
    hub = null;
    hubRetry = Math.min(hubRetry + 1, 6);
    ext.alarms.create("hub", { delayInMinutes: Math.max(0.5, 2 ** hubRetry / 4) });
  };
}

function disconnectHub() {
  if (hub) {
    hub.onclose = null;
    hub.close();
    hub = null;
  }
}

// ------------------------------------------------------------------ frames controleren

/**
 * Zit dit frame in een pagina van dezelfde origin, tot bovenaan? De browser geeft de URL van
 * elk frame; de pagina kan daar niet over liegen. Een frame van een andere origin (of een
 * pagina die zelf in een vreemd iframe zit) krijgt nooit iets.
 */
async function frameIsTrusted(sender) {
  const origin = VXMatch.originOf(sender.url);
  if (!origin || !sender.tab) return false;
  if (VXMatch.originOf(sender.tab.url) !== origin) return false;
  if (!sender.frameId) return true;
  if (!ext.webNavigation?.getAllFrames) return false;
  const frames = await ext.webNavigation.getAllFrames({ tabId: sender.tab.id });
  const byId = new Map((frames || []).map((f) => [f.frameId, f]));
  let f = byId.get(sender.frameId);
  for (let guard = 0; f && guard < 50; guard++) {
    if (f.frameId === 0) return VXMatch.originOf(f.url) === origin;
    if (VXMatch.originOf(f.url) !== origin) return false;
    f = byId.get(f.parentFrameId);
  }
  return false;
}

// ------------------------------------------------------------------ invullen

// Recente automatische verzendingen: per tabblad, site en stap. Komt hetzelfde formulier
// binnen 30 seconden terug, dan lukte de login niet: niet opnieuw proberen.
const submits = new Map();
const pending = new Map(); // tabId -> itemId dat de gebruiker in het popupvenster koos

// Per tabblad, site en stap (niet per pad: na een fout wachtwoord staat het formulier vaak op
// een ander pad, zoals /login na een POST).
function pageKey(sender, stage) {
  return `${sender.tab.id}|${new URL(sender.url).origin}|${stage}`;
}

// Instellingen (popupvenster > Instellingen), met hun toegelaten waarden. sync: gaat met het
// VaultX-profiel mee naar je andere browsers; de rest geldt per browser.
//   autofill              op een site zonder eigen keuze automatisch invullen (aan) of pas na een klik
//                         op het VaultX-icoon in het veld (uit). Standaard uit sinds 0.9.10 (Invuller
//                         ronde 2, 14/12, punt 1): wat ingevuld staat, kan een script op de pagina lezen.
//                         Per site te kiezen (siteFill, popupvenster > Tab of het keuzemenu)
//   autoEnter             na het invullen zelf op Enter drukken (standaard aan)
//   notices               meldingen in de pagina (bv. "inloggen lukte niet"). Standaard uit (Jonas
//                         7/12): meldingen gaan straks via ntfy; een mislukte login staat ook zonder
//                         melding op Mijn kluis
//   profileSync           VaultX-profiel (bladwijzers en instellingen syncen), per browser
//   barSync               bladwijzerbalk als collectie in Links (plugin links-bladwijzerbalk, bg/bar.js),
//                         per browser. Aan = het profiel synct de balk niet meer
//   language, theme       taal (auto = die van de browser) en kleuren
//   lockAfter, lockAction vergrendelen na zoveel minuten zonder activiteit (-1 = als de browser sluit,
//                         -2 = als de computer vergrendelt), en dan vergrendelen of afmelden.
//                         Standaard 1 uur (tot 0.9.7: 12 uur; Invuller ronde 2, 14/12)
//   clearClipboard        klembord leegmaken na zoveel seconden (0 = nooit). Standaard 30 s (tot 0.9.7:
//                         nooit; Invuller ronde 2, 14/12)
//   showIcons             website-iconen (van je eigen VaultX) in de lijst
//   showCardsOnTab, showIdentitiesOnTab   kaarten en identiteiten op het tabblad Tab
//   askAdd, askUpdate     na een login die je zelf typte: voorstellen om ze op te slaan, of het
//                         wachtwoord van het item bij te werken (badge en kaart op Tab)
//   askInPage             die vraag ook in de pagina zelf ("Opslaan in VaultX?"), na een geslaagde
//                         login (Jonas 8/12). Staat los van notices: geen melding maar een vraag
//   badgeCount            aantal passende logins op het icoon van de extensie
//   contextMenu           VaultX in het contextmenu (rechtermuisknop)
//   passkeys              aanmelden met een passkey uit de kluis (bg/passkey.js; ook plugin passkeys
//                         moet in VaultX aan staan). Uit in één van beide als ook de Bitwarden-extensie
//                         in deze browser passkeys gebruikt
//   healthWarnings        na het invullen melden dat het wachtwoord gelekt, zwak of hergebruikt is,
//                         met Wachtwoord wijzigen (bg/gezondheid.js)
//   phishWarnings         waarschuwen als je een kluiswachtwoord zelf intypt op een andere site
//                         (bg/phishing.js)
const SETTINGS = {
  autofill: { type: "bool", def: false, sync: true },
  autoEnter: { type: "bool", def: true, sync: true },
  notices: { type: "bool", def: false, sync: true },
  profileSync: { type: "bool", def: false },
  barSync: { type: "bool", def: false },
  language: { type: ["auto", "nl", "en"], def: "auto", sync: true },
  theme: { type: ["system", "light", "dark"], def: "system", sync: true },
  lockAfter: { type: [1, 5, 15, 30, 60, 240, 720, -1, -2], def: 60 },
  lockAction: { type: ["lock", "logout"], def: "lock" },
  clearClipboard: { type: [0, 10, 20, 30, 60, 120, 300], def: 30, sync: true },
  showIcons: { type: "bool", def: true, sync: true },
  showCardsOnTab: { type: "bool", def: true, sync: true },
  showIdentitiesOnTab: { type: "bool", def: true, sync: true },
  askAdd: { type: "bool", def: true, sync: true },
  askUpdate: { type: "bool", def: true, sync: true },
  askInPage: { type: "bool", def: true, sync: true },
  badgeCount: { type: "bool", def: true, sync: true },
  contextMenu: { type: "bool", def: true, sync: true },
  passkeys: { type: "bool", def: true, sync: true },
  healthWarnings: { type: "bool", def: true, sync: true },
  phishWarnings: { type: "bool", def: true, sync: true },
};
const DEFAULT_SETTINGS = Object.fromEntries(Object.entries(SETTINGS).map(([k, v]) => [k, v.def]));
const SYNCED_SETTINGS = Object.keys(SETTINGS).filter((k) => SETTINGS[k].sync);

function validSetting(key, value) {
  const spec = SETTINGS[key];
  if (!spec) return false;
  return spec.type === "bool" ? typeof value === "boolean" : spec.type.includes(value);
}

/**
 * Instellingen van een beheerder (Chrome/Edge: policy 3rdparty, Firefox: policies.json 3rdparty;
 * schema in managed_schema.json). Bedoeld voor een vooraf ingerichte browser, zoals de latere
 * media-plugin "Browser": server, email en de instellingen hieronder liggen dan vast.
 */
async function managedConfig() {
  try {
    return (await ext.storage.managed?.get(null)) || {};
  } catch {
    return {}; // geen policy (Firefox gooit dan een fout)
  }
}

let settingsCache = null;
ext.storage.onChanged.addListener((changes, area) => {
  if (area === "managed" || (area === "local" && changes.settings)) settingsCache = null;
});

/** De instellingen: standaard, dan wat je koos, dan wat een beheerder vastlegde (locked). */
function settings() {
  if (!settingsCache) {
    settingsCache = (async () => {
      const managed = await managedConfig();
      const stored = (await local.get("settings")) || {};
      const out = { ...DEFAULT_SETTINGS };
      const locked = [];
      for (const k of Object.keys(SETTINGS)) {
        if (validSetting(k, stored[k])) out[k] = stored[k];
        if (validSetting(k, managed[k])) {
          out[k] = managed[k];
          locked.push(k);
        }
      }
      return { ...out, locked };
    })();
  }
  return settingsCache;
}

/** De taal van de achtergrond (meldingen, contextmenu) volgens de instellingen. */
async function applyLanguage() {
  VXI18n.setLang(VXI18n.detect((await settings()).language));
}

/** Logboek per instelling ({ v, at }) voor het VaultX-profiel: de laatste wijziging wint. */
async function settingsLog() {
  let log = await local.get("settingsLog");
  if (!log) {
    // Eerste keer: wat er nu is, met tijd 0 (VaultX wint als een andere browser al iets koos).
    log = {};
    const cur = (await local.get("settings")) || {};
    for (const k of SYNCED_SETTINGS) if (validSetting(k, cur[k])) log[`set:${k}`] = { v: cur[k], at: 0 };
    for (const [origin, id] of Object.entries((await local.get("preferred")) || {})) log[`pref:${origin}`] = { v: id, at: 0 };
    for (const [origin, mode] of Object.entries((await local.get("siteFill")) || {})) log[`fill:${origin}`] = { v: mode, at: 0 };
    await local.set("settingsLog", log);
  }
  return log;
}

async function logSetting(key, value) {
  const log = await settingsLog();
  log[key] = { v: value, at: Date.now() };
  // Hoogstens 1000 sites per soort in het logboek (ook vergeten keuzes): de oudste eerst weg.
  for (const kind of ["pref:", "fill:"]) {
    const keys = Object.keys(log).filter((k) => k.startsWith(kind)).sort((a, b) => log[a].at - log[b].at);
    for (const k of keys.slice(0, Math.max(0, keys.length - 1000))) delete log[k];
  }
  await local.set("settingsLog", log);
  scheduleProfile();
}

// Per site het item dat je koos (keuzemenu of popupvenster): volgende keer vult de extensie dat
// zelf in, ook als er meerdere items passen. Enkel id's, per origin; hoogstens 500 sites.
const PREFERRED_MAX = 500;
async function preferredFor(url) {
  // Het account dat je in VaultX (SSO-beheer) voor deze app instelde, wint van een keuze hier.
  const account = await accountFor(url);
  if (account) return account;
  const map = (await local.get("preferred")) || {};
  return map[VXMatch.originOf(url)] || null;
}
async function rememberChoice(url, itemId) {
  const origin = VXMatch.originOf(url);
  if (!origin) return;
  const map = (await local.get("preferred")) || {};
  delete map[origin];
  map[origin] = itemId;
  const keys = Object.keys(map);
  for (const k of keys.slice(0, Math.max(0, keys.length - PREFERRED_MAX))) delete map[k];
  await local.set("preferred", map);
  await logSetting(`pref:${origin}`, itemId);
}
async function forgetSite(tabId) {
  const tab = await ext.tabs.get(tabId);
  const origin = tab?.url ? VXMatch.originOf(tab.url) : null;
  const map = (await local.get("preferred")) || {};
  if (origin && map[origin]) {
    delete map[origin];
    await local.set("preferred", map);
    await logSetting(`pref:${origin}`, null);
  }
  return { ok: true };
}

// Per site (origin): automatisch invullen ("auto") of pas na een klik op het VaultX-icoon in het veld
// ("click"), Invuller ronde 2 (14/12, punt 1). Zonder eigen keuze geldt Instellingen > Invullen >
// "Op nieuwe sites automatisch invullen" (standaard uit). Hoogstens 500 sites, gaat mee met het
// VaultX-profiel (fill:<origin> in het logboek).
const SITE_FILL_MAX = 500;
async function siteMode(url) {
  const origin = VXMatch.originOf(url);
  const own = origin ? ((await local.get("siteFill")) || {})[origin] : undefined;
  if (own === "auto" || own === "click") return { origin, mode: own, own: true };
  return { origin, mode: (await settings()).autofill ? "auto" : "click", own: false };
}
async function setSiteMode(origin, mode) {
  if (!origin) return;
  const keep = mode === "auto" || mode === "click";
  const map = (await local.get("siteFill")) || {};
  delete map[origin];
  if (keep) map[origin] = mode;
  const keys = Object.keys(map);
  for (const k of keys.slice(0, Math.max(0, keys.length - SITE_FILL_MAX))) delete map[k];
  await local.set("siteFill", map);
  await logSetting(`fill:${origin}`, keep ? mode : null);
}

/** Popupvenster (Tab): de keuze voor de site in dit tabblad. */
async function tabSiteMode(tabId) {
  const tab = await ext.tabs.get(tabId);
  const url = tab?.url && VXMatch.parse(tab.url) ? tab.url : null;
  if (!url) return { origin: null };
  return { ...(await siteMode(url)), host: new URL(url).host };
}
async function setTabSiteMode({ tabId, mode }) {
  const tab = await ext.tabs.get(tabId);
  const origin = tab?.url ? VXMatch.originOf(tab.url) : null;
  await setSiteMode(origin, mode);
  return tabSiteMode(tabId);
}
/** Instellingen > Keuze per site: alle sites met een eigen keuze. */
async function siteModes() {
  const map = (await local.get("siteFill")) || {};
  return { sites: Object.entries(map).map(([origin, mode]) => ({ origin, mode })).sort((a, b) => a.origin.localeCompare(b.origin)) };
}
async function forgetSiteMode({ origin }) {
  if (typeof origin === "string" && ((await local.get("siteFill")) || {})[origin]) await setSiteMode(origin, null);
  return siteModes();
}

function publicItem(i) {
  return { id: i.id, name: i.name || t("(zonder naam)"), username: i.username };
}

/** Het keuzemenu: het item dat je op deze site koos bovenaan, de rest op naam. */
function menuItems(candidates, preferredId) {
  const choices = candidates.filter((i) => !i.reprompt).map(publicItem);
  choices.sort(
    (a, b) =>
      Number(b.id === preferredId) - Number(a.id === preferredId) ||
      a.name.localeCompare(b.name, "nl") ||
      (a.username || "").localeCompare(b.username || "", "nl"),
  );
  return choices;
}

async function credentialsFor(item, stage, ldap = false) {
  if (stage === "totp") {
    const t = await VXTotp.totpCode(item.totp);
    return t ? { totp: t.code } : null;
  }
  if (stage === "username") return { username: item.username, password: undefined };
  let password = item.password;
  if (ldap && item.ldapMfa === "code" && item.totp) {
    const t = await VXTotp.totpCode(item.totp);
    password = VXMatch.ldapPassword(item.password, t?.code);
  }
  return { username: item.username, password };
}

/** Mislukte login onthouden; telt niet meer zodra het item gewijzigd is (ander wachtwoord). */
async function recordFailure(item, sender) {
  const failures = (await local.get("failures")) || {};
  failures[item.id] = { host: new URL(sender.url).host, at: Date.now(), revision: item.revisionDate };
  await local.set("failures", failures);
  await reportFill(item, sender, "failed");
}

// ------------------------------------------------------------------ inzicht (Mijn kluis)

const FILL_LOG_MAX = 500;
let flushTimer = null;

/**
 * Onthouden dat een item ingevuld werd (of dat de login daarna mislukte), voor het overzicht op
 * Mijn kluis. Enkel het id van het item en de host van de pagina, nooit inhoud.
 */
async function reportFill(item, sender, kind) {
  const log = (await local.get("fillLog")) || [];
  log.push({ item_id: item.id, host: new URL(sender.url).host, kind, at: new Date().toISOString() });
  await local.set("fillLog", log.slice(-FILL_LOG_MAX));
  clearTimeout(flushTimer);
  flushTimer = setTimeout(() => flushFills().catch(() => undefined), 2000);
}

/** Naar VaultX sturen; lukt dat niet (VaultX plat), dan bij de volgende synchronisatie. */
async function flushFills() {
  const log = (await local.get("fillLog")) || [];
  if (!log.length || !(await local.get("auth"))) return;
  const batch = log.slice(0, 200);
  try {
    await api("POST", "/api/vaultx/fill-events", { events: batch });
  } catch (err) {
    // Een oude server zonder deze route of een geweigerde melding: niet blijven proberen.
    if (!(err instanceof ApiError) || err.status === 401 || err.status >= 500) throw err;
  }
  const rest = ((await local.get("fillLog")) || []).slice(batch.length);
  await local.set("fillLog", rest);
}

/** De content script meldt een loginformulier (stap username, password of totp). */
async function onForm(msg, sender) {
  if (!(await frameIsTrusted(sender))) return { mode: "none", reason: "frame" };
  return { ...(await formAnswer(msg, sender)), lang: VXI18n.getLang() };
}

async function formAnswer(msg, sender) {
  let all = await items();
  if (!all && (await unlockWithAuthentik())) all = await items();
  if (!all) return { mode: "locked" };
  const stage = msg.stage;
  let { candidates, ldap } = await candidatesFor(all, sender.url, stage);
  if (stage === "totp") candidates = candidates.filter((i) => i.totp && VXTotp.parseTotp(i.totp));
  if (!candidates.length) return { mode: "none" };

  // Gekozen in het popupvenster of het keuzemenu: dat item, zonder de automatische regels (een
  // item met "master password opnieuw vragen" enkel na het master password in het popupvenster).
  // Een veld waarin al iets staat (passive): nooit invullen, hoogstens het icoon tonen.
  const chosen = msg.passive ? null : pending.get(sender.tab.id);
  if (chosen) {
    const item = candidates.find((i) => i.id === chosen.itemId);
    if (item && Date.now() - chosen.at < 60_000) {
      pending.delete(sender.tab.id);
      return fillAnswer(item, stage, sender, true, ldap, chosen.verified === true);
    }
  }

  const key = pageKey(sender, stage);
  const last = submits.get(key);
  if (last && Date.now() - last.at < SUBMIT_PAUSE_MS) {
    // Hetzelfde formulier kwam terug na onze verzending: de login lukte niet.
    const item = candidates.find((i) => i.id === last.itemId);
    if (item && stage !== "totp") await recordFailure(item, sender);
    return { mode: "failed", item: item ? publicItem(item) : null, notify: (await settings()).notices === true };
  }

  const preferred = await preferredFor(sender.url);
  const site = await siteMode(sender.url);
  if ((site.mode === "click" || msg.passive) && !msg.explicit) {
    // Pas na een klik (Invuller ronde 2, punt 1): het VaultX-icoon in het veld, het keuzemenu pas
    // als je erop klikt. Tot dan staat er niets in de pagina dat een script daar kan lezen.
    const items = menuItems(candidates, preferred);
    return items.length ? { mode: "icon", items, offerAuto: site.mode === "click" } : { mode: "none", reason: "reprompt" };
  }
  const pick = VXMatch.autoPick(candidates, preferred);
  if (pick) return fillAnswer(pick, stage, sender, false, ldap);
  // Meerdere passende items (of items die niet automatisch mogen): het keuzemenu bij het veld.
  return { mode: "choose", items: menuItems(candidates, preferred) };
}

async function fillAnswer(item, stage, sender, chosenByUser, ldap = false, verified = false) {
  if (item.reprompt && !verified) return { mode: "none", reason: "reprompt" };
  const creds = await credentialsFor(item, stage, ldap);
  if (!creds) return { mode: "none" };
  const submit = VXMatch.shouldSubmit(item, await settings());
  if (chosenByUser && !item.reprompt) await rememberChoice(sender.url, item.id);
  if (submit) submits.set(pageKey(sender, stage), { at: Date.now(), itemId: item.id });
  await reportFill(item, sender, "fill");
  touch().catch(() => undefined);
  // Gelekt, zwak of hergebruikt: een melding met Wachtwoord wijzigen (bg/gezondheid.js), na het invullen.
  if (stage !== "totp" && typeof healthAfterFill === "function") setTimeout(() => healthAfterFill(item, sender).catch(() => undefined), 300);
  return { mode: "fill", item: publicItem(item), creds, submit, chosenByUser };
}

/** Keuzemenu: de gebruiker koos een item voor dit formulier. */
async function onChoose(msg, sender) {
  if (!(await frameIsTrusted(sender))) return { mode: "none" };
  const all = await items();
  if (!all) return { mode: "locked" };
  const { candidates, ldap } = await candidatesFor(all, sender.url, msg.stage);
  const item = candidates.find((i) => i.id === msg.itemId);
  if (!item) return { mode: "none" };
  // "Voortaan automatisch invullen op deze site" aangevinkt in het keuzemenu.
  if (msg.auto === true) await setSiteMode(VXMatch.originOf(sender.url), "auto");
  return { ...(await fillAnswer(item, msg.stage, sender, true, ldap)), lang: VXI18n.getLang() };
}

// ------------------------------------------------------------------ popupvenster

/** true als versie a nieuwer is dan b ("0.5.1" > "0.5.0"). */
function newer(a, b) {
  const pa = String(a).split(".").map(Number);
  const pb = String(b).split(".").map(Number);
  if (pa.length !== 3 || pa.some(Number.isNaN)) return false;
  for (let i = 0; i < 3; i++) if (pa[i] !== pb[i]) return pa[i] > pb[i];
  return false;
}

async function status() {
  const managed = await managedConfig();
  const cfg = { server: managed.server || "", email: managed.email || "", ...((await local.get("cfg")) || {}) };
  const auth = await local.get("auth");
  const vault = await local.get("vault");
  let unlocked = Boolean(await userKey());
  if (!unlocked && auth) unlocked = await unlockWithAuthentik({ force: true });
  const du = await local.get("deviceUnlock");
  const keyHere = Boolean(du) && (await hasDeviceKey());
  const info = await local.get("deviceUnlockInfo");
  const u = await session.get("unlock");
  return {
    authentik: {
      registered: keyHere,
      // Na een herstart van de browser: Authentik opent pas weer na het master password of de pincode.
      afterRestart: Boolean(du) && !keyHere,
      message: info?.code === "no-session" ? t("niet aangemeld bij VaultX via Authentik. Meld je aan en ontgrendel opnieuw.") : known(info?.message || null),
      via: u?.via || null,
    },
    lockReason: unlocked ? null : known((await session.get("lockReason")) || null),
    // Afgemeld door VaultX (bv. na een sleutelrotatie): het aanmeldscherm zegt waarom.
    signedOut: auth ? null : known((await session.get("signedOut")) || null),
    manualLock: !unlocked && Boolean(await session.get("manualLock")),
    pin: typeof pinStatus === "function" ? await pinStatus() : { set: false, usable: false },
    // Ontgrendelen met vingerafdruk, Windows Hello of Touch ID (bg/biometrie.js).
    bio: typeof bioStatus === "function" ? await bioStatus() : { set: false, usable: false },
    configured: Boolean(auth),
    server: cfg.server || "",
    serverLocked: Boolean(managed.server),
    email: cfg.email || "",
    unlocked,
    syncedAt: vault?.syncedAt ?? null,
    count: (vault?.ciphers || []).filter((c) => !c.deletedDate).length,
    logins: (vault?.ciphers || []).filter((c) => c.type === 1 && !c.deletedDate).length,
    // Plugin links aan in VaultX: de knop "Bewaren in Links" op Tab (popup/links.js).
    links: ((await local.get("plugins")) || []).includes("links"),
    version: ext.runtime.getManifest().version,
    latestVersion: await updateAvailable(),
  };
}

async function tabItems(tabId) {
  const tab = await ext.tabs.get(tabId);
  const all = await items();
  if (!all || !tab?.url) return [];
  const { candidates } = await candidatesFor(all, tab.url, "password");
  const preferred = candidates.length > 1 ? await preferredFor(tab.url) : null;
  return candidates.map((i) => ({
    ...publicItem(i),
    reprompt: i.reprompt,
    preferred: i.id === preferred,
    hasPassword: Boolean(i.password),
    hasTotp: Boolean(i.totp),
  }));
}

/**
 * Popup: "Invullen" voor een item op het huidige tabblad. Een item met "master password opnieuw
 * vragen" enkel met het juiste master password (vx-fill-tab met password).
 */
async function fillTab(tabId, itemId, password) {
  const raw = ((await local.get("vault"))?.ciphers || []).find((c) => c.id === itemId);
  let verified = false;
  if (raw?.reprompt === 1) {
    if (!(await checkReprompt(raw, password))) return { needPassword: true };
    verified = true;
  }
  pending.set(tabId, { itemId, at: Date.now(), verified });
  try {
    await ext.tabs.sendMessage(tabId, { type: "vx-fill-now" }, { frameId: 0 });
  } catch {
    /* geen content script (bv. interne pagina) */
  }
  return { ok: true };
}

// ------------------------------------------------------------------ VaultX-profiel
//
// Bladwijzers (balk, andere, mobiel, Firefox-menu) en de instellingen van de extensie syncen met
// VaultX (plugin vaultx-profiel), per browser aan te zetten in het popupvenster. VaultX is de bron:
// elke ronde haalt de extensie de laatste versie op, voegt drieweg samen met wat deze browser de
// vorige keer afsprak (lib/profile.js), past het resultaat toe in de browser en schrijft een
// nieuwe versie als er iets veranderde. Alles gaat gecomprimeerd en versleuteld met de user key;
// VaultX ziet enkel een blob. Wil deze browser veel bladwijzers tegelijk weghalen (bv. een leeg
// profiel), dan wacht de extensie op een bevestiging in het popupvenster.

const PROFILE_HOLD_MIN = 20; // vanaf zoveel weg te halen bladwijzers ...
const PROFILE_HOLD_SHARE = 0.5; // ... en minder dan de helft over: eerst bevestigen
let profileRunning = null;
let applyingBookmarks = false;
let bookmarkEdits = 0; // wijzigingen door de gebruiker (niet door de extensie zelf)

function browserFamily() {
  return browserName() === "firefox" ? "firefox" : "chromium";
}

function scheduleProfile(minutes = 0.5) {
  ext.alarms.create("profile", { delayInMinutes: minutes });
}

/**
 * Bladwijzers zijn een optionele toestemming (Invuller ronde 2, punt 6): de extensie vraagt ze pas
 * als je het VaultX-profiel aanzet. Zonder die toestemming synct het profiel enkel de instellingen.
 * Firefox voor Android kent geen bladwijzers voor extensies.
 */
async function bookmarksSupported() {
  try {
    return (await ext.runtime.getPlatformInfo()).os !== "android";
  } catch {
    return true;
  }
}

async function profileStatus() {
  const cfg = await settings();
  const st = (await local.get("profile")) || {};
  const tree = ext.bookmarks ? VXProfile.readTree(await ext.bookmarks.getTree()) : {};
  return {
    on: cfg.profileSync === true,
    locked: cfg.locked.includes("profileSync"),
    available: Boolean(ext.bookmarks) || (await bookmarksSupported()),
    // Toestemming voor de bladwijzers gegeven (anders enkel de instellingen).
    bookmarksAllowed: Boolean(ext.bookmarks),
    syncedAt: st.syncedAt || null,
    revision: st.revision || {},
    error: st.error || null,
    errorCode: st.errorCode || null,
    hold: st.hold || null,
    bookmarks: VXProfile.countTree(tree),
    skipped: (st.failed || []).length,
  };
}

async function saveProfileState(st) {
  await local.set("profile", st);
  return st;
}

/** De instellingen uit het samengevoegde logboek in deze browser zetten. */
async function applySettingsLog(log) {
  const cur = (await local.get("settings")) || {};
  const next = { ...cur };
  for (const k of SYNCED_SETTINGS) {
    const e = log[`set:${k}`];
    if (e && validSetting(k, e.v)) next[k] = e.v;
  }
  const prefs = Object.entries(log)
    .filter(([k, e]) => k.startsWith("pref:") && e && typeof e.v === "string")
    .sort((a, b) => a[1].at - b[1].at)
    .slice(-PREFERRED_MAX);
  const fills = Object.entries(log)
    .filter(([k, e]) => k.startsWith("fill:") && e && (e.v === "auto" || e.v === "click"))
    .sort((a, b) => a[1].at - b[1].at)
    .slice(-SITE_FILL_MAX);
  await local.set("settings", next);
  await local.set("preferred", Object.fromEntries(prefs.map(([k, e]) => [k.slice(5), e.v])));
  await local.set("siteFill", Object.fromEntries(fills.map(([k, e]) => [k.slice(5), e.v])));
  await local.set("settingsLog", log);
}

async function putProfile(section, obj, key, baseRevision) {
  const data = await VXProfile.seal(obj, key, VXBw);
  return api("PUT", `/api/vaultx/profile/${section}`, { data, base_revision: baseRevision });
}

/**
 * Eén ronde. opts.confirm: een grote verwijdering toch doorvoeren. opts.fromVaultX: de basis
 * vergeten en opnieuw samenvoegen (haalt wat in VaultX staat terug in deze browser).
 * opts.overwrite: wat in deze browser staat wordt de nieuwe versie (ook als VaultX onleesbaar is).
 */
async function profileSync(opts = {}) {
  if (profileRunning) return profileRunning;
  profileRunning = (async () => {
    for (let attempt = 0; attempt < 3; attempt++) {
      try {
        return await profileRound(opts);
      } catch (e) {
        if (e.status !== 409) throw e; // een andere browser was net sneller: opnieuw
      }
    }
    throw new Error(t("VaultX-profiel: te veel gelijktijdige wijzigingen, probeer zo opnieuw"));
  })();
  try {
    return await profileRunning;
  } catch (e) {
    const st = (await local.get("profile")) || {};
    await saveProfileState({ ...st, error: e.message || String(e), errorCode: e.code || null });
    throw e;
  } finally {
    profileRunning = null;
  }
}

async function profileRound(opts) {
  const cfg = await settings();
  if (!cfg.profileSync) return profileStatus();
  const key = await userKey();
  if (!key) return profileStatus();
  const st = { ...((await local.get("profile")) || {}) };
  let data;
  try {
    data = await api("GET", "/api/vaultx/profile");
  } catch (e) {
    if (e.status === 404) {
      await saveProfileState({ ...st, error: t("VaultX-profiel staat uit in VaultX (Instellingen > Plugins)."), errorCode: "plugin-off" });
      return profileStatus();
    }
    throw e;
  }
  const remote = Object.fromEntries((data.sections || []).map((x) => [x.section, x]));
  const open = async (section) => {
    if (!remote[section]) return null;
    try {
      return await VXProfile.unseal(remote[section].data, key, VXBw);
    } catch {
      return undefined; // niet te lezen (andere sleutel?)
    }
  };
  const revision = { ...(st.revision || {}) };

  // --- bladwijzers
  if (ext.bookmarks) {
    const rb = await open("bladwijzers");
    if (rb === undefined && !opts.overwrite) {
      const err = new Error(t("De bladwijzers in VaultX zijn niet te lezen met deze kluis. Kies 'Deze browser naar VaultX schrijven' om opnieuw te beginnen."));
      err.code = "unreadable";
      throw err;
    }
    const remoteRev = remote.bladwijzers ? remote.bladwijzers.revision : 0;
    const remoteTree = (rb && rb.roots) || {};
    const edits = bookmarkEdits;
    const tree = await ext.bookmarks.getTree();
    const localTree = VXProfile.readTree(tree);
    // De balk synct bg/bar.js met Links (plugin links-bladwijzerbalk): het profiel laat hem dan staan
    // (in VaultX blijft de laatste versie van de balk, voor browsers zonder die instelling).
    const skip = cfg.barSync ? ["balk"] : [];
    for (const kind of skip) delete localTree[kind];
    const ok = VXProfile.supported(browserFamily(), st.failed);
    const base = opts.overwrite ? remoteTree : opts.fromVaultX ? null : (st.base && st.base.bladwijzers) || null;
    const merged = VXProfile.mergeTree(base, localTree, remoteTree, ok);
    const before = VXProfile.countTree(remoteTree);
    const after = VXProfile.countTree(merged);
    if (remoteRev && !opts.confirm && !opts.fromVaultX && before - after >= PROFILE_HOLD_MIN && after < before * PROFILE_HOLD_SHARE) {
      await saveProfileState({ ...st, hold: { removed: before - after, total: before }, error: null });
      return profileStatus();
    }
    const visibleNow = JSON.stringify(Object.fromEntries(Object.keys(localTree).map((k) => [k, VXProfile.visible(localTree[k], ok)])));
    const visibleWanted = JSON.stringify(Object.fromEntries(Object.keys(localTree).map((k) => [k, VXProfile.visible(merged[k], ok)])));
    if (visibleNow !== visibleWanted) {
      if (bookmarkEdits !== edits) return profileRound(opts); // je wijzigde net iets: opnieuw lezen
      applyingBookmarks = true;
      try {
        const failed = await VXProfile.applyTree(ext.bookmarks, tree, merged, ok, skip);
        if (failed.length) st.failed = [...new Set([...(st.failed || []), ...failed])].slice(-500);
      } finally {
        applyingBookmarks = false;
      }
    }
    if (!remote.bladwijzers || JSON.stringify(merged) !== JSON.stringify(remoteTree)) {
      const res = await putProfile("bladwijzers", { v: 1, roots: merged }, key, remoteRev);
      revision.bladwijzers = res.revision;
    } else {
      revision.bladwijzers = remoteRev;
    }
    st.base = { ...(st.base || {}), bladwijzers: merged };
  }

  // --- instellingen (laatste wijziging per instelling wint)
  const rs = await open("instellingen");
  if (rs !== undefined || opts.overwrite) {
    const remoteLog = (rs && rs.values) || {};
    const merged = VXProfile.mergeSettings(await settingsLog(), opts.overwrite ? {} : remoteLog);
    await applySettingsLog(merged);
    const remoteRev = remote.instellingen ? remote.instellingen.revision : 0;
    if (!remote.instellingen || JSON.stringify(merged) !== JSON.stringify(remoteLog)) {
      const res = await putProfile("instellingen", { v: 1, values: merged }, key, remoteRev);
      revision.instellingen = res.revision;
    } else {
      revision.instellingen = remoteRev;
    }
  }

  await saveProfileState({ ...st, revision, hold: null, error: null, errorCode: null, syncedAt: Date.now() });
  return profileStatus();
}

async function profileVersions(section) {
  const data = await api("GET", `/api/vaultx/profile/${encodeURIComponent(section)}/versions`);
  return data.versions || [];
}

/**
 * Een bewaarde versie terugzetten: die wordt de nieuwe versie in VaultX en in deze browser (je
 * andere browsers volgen bij hun volgende ronde).
 */
async function profileRestore(section, revision) {
  const key = await userKey();
  if (!key) throw new Error(t("Eerst ontgrendelen"));
  const v = await api("GET", `/api/vaultx/profile/${encodeURIComponent(section)}/versions/${Number(revision)}`);
  const content = await VXProfile.unseal(v.data, key, VXBw);
  const cur = await api("GET", "/api/vaultx/profile");
  const latest = (cur.sections || []).find((x) => x.section === section);
  const st = { ...((await local.get("profile")) || {}) };
  if (section === "bladwijzers") {
    const tree = await ext.bookmarks.getTree();
    const ok = VXProfile.supported(browserFamily(), st.failed);
    applyingBookmarks = true;
    try {
      await VXProfile.applyTree(ext.bookmarks, tree, content.roots || {}, ok, (await settings()).barSync ? ["balk"] : []);
    } finally {
      applyingBookmarks = false;
    }
    await putProfile("bladwijzers", { v: 1, roots: content.roots || {} }, key, latest ? latest.revision : 0);
    st.base = { ...(st.base || {}), bladwijzers: content.roots || {} };
  } else {
    const now = Date.now();
    const log = Object.fromEntries(Object.entries(content.values || {}).map(([k, e]) => [k, { v: e.v, at: now }]));
    await applySettingsLog(log);
    await putProfile("instellingen", { v: 1, values: log }, key, latest ? latest.revision : 0);
  }
  await saveProfileState({ ...st, hold: null, error: null, errorCode: null });
  return profileSync();
}

/** Webpagina van VaultX (Browserextensies) vraagt of de extensie er is: enkel op het eigen adres. */
async function hello(sender) {
  const cfg = await local.get("cfg");
  const managed = await managedConfig();
  const server = (cfg && cfg.server) || managed.server;
  let origin = "";
  try {
    origin = new URL(sender.url || "").origin;
  } catch {
    return null;
  }
  if (!server || new URL(server).origin !== origin || sender.frameId !== 0) return null;
  const st = (await local.get("profile")) || {};
  const s = await settings();
  return {
    version: ext.runtime.getManifest().version,
    browser: browserFamily(),
    profile: s.profileSync ? { on: true, syncedAt: st.syncedAt || null } : { on: false },
  };
}

let watchingBookmarks = false;
function watchBookmarks() {
  if (watchingBookmarks || !ext.bookmarks) return;
  watchingBookmarks = true;
  const onBookmarkEdit = () => {
    if (applyingBookmarks) return;
    bookmarkEdits++;
    scheduleProfile();
    if (typeof scheduleBar === "function") scheduleBar();
  };
  for (const ev of ["onCreated", "onRemoved", "onChanged", "onMoved", "onChildrenReordered"]) ext.bookmarks[ev]?.addListener(onBookmarkEdit);
}
watchBookmarks();
// Toestemming voor de bladwijzers net gegeven in het venster: meteen volgen en syncen.
ext.permissions?.onAdded?.addListener((p) => {
  if (!(p.permissions || []).includes("bookmarks")) return;
  watchBookmarks();
  scheduleProfile(0.05);
  if (typeof scheduleBar === "function") scheduleBar(0.05);
});

// ------------------------------------------------------------------ berichten

/** Instellingen wijzigen vanuit het popupvenster (enkel geldige waarden, niet wat vastligt). */
async function setSettings(m) {
  const cur = await settings();
  const next = { ...((await local.get("settings")) || {}) };
  for (const k of Object.keys(SETTINGS)) {
    if (!Object.prototype.hasOwnProperty.call(m.settings || {}, k) || cur.locked.includes(k)) continue;
    if (validSetting(k, m.settings[k])) next[k] = m.settings[k];
  }
  await local.set("settings", next);
  settingsCache = null;
  for (const k of SYNCED_SETTINGS) if (next[k] !== undefined && next[k] !== cur[k]) await logSetting(`set:${k}`, next[k]);
  if (next.profileSync === true && !cur.profileSync) scheduleProfile(0.05);
  if (next.profileSync === false && cur.profileSync) await local.remove("profile"); // opnieuw aan = opnieuw samenvoegen
  if (next.barSync === true && !cur.barSync) scheduleBar(0.05);
  if (next.barSync === false && cur.barSync) await local.remove("bar"); // opnieuw aan = opnieuw samenvoegen
  if (next.language !== cur.language) await applyLanguage();
  if (next.lockAfter !== cur.lockAfter) await scheduleLock();
  vaultChanged();
  return settings();
}

const handlers = {
  // content scripts
  "vx-form": onForm,
  "vx-choose": onChoose,
  // popupvenster (enkel vanuit de extensie zelf)
  "vx-status": () => status(),
  "vx-login": (m) => login(m),
  "vx-unlock": (m) => unlockWithPassword(m.password),
  "vx-lock": () => lock(null, { manual: true }).then(() => ({ ok: true })),
  "vx-logout": () => logout().then(() => ({ ok: true })),
  "vx-sync": () => sync(),
  "vx-unlock-authentik": () => unlockWithAuthentik({ force: true, explicit: true }).then((ok) => ({ ok })),
  "vx-check-authentik": () => checkAuthentikUnlock().then(() => ({ ok: true })),
  "vx-tab-items": (m) => tabItems(m.tabId),
  "vx-fill-tab": (m) => fillTab(m.tabId, m.itemId, m.password),
  "vx-settings": () => settings(),
  "vx-set-settings": (m) => setSettings(m),
  "vx-profile": () => profileStatus(),
  "vx-profile-sync": (m) => profileSync({ confirm: m.confirm === true, fromVaultX: m.fromVaultX === true, overwrite: m.overwrite === true }),
  "vx-profile-versions": (m) => profileVersions(m.section),
  "vx-profile-restore": (m) => profileRestore(m.section, m.revision),
  // content script op de eigen VaultX-pagina (Browserextensies)
  "vx-hello": (m, sender) => hello(sender),
  "vx-forget-site": (m) => forgetSite(m.tabId),
  "vx-site-mode": (m) => tabSiteMode(m.tabId),
  "vx-set-site-mode": (m) => setTabSiteMode(m),
  "vx-site-modes": () => siteModes(),
  "vx-forget-site-mode": (m) => forgetSiteMode(m),
};
// Meer berichten van het popupvenster in bg/kluis.js (die voegt ze hier toe).
const POPUP_ONLY = new Set(["vx-unlock-authentik", "vx-check-authentik", "vx-status", "vx-login", "vx-unlock", "vx-lock", "vx-logout", "vx-sync", "vx-tab-items", "vx-fill-tab", "vx-settings", "vx-set-settings", "vx-forget-site", "vx-site-mode", "vx-set-site-mode", "vx-site-modes", "vx-forget-site-mode", "vx-profile", "vx-profile-sync", "vx-profile-versions", "vx-profile-restore"]);

// Eerst de taal zetten, dan pas berichten beantwoorden.
const ready = applyLanguage().catch(() => undefined);

ext.runtime.onMessage.addListener((msg, sender, reply) => {
  const handler = handlers[msg?.type];
  if (!handler) return false;
  // Het popupvenster is een pagina van de extensie zelf; content scripts hebben de URL van de site.
  const fromExtension = sender.id === ext.runtime.id && String(sender.url || "").startsWith(ext.runtime.getURL(""));
  if (POPUP_ONLY.has(msg.type) !== fromExtension) return false;
  if (!fromExtension && !sender.tab) return false;
  ready
    .then(async () => {
      // Het popupvenster gebruiken telt als activiteit (de vergrendeltimer begint opnieuw).
      if (fromExtension && msg.type !== "vx-status") await touch();
      return handler(msg, sender);
    })
    .then(reply, (err) => reply({ error: err?.message || String(err), status: err?.status }));
  return true;
});

ext.alarms.onAlarm.addListener(async (alarm) => {
  if (alarm.name === "lock") {
    if (await timedOut()) await timeoutLock();
    else await scheduleLock();
  }
  if (alarm.name === "profile" && (await local.get("auth"))) profileSync().catch(() => undefined);
  if (alarm.name === "bar" && (await local.get("auth"))) barSync().catch(() => undefined);
  if (alarm.name === "sync" && (await local.get("auth"))) {
    sync().catch(() => undefined);
    profileSync().catch(() => undefined);
    barSync().catch(() => undefined);
    checkAuthentikUnlock().catch(() => undefined);
    flushFills().catch(() => undefined);
  }
  if (alarm.name === "hub") connectHub();
  if (alarm.name === "version") refreshLatestVersion().catch(() => undefined);
});

// Instellingen > Vergrendelen "als de computer vergrendelt".
ext.idle?.onStateChanged?.addListener(async (state) => {
  if (state === "locked" && (await settings()).lockAfter === LOCK_ON_SYSTEM_LOCK && (await session.get("unlock"))) await timeoutLock();
});

/**
 * Een herhalend alarm, enkel als het er nog niet zo is. Opnieuw aanmaken zet de teller terug, en de
 * service worker start vaak opnieuw (bij elke tab of melding): dan zou het alarm van 6 uur nooit
 * afgaan (client-apps 14/12, punt 1).
 */
async function ensureAlarm(name, minutes) {
  try {
    const current = await ext.alarms.get(name);
    if (current && current.periodInMinutes === minutes) return;
  } catch {
    /* oudere browser zonder alarms.get als promise: gewoon aanmaken */
  }
  ext.alarms.create(name, { periodInMinutes: minutes });
}
ensureAlarm("sync", SYNC_MINUTES);
ensureAlarm("version", VERSION_MINUTES);
ext.runtime.onStartup?.addListener(() => {
  unlockWithAuthentik({ force: true }).catch(() => undefined);
  sync().catch(() => undefined);
  refreshLatestVersion().catch(() => undefined);
  connectHub();
});
// Net bijgewerkt (of geïnstalleerd): de melding en "↑" verdwijnen als dit de nieuwste is.
ext.runtime.onInstalled?.addListener(() => {
  refreshLatestVersion()
    .then(() => (typeof refreshActiveBadges === "function" ? refreshActiveBadges() : undefined))
    .catch(() => undefined);
});
connectHub();

// De volledige kluis (popupvenster): zelfde scope, na alles hierboven. Firefox laadt het via
// background.scripts in manifest.json.
if (typeof importScripts === "function") importScripts("bg/kluis.js", "bg/send.js", "bg/pagina.js", "bg/beveiliging.js", "bg/passkey.js", "bg/links.js", "bg/bar.js", "bg/gezondheid.js", "bg/biometrie.js", "bg/phishing.js");

// Voor de tests (Node): de functies zonder browser.
if (typeof module !== "undefined" && module.exports) module.exports = { normalizeServer };
