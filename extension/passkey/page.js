// VaultX Invuller: navigator.credentials.get in de pagina zelf (MAIN world, enkel het hoofdframe,
// vóór de scripts van de site). Een vraag om een passkey gaat via passkey/bridge.js naar de
// achtergrond (bg/passkey.js). Heeft de kluis er geen voor deze site, of staat het uit, dan
// antwoordt de browser zelf zoals altijd: de site merkt geen verschil.
//
// Wat hier staat, kan de pagina ook zien en nabootsen; daarom beslist de achtergrond alles zelf
// (origin en host van de browser, niet van dit script) en krijgt de pagina enkel het antwoord op
// haar eigen vraag, zoals van de browser. Geen geheimen in deze wereld.
//
// Sinds de grote update van 18/12 ook navigator.credentials.create: een nieuwe passkey bewaren in
// de kluis. Niet opgevangen: "conditional" (de passkey-keuze in het invulveld van de browser, en
// het stille aanmaken na een wachtwoordlogin) en vragen zonder publicKey (wachtwoorden, federatie).
(() => {
  "use strict";
  if (window.top !== window || !window.isSecureContext) return;
  const creds = navigator.credentials;
  if (!creds || typeof creds.get !== "function" || typeof PublicKeyCredential === "undefined") return;
  const nativeCreate = typeof creds.create === "function" ? creds.create : null;
  const callNativeCreate = (options) => nativeCreate.call(creds, options);
  const origin = location.origin;
  if (!origin || origin === "null") return;

  const nativeGet = creds.get;
  const callNative = (options) => nativeGet.call(creds, options);
  const post = window.postMessage.bind(window);
  const { stringify, parse } = JSON;
  const pending = new Map();
  const NOT_ALLOWED =
    "The operation either timed out or was not allowed. See: https://www.w3.org/TR/webauthn-2/#sctn-privacy-considerations-client.";

  const bytes = (v) => {
    if (v instanceof ArrayBuffer) return new Uint8Array(v);
    if (ArrayBuffer.isView(v)) return new Uint8Array(v.buffer, v.byteOffset, v.byteLength);
    return null;
  };
  const b64u = (u8) => {
    let s = "";
    for (const b of u8) s += String.fromCharCode(b);
    return btoa(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  };
  const buffer = (s) => {
    const str = String(s).replace(/-/g, "+").replace(/_/g, "/");
    const bin = atob(str + "===".slice((str.length + 3) % 4));
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return out.buffer;
  };

  function serialize(pk) {
    const challenge = bytes(pk.challenge);
    if (!challenge) return null;
    const allow = [];
    for (const c of pk.allowCredentials || []) {
      if (c && c.type && c.type !== "public-key") continue;
      const id = c && bytes(c.id);
      if (!id) return null;
      allow.push(b64u(id));
    }
    return {
      challenge: b64u(challenge),
      rpId: typeof pk.rpId === "string" ? pk.rpId : null,
      allowCredentials: allow,
      userVerification: typeof pk.userVerification === "string" ? pk.userVerification : "preferred",
      timeout: typeof pk.timeout === "number" ? pk.timeout : null,
    };
  }

  window.addEventListener("message", (e) => {
    if (e.source !== window || typeof e.data !== "string" || !e.data.startsWith('{"vaultx-passkey-ext"')) return;
    let m;
    try {
      m = parse(e.data);
    } catch {
      return;
    }
    const done = pending.get(m.id);
    if (!done) return;
    pending.delete(m.id);
    done(m.answer && typeof m.answer === "object" ? m.answer : { fallback: true });
  });

  /** Een vraag om een passkey te maken, als tekst voor de achtergrond (die kijkt alles na). */
  function serializeCreate(pk) {
    const challenge = bytes(pk.challenge);
    const userId = pk.user && bytes(pk.user.id);
    if (!challenge || !userId) return null;
    const exclude = [];
    for (const c of pk.excludeCredentials || []) {
      if (c && c.type && c.type !== "public-key") continue;
      const id = c && bytes(c.id);
      if (!id) return null;
      exclude.push(b64u(id));
    }
    const sel = pk.authenticatorSelection || {};
    return {
      challenge: b64u(challenge),
      rp: { id: pk.rp && typeof pk.rp.id === "string" ? pk.rp.id : null, name: pk.rp && typeof pk.rp.name === "string" ? pk.rp.name : "" },
      user: {
        id: b64u(userId),
        name: typeof pk.user.name === "string" ? pk.user.name : "",
        displayName: typeof pk.user.displayName === "string" ? pk.user.displayName : "",
      },
      algs: (pk.pubKeyCredParams || []).filter((p) => p && (!p.type || p.type === "public-key")).map((p) => p.alg),
      exclude,
      attachment: typeof sel.authenticatorAttachment === "string" ? sel.authenticatorAttachment : null,
      residentKey: typeof sel.residentKey === "string" ? sel.residentKey : null,
      requireResidentKey: sel.requireResidentKey === true,
      userVerification: typeof sel.userVerification === "string" ? sel.userVerification : "preferred",
      timeout: typeof pk.timeout === "number" ? pk.timeout : null,
    };
  }

  function ask(request, signal, kind = "get") {
    return new Promise((resolve) => {
      const id = crypto.randomUUID();
      pending.set(id, resolve);
      post(stringify({ "vaultx-passkey": kind, id, request }), origin);
      if (signal) {
        signal.addEventListener(
          "abort",
          () => {
            if (!pending.delete(id)) return;
            post(stringify({ "vaultx-passkey": "abort", id }), origin);
            resolve({ aborted: true });
          },
          { once: true },
        );
      }
    });
  }

  function own(obj, props) {
    for (const [k, v] of Object.entries(props)) Object.defineProperty(obj, k, { value: v, enumerable: true });
    return obj;
  }

  /** Een PublicKeyCredential zoals de browser hem geeft (instanceof klopt, toJSON ook). */
  function credential(c) {
    const r = c.response;
    const response = own(Object.create(AuthenticatorAssertionResponse.prototype), {
      clientDataJSON: buffer(r.clientDataJSON),
      authenticatorData: buffer(r.authenticatorData),
      signature: buffer(r.signature),
      userHandle: r.userHandle ? buffer(r.userHandle) : null,
    });
    const attachment = c.authenticatorAttachment || "platform";
    const cred = own(Object.create(PublicKeyCredential.prototype), {
      id: c.id,
      rawId: buffer(c.rawId),
      type: "public-key",
      authenticatorAttachment: attachment,
      response,
    });
    Object.defineProperty(cred, "getClientExtensionResults", { value: () => ({}) });
    Object.defineProperty(cred, "toJSON", {
      value: () => ({
        id: c.id,
        rawId: c.rawId,
        type: "public-key",
        authenticatorAttachment: attachment,
        response: {
          clientDataJSON: r.clientDataJSON,
          authenticatorData: r.authenticatorData,
          signature: r.signature,
          ...(r.userHandle ? { userHandle: r.userHandle } : {}),
        },
        clientExtensionResults: {},
      }),
    });
    return cred;
  }

  /** Een nieuwe passkey zoals de browser hem geeft (AuthenticatorAttestationResponse). */
  function created(c) {
    const r = c.response;
    const response = own(Object.create(AuthenticatorAttestationResponse.prototype), {
      clientDataJSON: buffer(r.clientDataJSON),
      attestationObject: buffer(r.attestationObject),
    });
    const transports = [...r.transports];
    for (const [name, value] of [
      ["getTransports", () => [...transports]],
      ["getAuthenticatorData", () => buffer(r.authenticatorData)],
      ["getPublicKey", () => buffer(r.publicKey)],
      ["getPublicKeyAlgorithm", () => r.publicKeyAlgorithm],
    ]) Object.defineProperty(response, name, { value });
    const ext = c.clientExtensionResults || {};
    const cred = own(Object.create(PublicKeyCredential.prototype), {
      id: c.id,
      rawId: buffer(c.rawId),
      type: "public-key",
      authenticatorAttachment: c.authenticatorAttachment || "platform",
      response,
    });
    Object.defineProperty(cred, "getClientExtensionResults", { value: () => parse(stringify(ext)) });
    Object.defineProperty(cred, "toJSON", {
      value: () => ({
        id: c.id,
        rawId: c.rawId,
        type: "public-key",
        authenticatorAttachment: c.authenticatorAttachment || "platform",
        response: {
          clientDataJSON: r.clientDataJSON,
          attestationObject: r.attestationObject,
          authenticatorData: r.authenticatorData,
          publicKey: r.publicKey,
          publicKeyAlgorithm: r.publicKeyAlgorithm,
          transports: [...transports],
        },
        clientExtensionResults: parse(stringify(ext)),
      }),
    });
    return cred;
  }

  async function create(options) {
    const pk = options && options.publicKey;
    if (!pk || (options.mediation && options.mediation !== "optional" && options.mediation !== "required")) return callNativeCreate(options);
    const signal = options.signal;
    if (signal && signal.aborted) return callNativeCreate(options);
    let request;
    try {
      request = serializeCreate(pk);
    } catch {
      request = null;
    }
    if (!request) return callNativeCreate(options);
    const answer = await ask(request, signal, "create");
    if (answer.aborted) throw signal.reason ?? new DOMException("The operation was aborted.", "AbortError");
    if (answer.fallback) return callNativeCreate(options);
    if (answer.credential) return created(answer.credential);
    if (answer.error === "AbortError") throw new DOMException("The operation was aborted.", "AbortError");
    if (answer.error === "InvalidStateError")
      throw new DOMException("The user attempted to register an authenticator that contains one of the credentials already registered with the relying party.", "InvalidStateError");
    throw new DOMException(NOT_ALLOWED, "NotAllowedError");
  }

  async function get(options) {
    const pk = options && options.publicKey;
    if (!pk || (options.mediation && options.mediation !== "optional" && options.mediation !== "required")) return callNative(options);
    const signal = options.signal;
    if (signal && signal.aborted) return callNative(options);
    let request;
    try {
      request = serialize(pk);
    } catch {
      request = null;
    }
    if (!request) return callNative(options);
    const answer = await ask(request, signal);
    if (answer.aborted) throw signal.reason ?? new DOMException("The operation was aborted.", "AbortError");
    if (answer.fallback) return callNative(options);
    if (answer.credential) return credential(answer.credential);
    if (answer.error === "AbortError") throw new DOMException("The operation was aborted.", "AbortError");
    throw new DOMException(NOT_ALLOWED, "NotAllowedError");
  }

  // Als methode (geen prototype, zoals de echte); de pagina ziet een gewone functie "get".
  const wrapped = {
    get(options) {
      return get(options);
    },
  }.get;
  try {
    Object.defineProperty(creds, "get", { value: wrapped, configurable: true, writable: true, enumerable: false });
  } catch {
    /* de browser laat het niet toe: dan blijft alles zoals het was */
  }
  if (nativeCreate && typeof AuthenticatorAttestationResponse !== "undefined") {
    const wrappedCreate = {
      create(options) {
        return create(options);
      },
    }.create;
    try {
      Object.defineProperty(creds, "create", { value: wrappedCreate, configurable: true, writable: true, enumerable: false });
    } catch {
      /* zie hierboven */
    }
  }
})();
