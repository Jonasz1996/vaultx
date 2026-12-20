// VaultX Invuller: aanmelden met een passkey uit de kluis (WebAuthn), zoals de Bitwarden-extensie.
//
// De Bitwarden-apps bewaren een passkey bij een login (login.fido2Credentials). Elk veld is een
// EncString met de itemsleutel (lib/vault.js decryptPasskeys); ontsleuteld:
//
//   credentialId   UUID ("6f3c1e2a-…", 16 bytes) of "b64." + base64url (geïmporteerd)
//   keyType        "public-key";  keyAlgorithm "ECDSA";  keyCurve "P-256"
//   keyValue       de private key: PKCS#8, base64url
//   rpId, rpName   de site (rpId is een domein, bv. github.com)
//   userHandle     base64url;  userName, userDisplayName
//   counter        "0" = geen teller (zo maakt Bitwarden ze); anders bij elk gebruik +1
//   discoverable   "true" of "false"
//
// Aanmelden (navigator.credentials.get) = een assertion ondertekenen, zoals een authenticator:
//
//   clientDataJSON     {"type":"webauthn.get","challenge":…,"origin":…,"crossOrigin":false}
//   authenticatorData  SHA-256(rpId) | vlaggen | teller (4 bytes, big-endian)
//   signature          ECDSA P-256 / SHA-256 over authenticatorData | SHA-256(clientDataJSON),
//                      in DER (WebCrypto geeft r|s)
//
// De origin komt altijd van de browser (het frame dat vraagt), nooit van de pagina; het rpId moet
// de host zijn of een domein erboven (zoals de browser zelf eist). Geen netwerk, geen server: enkel
// WebCrypto in de achtergrond van de extensie.
(function (root) {
  "use strict";
  // Messages in the extension language (lib/i18n.js); without that library (tests) in Dutch.
  const t = (s, v) => (root.VXI18n ? root.VXI18n.t(s, v) : s);

  const subtle = () => globalThis.crypto.subtle;
  const enc = new TextEncoder();

  // Vlaggen in authenticatorData.
  const FLAG_UP = 0x01; // de gebruiker was aanwezig (klikte in het venster)
  const FLAG_UV = 0x04; // de gebruiker is geverifieerd (ontgrendelde kluis, zoals Bitwarden)
  const FLAG_BE = 0x08; // de passkey kan gesynchroniseerd worden …
  const FLAG_BS = 0x10; // … en is dat ook (hij staat in de kluis)

  const B64URL = /^[A-Za-z0-9_-]*$/;

  function toB64Url(bytes) {
    let bin = "";
    for (const b of bytes) bin += String.fromCharCode(b);
    return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  function fromB64Url(s) {
    const str = String(s || "").replace(/=+$/, "");
    if (!B64URL.test(str) || str.length % 4 === 1) throw new Error("Geen base64url");
    const bin = atob(str.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((str.length + 3) % 4));
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out;
  }

  function concat(...parts) {
    const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let o = 0;
    for (const p of parts) {
      out.set(p, o);
      o += p.length;
    }
    return out;
  }

  /** De 16 bytes (of meer) van een credentialId zoals Bitwarden het bewaart; null als het niet klopt. */
  function parseCredentialId(id) {
    const s = String(id || "").trim();
    if (s.startsWith("b64.")) {
      try {
        const raw = fromB64Url(s.slice(4));
        return raw.length ? raw : null;
      } catch {
        return null;
      }
    }
    if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(s)) return null;
    const hex = s.replace(/-/g, "");
    const out = new Uint8Array(16);
    for (let i = 0; i < 16; i++) out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
    return out;
  }

  const lower = (s) => String(s || "").trim().toLowerCase().replace(/\.$/, "");
  const IPV4 = /^\d{1,3}(\.\d{1,3}){3}$/;

  /**
   * Mag een pagina op deze host om een passkey voor rpId vragen? Zoals de browser: rpId is de
   * host zelf of een domein erboven (login.github.com mag github.com vragen, niet omgekeerd en
   * niet evilgithub.com). Geen IP-adressen, en geen rpId zonder punt behalve localhost (een
   * publiek achtervoegsel zoals "com" kan geen passkey hebben).
   */
  function rpIdAllowed(rpId, host) {
    const r = lower(rpId);
    const h = lower(host);
    if (!r || !h || IPV4.test(h) || h.startsWith("[") || r.includes(":") || h.includes(":")) return false;
    if (r !== h && !h.endsWith(`.${r}`)) return false;
    return r.includes(".") || r === "localhost";
  }

  /** WebAuthn werkt enkel op https, en op http://localhost (de browser noemt dat ook veilig). */
  function secureOrigin(url) {
    let u;
    try {
      u = new URL(url);
    } catch {
      return false;
    }
    if (u.protocol === "https:") return true;
    const h = lower(u.hostname);
    return u.protocol === "http:" && (h === "localhost" || h.endsWith(".localhost"));
  }

  /**
   * Een aanvraag van de pagina nakijken (alles kan door de pagina verzonnen zijn). Geeft
   * { rpId, challenge, allow, userVerification, timeout } of null.
   */
  function cleanRequest(req, host) {
    if (!req || typeof req !== "object") return null;
    const challenge = typeof req.challenge === "string" ? req.challenge : "";
    if (challenge.length < 16 || challenge.length > 2048 || !B64URL.test(challenge)) return null;
    const rpId = req.rpId == null || req.rpId === "" ? lower(host) : typeof req.rpId === "string" ? lower(req.rpId) : "";
    if (!rpId || rpId.length > 253 || !rpIdAllowed(rpId, host)) return null;
    const allowIn = Array.isArray(req.allowCredentials) ? req.allowCredentials : [];
    if (allowIn.length > 64) return null;
    const allow = allowIn.filter((a) => typeof a === "string" && a.length > 0 && a.length <= 1400 && B64URL.test(a));
    if (allow.length !== allowIn.length) return null;
    const userVerification = ["required", "preferred", "discouraged"].includes(req.userVerification) ? req.userVerification : "preferred";
    const timeout = Number.isFinite(req.timeout) && req.timeout > 0 ? req.timeout : 0;
    return { rpId, challenge, allow, userVerification, timeout };
  }

  /** Past deze (ontsleutelde) passkey bij de aanvraag? */
  function credentialMatches(cred, rpId, allow) {
    if (!cred || lower(cred.rpId) !== lower(rpId)) return false;
    if ((cred.keyType && cred.keyType !== "public-key") || (cred.keyAlgorithm && cred.keyAlgorithm !== "ECDSA")) return false;
    if (cred.keyCurve && cred.keyCurve !== "P-256") return false;
    const id = parseCredentialId(cred.credentialId);
    if (!id) return false;
    // Met een lijst van de site: enkel die passkeys. Zonder lijst (aanmelden zonder gebruikersnaam):
    // enkel "vindbare" passkeys, zoals Bitwarden.
    if (allow && allow.length) return allow.includes(toB64Url(id));
    return String(cred.discoverable) === "true";
  }

  /** clientDataJSON zoals de browser het maakt (velden in deze volgorde). */
  function clientDataJSON(challenge, origin) {
    return enc.encode(`{"type":"webauthn.get","challenge":${JSON.stringify(challenge)},"origin":${JSON.stringify(origin)},"crossOrigin":false}`);
  }

  async function authenticatorData(rpId, counter, userVerified) {
    const hash = new Uint8Array(await subtle().digest("SHA-256", enc.encode(lower(rpId))));
    const out = new Uint8Array(37);
    out.set(hash, 0);
    out[32] = FLAG_UP | (userVerified ? FLAG_UV : 0) | FLAG_BE | FLAG_BS;
    new DataView(out.buffer).setUint32(33, counter >>> 0, false);
    return out;
  }

  function derInteger(bytes) {
    let i = 0;
    while (i < bytes.length - 1 && bytes[i] === 0) i++;
    let v = bytes.slice(i);
    if (v[0] & 0x80) v = concat(Uint8Array.of(0), v);
    return concat(Uint8Array.of(0x02, v.length), v);
  }

  /** ECDSA-handtekening van WebCrypto (r|s, 64 bytes) naar DER, zoals WebAuthn ze verwacht. */
  function derSignature(raw) {
    if (raw.length !== 64) throw new Error(t("Onverwachte handtekening"));
    const r = derInteger(raw.slice(0, 32));
    const s = derInteger(raw.slice(32));
    return concat(Uint8Array.of(0x30, r.length + s.length), r, s);
  }

  /** De teller na dit gebruik: 0 blijft 0 (geen teller), anders +1. */
  function nextCounter(counter) {
    const n = Number.parseInt(String(counter || "0"), 10);
    if (!Number.isFinite(n) || n <= 0) return 0;
    return Math.min(n + 1, 0xffffffff);
  }

  /**
   * De assertion voor de pagina (alles base64url). cred = ontsleutelde passkey met keyValue;
   * counter = de teller die al opgehoogd is (nextCounter).
   */
  async function assertion({ cred, rpId, origin, challenge, counter, userVerified }) {
    const id = parseCredentialId(cred.credentialId);
    if (!id) throw new Error(t("Onbekende passkey"));
    const pkcs8 = fromB64Url(cred.keyValue);
    let key;
    try {
      key = await subtle().importKey("pkcs8", pkcs8, { name: "ECDSA", namedCurve: "P-256" }, false, ["sign"]);
    } finally {
      pkcs8.fill(0);
    }
    const clientData = clientDataJSON(challenge, origin);
    const authData = await authenticatorData(rpId, counter, userVerified);
    const hash = new Uint8Array(await subtle().digest("SHA-256", clientData));
    const raw = new Uint8Array(await subtle().sign({ name: "ECDSA", hash: "SHA-256" }, key, concat(authData, hash)));
    let userHandle = null;
    try {
      userHandle = cred.userHandle ? toB64Url(fromB64Url(cred.userHandle)) : null;
    } catch {
      userHandle = null;
    }
    const credentialId = toB64Url(id);
    return {
      id: credentialId,
      rawId: credentialId,
      type: "public-key",
      authenticatorAttachment: "platform",
      response: {
        clientDataJSON: toB64Url(clientData),
        authenticatorData: toB64Url(authData),
        signature: toB64Url(derSignature(raw)),
        userHandle,
      },
    };
  }

  // ---------------------------------------------------------------- aanmaken (grote update 18/12, punt 1)
  //
  // navigator.credentials.create met een passkey in de kluis, zoals de Bitwarden-extensie: een nieuw
  // sleutelpaar (ECDSA P-256, WebCrypto), de private key in het item (keyValue, PKCS#8), en voor de
  // site een attestation zonder attest ("none"), met AAGUID nul: de site weet enkel dat het een
  // passkey is, niet van welk programma. Vlaggen: aanwezig, geverifieerd (ontgrendelde kluis),
  // synchroniseerbaar en gesynchroniseerd, met de nieuwe sleutel erbij (AT).

  const FLAG_AT = 0x40;
  const ES256 = -7;

  /** Minimale CBOR (RFC 8949): gehele getallen, bytes, tekst en maps, genoeg voor WebAuthn. */
  function cbor(v) {
    const head = (major, n) => {
      if (n < 24) return Uint8Array.of((major << 5) | n);
      if (n < 0x100) return Uint8Array.of((major << 5) | 24, n);
      if (n < 0x10000) return Uint8Array.of((major << 5) | 25, n >> 8, n & 0xff);
      return Uint8Array.of((major << 5) | 26, (n >>> 24) & 0xff, (n >>> 16) & 0xff, (n >>> 8) & 0xff, n & 0xff);
    };
    if (typeof v === "number") return v >= 0 ? head(0, v) : head(1, -1 - v);
    if (v instanceof Uint8Array) return concat(head(2, v.length), v);
    if (typeof v === "string") {
      const b = enc.encode(v);
      return concat(head(3, b.length), b);
    }
    if (v instanceof Map) {
      const parts = [head(5, v.size)];
      for (const [k, val] of v) parts.push(cbor(k), cbor(val));
      return concat(...parts);
    }
    throw new Error("cbor: onbekend type");
  }

  const cleanText = (v, max) => (typeof v === "string" ? v.slice(0, max) : "");

  /**
   * Een vraag om een passkey te maken nakijken (alles kan door de pagina verzonnen zijn). Geeft
   * { rpId, rpName, challenge, user: { id, name, displayName }, exclude, discoverable,
   *   userVerification, timeout } of null (dan doet de browser het zelf).
   */
  function cleanCreateRequest(req, host) {
    if (!req || typeof req !== "object") return null;
    const challenge = typeof req.challenge === "string" ? req.challenge : "";
    if (challenge.length < 16 || challenge.length > 2048 || !B64URL.test(challenge)) return null;
    const rp = req.rp && typeof req.rp === "object" ? req.rp : {};
    const rpId = rp.id == null || rp.id === "" ? lower(host) : typeof rp.id === "string" ? lower(rp.id) : "";
    if (!rpId || rpId.length > 253 || !rpIdAllowed(rpId, host)) return null;
    const user = req.user && typeof req.user === "object" ? req.user : {};
    const userId = typeof user.id === "string" ? user.id : "";
    // user.id: 1 tot 64 bytes (WebAuthn).
    if (!userId || userId.length > 86 || !B64URL.test(userId)) return null;
    let idLen = 0;
    try {
      idLen = fromB64Url(userId).length;
    } catch {
      return null;
    }
    if (idLen < 1 || idLen > 64) return null;
    // Enkel ES256 kunnen we maken; vraagt de site iets anders, dan de browser.
    const algs = Array.isArray(req.algs) ? req.algs.filter((a) => Number.isInteger(a)) : [];
    if (algs.length && !algs.includes(ES256)) return null;
    // Een beveiligingssleutel of telefoon gevraagd: de browser.
    if (req.attachment === "cross-platform") return null;
    const excludeIn = Array.isArray(req.exclude) ? req.exclude : [];
    if (excludeIn.length > 64) return null;
    const exclude = excludeIn.filter((a) => typeof a === "string" && a.length > 0 && a.length <= 1400 && B64URL.test(a));
    if (exclude.length !== excludeIn.length) return null;
    return {
      rpId,
      rpName: cleanText(rp.name, 200) || rpId,
      challenge,
      user: { id: userId, name: cleanText(user.name, 200), displayName: cleanText(user.displayName, 200) },
      exclude,
      discoverable: req.residentKey !== "discouraged" || req.requireResidentKey === true,
      userVerification: ["required", "preferred", "discouraged"].includes(req.userVerification) ? req.userVerification : "preferred",
      timeout: Number.isFinite(req.timeout) && req.timeout > 0 ? req.timeout : 0,
    };
  }

  /** Staat een van de passkeys die de site al kent (exclude) in deze lijst (ontsleutelde passkeys)? */
  function excluded(creds, rpId, exclude) {
    if (!exclude || !exclude.length) return false;
    return (creds || []).some((c) => {
      if (lower(c && c.rpId) !== lower(rpId)) return false;
      const id = parseCredentialId(c.credentialId);
      return Boolean(id) && exclude.includes(toB64Url(id));
    });
  }

  /**
   * Een nieuwe passkey: { cred } om in het item te bewaren (zoals Bitwarden, alles tekst) en
   * { credential } voor de pagina (alles base64url).
   */
  async function createPasskey({ req, origin, userVerified = true, now = new Date() }) {
    const pair = await subtle().generateKey({ name: "ECDSA", namedCurve: "P-256" }, true, ["sign", "verify"]);
    const pkcs8 = new Uint8Array(await subtle().exportKey("pkcs8", pair.privateKey));
    const rawPub = new Uint8Array(await subtle().exportKey("raw", pair.publicKey)); // 0x04 | x | y
    const spki = new Uint8Array(await subtle().exportKey("spki", pair.publicKey));
    const credentialId = globalThis.crypto.randomUUID();
    const idBytes = parseCredentialId(credentialId);
    const cose = cbor(new Map([[1, 2], [3, ES256], [-1, 1], [-2, rawPub.slice(1, 33)], [-3, rawPub.slice(33, 65)]]));
    const rpHash = new Uint8Array(await subtle().digest("SHA-256", enc.encode(lower(req.rpId))));
    const flags = FLAG_UP | (userVerified ? FLAG_UV : 0) | FLAG_BE | FLAG_BS | FLAG_AT;
    const authData = concat(
      rpHash,
      Uint8Array.of(flags, 0, 0, 0, 0),
      new Uint8Array(16), // AAGUID: nul (attestation "none")
      Uint8Array.of(idBytes.length >> 8, idBytes.length & 0xff),
      idBytes,
      cose,
    );
    const attestationObject = cbor(new Map([["fmt", "none"], ["attStmt", new Map()], ["authData", authData]]));
    const clientData = enc.encode(
      `{"type":"webauthn.create","challenge":${JSON.stringify(req.challenge)},"origin":${JSON.stringify(origin)},"crossOrigin":false}`,
    );
    const cred = {
      credentialId,
      keyType: "public-key",
      keyAlgorithm: "ECDSA",
      keyCurve: "P-256",
      keyValue: toB64Url(pkcs8),
      rpId: req.rpId,
      rpName: req.rpName,
      userHandle: req.user.id,
      userName: req.user.name,
      userDisplayName: req.user.displayName,
      counter: "0",
      discoverable: req.discoverable ? "true" : "false",
      creationDate: now.toISOString(),
    };
    pkcs8.fill(0);
    const id = toB64Url(idBytes);
    return {
      cred,
      credential: {
        id,
        rawId: id,
        type: "public-key",
        authenticatorAttachment: "platform",
        response: {
          clientDataJSON: toB64Url(clientData),
          attestationObject: toB64Url(attestationObject),
          authenticatorData: toB64Url(authData),
          publicKey: toB64Url(spki),
          publicKeyAlgorithm: ES256,
          transports: ["hybrid", "internal"],
        },
        clientExtensionResults: { credProps: { rk: req.discoverable } },
      },
    };
  }

  const api = {
    toB64Url,
    fromB64Url,
    parseCredentialId,
    rpIdAllowed,
    secureOrigin,
    cleanRequest,
    credentialMatches,
    clientDataJSON,
    authenticatorData,
    derSignature,
    nextCounter,
    assertion,
    cbor,
    cleanCreateRequest,
    excluded,
    createPasskey,
  };
  root.VXPasskey = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
