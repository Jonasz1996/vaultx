// De volledige kluis voor VaultX Invuller (zoals de Bitwarden-extensie): alle itemtypes, mappen,
// gedeelde kluizen (organisaties met hun sleutel), bijlagen en Sends ont- en versleutelen.
// Zelfde regels als de webkluis (frontend/src/vault/items.ts en send.ts); hier in gewone
// JavaScript zodat de achtergrond (service worker) en de tests in Node het kunnen laden.
//
//   item zonder eigen sleutel   velden versleuteld met de user key (of de organisatiesleutel)
//   item met cipher.key         die sleutel (64 bytes) versleuteld met de user/organisatiesleutel
//   organisatiesleutel          EncString type 4 (RSA-OAEP SHA-1) met je publieke sleutel; je private
//                               key (PKCS#8) staat versleuteld met de user key in het profiel
//   bijlage                     eigen sleutel (attachment.key) versleuteld met de itemsleutel; het
//                               bestand is een EncArrayBuffer: 0x02 | iv(16) | mac(32) | data
//   Send                        16 willekeurige bytes (in de link); de Send-sleutel = HKDF-SHA256
//                               ("bitwarden-send", "send", 64 bytes); de 16 bytes zelf staan
//                               versleuteld met de user key in send.key
(function (root) {
  "use strict";

  const bw = () => root.VXBw;
  // Meldingen in de taal van de extensie (lib/i18n.js); zonder die bibliotheek (tests) in het Nederlands.
  const t = (s, v) => (root.VXI18n ? root.VXI18n.t(s, v) : s);
  const subtle = () => globalThis.crypto.subtle;
  const enc = new TextEncoder();
  const dec = new TextDecoder();

  const TYPES = { 1: "login", 2: "note", 3: "card", 4: "identity", 5: "ssh" };
  const IDENTITY_FIELDS = [
    "title", "firstName", "middleName", "lastName", "username", "company", "email", "phone", "ssn",
    "passportNumber", "licenseNumber", "address1", "address2", "address3", "postalCode", "city", "state", "country",
  ];
  const CARD_FIELDS = ["cardholderName", "brand", "number", "expMonth", "expYear", "code"];
  const SSH_FIELDS = ["privateKey", "publicKey", "keyFingerprint"];
  // Een passkey (login.fido2Credentials) zoals de Bitwarden-apps hem bewaren: elk veld een EncString,
  // behalve creationDate. Zie lib/passkey.js voor wat erin staat.
  const PASSKEY_FIELDS = [
    "credentialId", "keyType", "keyAlgorithm", "keyCurve", "keyValue", "rpId", "rpName", "userHandle", "userName",
    "userDisplayName", "counter", "discoverable",
  ];
  // Velden die de server beheert of die we bij opslaan opnieuw zetten.
  const SERVER_FIELDS = new Set([
    "id", "organizationId", "edit", "viewPassword", "permissions", "organizationUseTotp", "collectionIds",
    "attachments", "revisionDate", "creationDate", "deletedDate", "object",
  ]);

  const str = (v) => (typeof v === "string" && v ? v : null);
  const obj = (v) => (v && typeof v === "object" && !Array.isArray(v) ? v : {});
  const arr = (v) => (Array.isArray(v) ? v : []);

  async function encryptString(text, key) {
    return bw().encryptBytes(enc.encode(text), key);
  }

  // ------------------------------------------------------------------ gedeelde kluizen

  const RSA_OAEP = { name: "RSA-OAEP", hash: "SHA-1" };

  async function openPrivateKey(encPrivateKey, userKey) {
    const pkcs8 = await bw().decryptBytes(encPrivateKey, userKey);
    try {
      return await subtle().importKey("pkcs8", pkcs8, RSA_OAEP, false, ["decrypt"]);
    } finally {
      pkcs8.fill(0);
    }
  }

  async function openOrgKey(encKey, privateKey) {
    if (!String(encKey || "").startsWith("4.")) throw new Error(t("Onbekend sleuteltype"));
    const raw = new Uint8Array(await subtle().decrypt(RSA_OAEP, privateKey, bw().fromB64(encKey.slice(2))));
    if (raw.length !== 64) throw new Error(t("Onverwachte organisatiesleutel"));
    return raw;
  }

  /** { orgId: sleutel } voor elke organisatie die je kan openen (een kapotte sleutel slaat over). */
  async function orgKeys(profile, userKey) {
    const out = {};
    const orgs = arr(profile && profile.organizations).filter((o) => str(o.key));
    if (!orgs.length || !str(profile.privateKey)) return out;
    let pk;
    try {
      pk = await openPrivateKey(profile.privateKey, userKey);
    } catch {
      return out;
    }
    for (const o of orgs) {
      try {
        out[o.id] = await openOrgKey(o.key, pk);
      } catch {
        /* deze organisatie niet */
      }
    }
    return out;
  }

  /** De sleutel van de organisatie van een item, of de user key. */
  function baseKey(organizationId, userKey, keys) {
    if (!organizationId) return userKey;
    const k = keys && keys[organizationId];
    if (!k) throw new Error(t("De sleutel van deze gedeelde kluis is niet geopend"));
    return k;
  }

  /** De sleutel waarmee de velden van dit item versleuteld zijn. */
  async function itemKey(raw, userKey, keys) {
    const base = baseKey(str(raw && raw.organizationId), userKey, keys);
    const k = raw ? str(raw.key) : null;
    return k ? bw().decryptBytes(k, base) : base;
  }

  // ------------------------------------------------------------------ items

  /** Volledig ontsleuteld item (zoals de webkluis het toont). Kapotte velden worden leeg. */
  async function decryptCipher(raw, userKey, keys) {
    const view = {
      id: raw.id,
      type: TYPES[raw.type] ? raw.type : 2,
      folderId: str(raw.folderId),
      organizationId: str(raw.organizationId),
      collectionIds: arr(raw.collectionIds),
      favorite: Boolean(raw.favorite),
      reprompt: raw.reprompt === 1,
      edit: raw.edit !== false,
      viewPassword: raw.viewPassword !== false,
      revisionDate: raw.revisionDate || null,
      creationDate: raw.creationDate || null,
      deletedDate: raw.deletedDate || null,
      archivedDate: raw.archivedDate || null,
      broken: false,
    };
    let key;
    try {
      key = await itemKey(raw, userKey, keys);
    } catch {
      return { ...view, name: "", broken: true, login: { username: "", password: "", totp: "", uris: [] }, fields: [], passwordHistory: [], attachments: [] };
    }
    const d = async (v) => {
      const s = str(v);
      if (!s) return "";
      try {
        return await bw().decryptString(s, key);
      } catch {
        view.broken = true;
        return "";
      }
    };
    view.name = await d(raw.name);
    view.notes = await d(raw.notes);
    const login = obj(raw.login);
    view.login = {
      username: await d(login.username),
      password: await d(login.password),
      totp: await d(login.totp),
      uris: [],
      passwordRevisionDate: str(login.passwordRevisionDate),
      passkeys: arr(login.fido2Credentials).length,
    };
    for (const u of arr(login.uris)) view.login.uris.push({ uri: await d(u.uri), match: typeof u.match === "number" ? u.match : null });
    const card = obj(raw.card);
    view.card = {};
    for (const k of CARD_FIELDS) view.card[k] = await d(card[k]);
    const identity = obj(raw.identity);
    view.identity = {};
    for (const k of IDENTITY_FIELDS) view.identity[k] = await d(identity[k]);
    const ssh = obj(raw.sshKey);
    view.sshKey = {};
    for (const k of SSH_FIELDS) view.sshKey[k] = await d(ssh[k]);
    view.fields = [];
    for (const f of arr(raw.fields)) {
      view.fields.push({ name: await d(f.name), value: await d(f.value), type: typeof f.type === "number" ? f.type : 0, linkedId: typeof f.linkedId === "number" ? f.linkedId : null });
    }
    view.passwordHistory = [];
    for (const p of arr(raw.passwordHistory)) view.passwordHistory.push({ password: await d(p.password), lastUsedDate: str(p.lastUsedDate) || "" });
    view.attachments = [];
    for (const a of arr(raw.attachments)) view.attachments.push({ id: a.id, fileName: (await d(a.fileName)) || t("bijlage"), size: Number(a.size) || 0, sizeName: a.sizeName || "", hasKey: Boolean(str(a.key)) });
    return view;
  }

  function hostOf(uri) {
    const s = String(uri || "").trim();
    if (!s) return null;
    try {
      const u = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(s) ? s : `https://${s}`);
      return u.protocol === "http:" || u.protocol === "https:" ? u.hostname : null;
    } catch {
      return null;
    }
  }

  /**
   * Wat de lijst nodig heeft, zonder wachtwoorden, codes of notities (van een notitie enkel de
   * eerste regel). Ontsleutelt enkel die velden: sneller dan decryptCipher voor de hele kluis.
   */
  async function decryptSummary(raw, userKey, keys) {
    const out = {
      id: raw.id,
      type: TYPES[raw.type] ? raw.type : 2,
      folderId: str(raw.folderId),
      organizationId: str(raw.organizationId),
      collectionIds: arr(raw.collectionIds),
      favorite: Boolean(raw.favorite),
      reprompt: raw.reprompt === 1,
      edit: raw.edit !== false,
      deleted: Boolean(raw.deletedDate),
      deletedDate: raw.deletedDate || null,
      // Backlog 165: gearchiveerd in een Bitwarden-app = niet in de lijst en niet invullen.
      archived: Boolean(raw.archivedDate) && !raw.deletedDate,
      revisionDate: raw.revisionDate || null,
      broken: false,
      name: "",
      sub: "",
      username: "",
      hosts: [],
      icon: null,
      attachments: arr(raw.attachments).length,
      hasPassword: false,
      hasTotp: false,
      passkeys: 0,
    };
    let key;
    try {
      key = await itemKey(raw, userKey, keys);
    } catch {
      out.broken = true;
      return out;
    }
    const d = async (v) => {
      const s = str(v);
      if (!s) return "";
      try {
        return await bw().decryptString(s, key);
      } catch {
        out.broken = true;
        return "";
      }
    };
    out.name = await d(raw.name);
    if (out.type === 1) {
      const login = obj(raw.login);
      out.username = await d(login.username);
      out.hasPassword = Boolean(str(login.password));
      out.hasTotp = Boolean(str(login.totp));
      out.passkeys = arr(login.fido2Credentials).length;
      const uris = [];
      for (const u of arr(login.uris)) uris.push(await d(u.uri));
      out.hosts = [...new Set(uris.map(hostOf).filter(Boolean))];
      out.icon = out.hosts[0] || null;
      out.sub = out.username;
    } else if (out.reprompt) {
      out.sub = "";
    } else if (out.type === 3) {
      const card = obj(raw.card);
      const number = await d(card.number);
      out.sub = [await d(card.brand), number ? `*${number.slice(-4)}` : ""].filter(Boolean).join(", ");
    } else if (out.type === 4) {
      const id = obj(raw.identity);
      out.sub = [await d(id.firstName), await d(id.lastName)].filter(Boolean).join(" ");
    } else if (out.type === 5) {
      out.sub = await d(obj(raw.sshKey).keyFingerprint);
    } else {
      out.sub = (await d(raw.notes)).split("\n")[0].slice(0, 80);
    }
    return out;
  }

  /** Zoeken zoals Bitwarden: elk woord moet voorkomen in naam, gebruikersnaam, host of tweede regel. */
  function matches(s, query) {
    const words = String(query || "").toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) return true;
    const hay = [s.name, s.sub, s.username, ...(s.hosts || [])].join(" ").toLowerCase();
    return words.every((w) => hay.includes(w));
  }

  function sortItems(list, locale) {
    return [...list].sort((a, b) => a.name.localeCompare(b.name, locale, { sensitivity: "base" }) || a.id.localeCompare(b.id));
  }

  async function decryptFolder(raw, userKey) {
    try {
      return { id: raw.id, name: await bw().decryptString(raw.name, userKey) };
    } catch {
      return { id: raw.id, name: "?" };
    }
  }

  async function decryptCollection(raw, keys) {
    const k = keys && keys[raw.organizationId];
    if (!k) return { id: raw.id, organizationId: raw.organizationId, name: "?" };
    try {
      return { id: raw.id, organizationId: raw.organizationId, name: await bw().decryptString(raw.name, k), readOnly: raw.readOnly === true };
    } catch {
      return { id: raw.id, organizationId: raw.organizationId, name: "?" };
    }
  }

  async function sha256B64(text) {
    return bw().toB64(new Uint8Array(await subtle().digest("SHA-256", enc.encode(text))));
  }

  /**
   * Een item (view) versleutelen tot een request voor POST /api/ciphers of PUT /api/ciphers/{id}.
   * Vertrekt van het item zoals de server het gaf (raw): wat de extensie niet kent (passkeys,
   * bijlagen, ...) blijft zo staan.
   */
  async function encryptCipher(view, raw, userKey, keys) {
    const key = await itemKey(raw ? { ...raw, organizationId: view.organizationId } : { organizationId: view.organizationId }, userKey, keys);
    const e = async (v) => (v ? encryptString(v, key) : null);
    const base = {};
    for (const [k, v] of Object.entries(raw || {})) if (!SERVER_FIELDS.has(k)) base[k] = v;
    const body = {
      ...base,
      type: view.type,
      folderId: view.folderId || null,
      favorite: Boolean(view.favorite),
      reprompt: view.reprompt ? 1 : 0,
      organizationId: view.organizationId || null,
      key: raw ? str(raw.key) : null,
      name: await encryptString(view.name || t("Naamloos"), key),
      notes: await e(view.notes),
      fields: (view.fields || []).length
        ? await Promise.all(view.fields.map(async (f) => ({ name: await e(f.name), value: await e(f.value), type: f.type || 0, linkedId: f.linkedId ?? null })))
        : null,
      passwordHistory: (view.passwordHistory || []).length
        ? await Promise.all(view.passwordHistory.map(async (h) => ({ password: await encryptString(h.password, key), lastUsedDate: h.lastUsedDate })))
        : null,
      login: null,
      card: null,
      identity: null,
      secureNote: null,
      sshKey: null,
      lastKnownRevisionDate: raw ? raw.revisionDate || null : null,
    };
    if (view.type === 1) {
      const l = view.login || {};
      body.login = {
        ...obj(raw && raw.login),
        username: await e(l.username),
        password: await e(l.password),
        totp: await e(l.totp),
        passwordRevisionDate: l.passwordRevisionDate || null,
        uris: await Promise.all(
          (l.uris || [])
            .filter((u) => String(u.uri || "").trim())
            .map(async (u) => ({ uri: await encryptString(u.uri.trim(), key), uriChecksum: await encryptString(await sha256B64(u.uri.trim()), key), match: u.match ?? null })),
        ),
      };
      // Ontsleutelde passkeys (delen, teller ophogen): opnieuw versleuteld met de sleutel van nu.
      // Anders blijven ze zoals ze waren (zelfde sleutel).
      if (Array.isArray(l.fido2)) body.login.fido2Credentials = l.fido2.length ? await encryptPasskeys(l.fido2, key) : null;
    } else if (view.type === 2) {
      body.secureNote = { ...obj(raw && raw.secureNote), type: 0 };
    } else if (view.type === 3) {
      body.card = {};
      for (const k of CARD_FIELDS) body.card[k] = await e((view.card || {})[k]);
    } else if (view.type === 4) {
      body.identity = {};
      for (const k of IDENTITY_FIELDS) body.identity[k] = await e((view.identity || {})[k]);
    } else if (view.type === 5) {
      body.sshKey = {};
      for (const k of SSH_FIELDS) body.sshKey[k] = await e((view.sshKey || {})[k]);
    }
    return body;
  }

  /**
   * De passkeys van een login, ontsleuteld (enkel voor de achtergrond: aanmelden, delen, exporteren).
   * Zonder secret blijft keyValue (de private key) leeg. Een veld dat niet opengaat = een fout.
   */
  async function decryptPasskeys(raw, userKey, keys, secret = false) {
    const list = arr(obj(raw && raw.login).fido2Credentials);
    if (!list.length) return [];
    const key = await itemKey(raw, userKey, keys);
    const out = [];
    for (const c of list) {
      const view = { creationDate: str(c.creationDate) };
      for (const f of PASSKEY_FIELDS) {
        view[f] = f === "keyValue" && !secret ? "" : str(c[f]) ? await bw().decryptString(c[f], key) : "";
      }
      out.push(view);
    }
    return out;
  }

  /** Passkeys opnieuw versleutelen met de sleutel waarmee het item bewaard wordt. */
  async function encryptPasskeys(list, key) {
    const out = [];
    for (const p of list) {
      const c = {};
      for (const f of PASSKEY_FIELDS) c[f] = p[f] ? await encryptString(String(p[f]), key) : null;
      c.creationDate = p.creationDate || null;
      out.push(c);
    }
    return out;
  }

  /** Oud wachtwoord in de geschiedenis wanneer het verandert (zoals Bitwarden, hoogstens 5). */
  function withPasswordHistory(edited, original, now = new Date().toISOString()) {
    if (!original || edited.type !== 1) return edited;
    const old = original.login.password;
    if (!old || old === edited.login.password) return edited;
    return {
      ...edited,
      login: { ...edited.login, passwordRevisionDate: now },
      passwordHistory: [{ password: old, lastUsedDate: now }, ...(edited.passwordHistory || [])].slice(0, 5),
    };
  }

  // ------------------------------------------------------------------ bijlagen

  /** EncArrayBuffer (0x02 | iv | mac | data) ontsleutelen met een sleutel van 64 bytes. */
  async function decryptFile(buf, key) {
    const b = buf instanceof Uint8Array ? buf : new Uint8Array(buf);
    if (b[0] !== 2 || b.length < 49) throw new Error(t("Onbekend bestandsformaat"));
    const iv = b.slice(1, 17);
    const mac = b.slice(17, 49);
    const data = b.slice(49);
    const hk = await subtle().importKey("raw", key.slice(32, 64), { name: "HMAC", hash: "SHA-256" }, false, ["verify"]);
    const both = new Uint8Array(iv.length + data.length);
    both.set(iv);
    both.set(data, iv.length);
    if (!(await subtle().verify("HMAC", hk, mac, both))) throw new Error(t("Verkeerde sleutel"));
    const aes = await subtle().importKey("raw", key.slice(0, 32), "AES-CBC", false, ["decrypt"]);
    return new Uint8Array(await subtle().decrypt({ name: "AES-CBC", iv }, aes, data));
  }

  async function encryptFile(plain, key) {
    const iv = globalThis.crypto.getRandomValues(new Uint8Array(16));
    const aes = await subtle().importKey("raw", key.slice(0, 32), "AES-CBC", false, ["encrypt"]);
    const data = new Uint8Array(await subtle().encrypt({ name: "AES-CBC", iv }, aes, plain));
    const hk = await subtle().importKey("raw", key.slice(32, 64), { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
    const both = new Uint8Array(iv.length + data.length);
    both.set(iv);
    both.set(data, iv.length);
    const mac = new Uint8Array(await subtle().sign("HMAC", hk, both));
    const out = new Uint8Array(1 + 16 + 32 + data.length);
    out[0] = 2;
    out.set(iv, 1);
    out.set(mac, 17);
    out.set(data, 49);
    return out;
  }

  /** De sleutel van een bijlage (eigen sleutel, of anders die van het item). */
  async function attachmentKey(raw, attachmentId, userKey, keys) {
    const key = await itemKey(raw, userKey, keys);
    const a = arr(raw.attachments).find((x) => x.id === attachmentId);
    if (!a) throw new Error(t("Bijlage niet gevonden"));
    const fileName = str(a.fileName) ? await bw().decryptString(a.fileName, key).catch(() => "") : "";
    return { key: str(a.key) ? await bw().decryptBytes(a.key, key) : key, fileName: fileName || t("bijlage") };
  }

  // ------------------------------------------------------------------ Send

  function toUrlB64(bytes) {
    return bw().toB64(bytes).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  async function sendKey(seed) {
    const base = await subtle().importKey("raw", seed, "HKDF", false, ["deriveBits"]);
    const bits = await subtle().deriveBits({ name: "HKDF", hash: "SHA-256", salt: enc.encode("bitwarden-send"), info: enc.encode("send") }, base, 512);
    return new Uint8Array(bits);
  }

  async function sendPasswordHash(password, seed) {
    const base = await subtle().importKey("raw", enc.encode(password), "PBKDF2", false, ["deriveBits"]);
    const bits = await subtle().deriveBits({ name: "PBKDF2", hash: "SHA-256", salt: seed, iterations: 100000 }, base, 256);
    return bw().toB64(new Uint8Array(bits));
  }

  /** Een Send uit /api/sync of /api/sends ontsleutelen, met de link om te delen. */
  async function decryptSend(raw, userKey, origin) {
    const seed = await bw().decryptBytes(raw.key, userKey);
    const key = await sendKey(seed);
    const d = async (v) => (str(v) ? bw().decryptString(v, key).catch(() => "") : "");
    const text = obj(raw.text);
    const file = obj(raw.file);
    return {
      id: raw.id,
      accessId: raw.accessId,
      type: raw.type,
      name: await d(raw.name),
      notes: await d(raw.notes),
      text: raw.type === 0 ? await d(text.text) : "",
      hidden: Boolean(text.hidden),
      fileName: raw.type === 1 ? await d(file.fileName) : "",
      sizeName: raw.type === 1 ? file.sizeName || "" : "",
      password: Boolean(raw.password),
      disabled: Boolean(raw.disabled),
      hideEmail: Boolean(raw.hideEmail),
      maxAccessCount: raw.maxAccessCount ?? null,
      accessCount: raw.accessCount || 0,
      deletionDate: raw.deletionDate || null,
      expirationDate: raw.expirationDate || null,
      revisionDate: raw.revisionDate || null,
      link: `${origin}/#/send/${raw.accessId}/${toUrlB64(seed)}`,
    };
  }

  /**
   * Body voor POST /api/sends (tekst) of /api/sends/file/v2 (bestand, zonder de inhoud). Geeft ook
   * de Send-sleutel terug om het bestand te versleutelen.
   */
  async function encryptSend(view, userKey, existing) {
    const seed = existing ? await bw().decryptBytes(existing.key, userKey) : globalThis.crypto.getRandomValues(new Uint8Array(16));
    const key = await sendKey(seed);
    const body = {
      type: view.type,
      key: existing ? existing.key : await bw().encryptBytes(seed, userKey),
      name: await encryptString(view.name || "Send", key),
      notes: view.notes ? await encryptString(view.notes, key) : null,
      maxAccessCount: view.maxAccessCount || null,
      expirationDate: view.expirationDate || null,
      deletionDate: view.deletionDate,
      disabled: Boolean(view.disabled),
      hideEmail: Boolean(view.hideEmail),
      // Leeg bij wijzigen: het bestaande wachtwoord blijft (weghalen gaat via remove-password).
      password: view.password ? await sendPasswordHash(view.password, seed) : null,
    };
    if (view.type === 0) body.text = { text: await encryptString(view.text || "", key), hidden: Boolean(view.hidden) };
    else body.file = { fileName: await encryptString(view.fileName || t("bestand"), key) };
    return { body, key, seed };
  }

  const api = {
    TYPES,
    IDENTITY_FIELDS,
    CARD_FIELDS,
    SSH_FIELDS,
    PASSKEY_FIELDS,
    decryptPasskeys,
    encryptPasskeys,
    encryptString,
    openPrivateKey,
    openOrgKey,
    orgKeys,
    baseKey,
    itemKey,
    decryptCipher,
    decryptSummary,
    hostOf,
    matches,
    sortItems,
    decryptFolder,
    decryptCollection,
    encryptCipher,
    withPasswordHistory,
    decryptFile,
    encryptFile,
    attachmentKey,
    toUrlB64,
    sendKey,
    sendPasswordHash,
    decryptSend,
    encryptSend,
  };
  root.VXVault = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
