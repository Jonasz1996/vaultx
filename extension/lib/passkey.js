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
    if (raw.length !== 64) throw new Error("Onverwachte handtekening");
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
    if (!id) throw new Error("Onbekende passkey");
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
  };
  root.VXPasskey = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
