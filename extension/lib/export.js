// VaultX Invuller: je kluis exporteren zoals de Bitwarden-extensie (Instellingen > Kluis
// exporteren): JSON, CSV of JSON met een eigen wachtwoord. Zelfde formaat als de webkluis
// (frontend/src/vault/exportKit.ts en crypto.ts encryptExport), zodat Bitwarden, Vaultwarden en
// VaultX het bestand weer importeren. Enkel je eigen items (geen gedeelde kluizen), zonder de
// prullenbak en bijlagen; passkeys gaan mee (login.fido2, ontsleuteld door de achtergrond).
(function (root) {
  "use strict";
  const bw = () => root.VXBw;
  const enc = new TextEncoder();

  const IDENTITY_FIELDS = [
    "title", "firstName", "middleName", "lastName", "username", "company", "email", "phone", "ssn",
    "passportNumber", "licenseNumber", "address1", "address2", "address3", "postalCode", "city", "state", "country",
  ];
  const nz = (v) => (v ? v : null);
  const PBKDF2_ITERATIONS = 600000;

  /** Eén ontsleuteld item (lib/vault.js decryptCipher) in het exportformaat van Bitwarden. */
  function toExportItem(i) {
    const out = {
      id: i.id,
      organizationId: null,
      folderId: i.folderId || null,
      type: i.type,
      reprompt: i.reprompt ? 1 : 0,
      name: i.name,
      notes: nz(i.notes),
      favorite: Boolean(i.favorite),
      fields: (i.fields || []).map((f) => ({ name: nz(f.name), value: nz(f.value), type: f.type || 0, linkedId: f.linkedId ?? null })),
      passwordHistory: i.passwordHistory && i.passwordHistory.length ? i.passwordHistory.map((p) => ({ password: p.password, lastUsedDate: p.lastUsedDate || null })) : null,
      revisionDate: i.revisionDate || null,
      creationDate: i.creationDate || null,
      deletedDate: null,
      collectionIds: null,
    };
    if (i.type === 1) {
      const l = i.login || {};
      out.login = {
        uris: (l.uris || []).filter((u) => String(u.uri || "").trim()).map((u) => ({ match: u.match ?? null, uri: String(u.uri).trim() })),
        username: nz(l.username),
        password: nz(l.password),
        totp: nz(l.totp),
        fido2Credentials: (Array.isArray(l.fido2) ? l.fido2 : []).map((p) => ({
          credentialId: p.credentialId,
          keyType: p.keyType,
          keyAlgorithm: p.keyAlgorithm,
          keyCurve: p.keyCurve,
          keyValue: p.keyValue,
          rpId: p.rpId,
          userHandle: nz(p.userHandle),
          userName: nz(p.userName),
          counter: p.counter || "0",
          rpName: nz(p.rpName),
          userDisplayName: nz(p.userDisplayName),
          discoverable: p.discoverable || "false",
          creationDate: p.creationDate || null,
        })),
      };
    } else if (i.type === 2) out.secureNote = { type: 0 };
    else if (i.type === 3) {
      const c = i.card || {};
      out.card = { cardholderName: nz(c.cardholderName), brand: nz(c.brand), number: nz(c.number), expMonth: nz(c.expMonth), expYear: nz(c.expYear), code: nz(c.code) };
    } else if (i.type === 4) {
      out.identity = {};
      for (const k of IDENTITY_FIELDS) out.identity[k] = nz((i.identity || {})[k]);
    } else if (i.type === 5) {
      const s = i.sshKey || {};
      out.sshKey = { privateKey: s.privateKey || "", publicKey: s.publicKey || "", keyFingerprint: s.keyFingerprint || "" };
    }
    return out;
  }

  /** Persoonlijke items die meegaan: niet in een gedeelde kluis, niet in de prullenbak, niet kapot. */
  function exportable(items) {
    return (items || []).filter((i) => !i.organizationId && !i.deletedDate && !i.broken);
  }

  /** De onversleutelde JSON-export ("encrypted": false). */
  function toJson(items, folders) {
    return JSON.stringify(
      {
        encrypted: false,
        folders: (folders || []).map((f) => ({ id: f.id, name: f.name })),
        items: exportable(items).map(toExportItem),
      },
      null,
      2,
    );
  }

  /** Een CSV-cel: tussen aanhalingstekens als dat moet (komma, aanhalingsteken, regeleinde). */
  function cell(v) {
    const s = v == null ? "" : String(v);
    return /[",\r\n]/.test(s) || /^\s|\s$/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  }

  const CSV_HEADER = ["folder", "favorite", "type", "name", "notes", "fields", "reprompt", "login_uri", "login_username", "login_password", "login_totp"];

  /**
   * CSV zoals Bitwarden: enkel logins en notities (kaarten, identiteiten en SSH-sleutels kunnen
   * niet in CSV; daarvoor de JSON-export). Eigen velden als "naam: waarde" per regel.
   */
  function toCsv(items, folders) {
    const folderName = new Map((folders || []).map((f) => [f.id, f.name]));
    const rows = [CSV_HEADER.join(",")];
    for (const i of exportable(items)) {
      if (i.type !== 1 && i.type !== 2) continue;
      const l = i.login || {};
      rows.push(
        [
          folderName.get(i.folderId) || "",
          i.favorite ? 1 : "",
          i.type === 1 ? "login" : "note",
          i.name,
          i.notes || "",
          (i.fields || []).map((f) => `${f.name || ""}: ${f.value || ""}`).join("\n"),
          i.reprompt ? 1 : 0,
          i.type === 1 ? (l.uris || []).map((u) => String(u.uri || "").trim()).filter(Boolean).join(",") : "",
          i.type === 1 ? l.username || "" : "",
          i.type === 1 ? l.password || "" : "",
          i.type === 1 ? l.totp || "" : "",
        ]
          .map(cell)
          .join(","),
      );
    }
    return `${rows.join("\n")}\n`;
  }

  /** Hoeveel items in CSV niet meekunnen (kaarten, identiteiten, SSH-sleutels). */
  function csvSkipped(items) {
    return exportable(items).filter((i) => i.type !== 1 && i.type !== 2).length;
  }

  async function exportKey(password, salt, iterations) {
    const master = await bw().pbkdf2(enc.encode(password), enc.encode(salt), iterations);
    try {
      return await bw().stretch(master);
    } finally {
      master.fill(0);
    }
  }

  /** "JSON, met wachtwoord beveiligd" (PBKDF2-SHA256 met 600 000 rondes, zoals Bitwarden). */
  async function encryptJson(plainJson, password, iterations = PBKDF2_ITERATIONS) {
    if (!password) throw new Error("password");
    const salt = bw().toB64(globalThis.crypto.getRandomValues(new Uint8Array(16)));
    const key = await exportKey(password, salt, iterations);
    try {
      const validation = await bw().encryptBytes(enc.encode(globalThis.crypto.randomUUID()), key);
      const data = await bw().encryptBytes(enc.encode(plainJson), key);
      return JSON.stringify(
        {
          encrypted: true,
          passwordProtected: true,
          salt,
          kdfType: 0,
          kdfIterations: iterations,
          kdfMemory: null,
          kdfParallelism: null,
          encKeyValidation_DO_NOT_EDIT: validation,
          data,
        },
        null,
        2,
      );
    } finally {
      key.fill(0);
    }
  }

  /** Een export met wachtwoord weer openen (controle na het maken, en de tests). */
  async function decryptJson(fileJson, password) {
    const f = JSON.parse(fileJson);
    if (f.kdfType !== 0) throw new Error("kdf");
    const key = await exportKey(password, f.salt, f.kdfIterations);
    try {
      await bw().decryptBytes(f.encKeyValidation_DO_NOT_EDIT, key);
      return new TextDecoder().decode(await bw().decryptBytes(f.data, key));
    } finally {
      key.fill(0);
    }
  }

  const api = { toExportItem, exportable, toJson, toCsv, csvSkipped, encryptJson, decryptJson, CSV_HEADER, PBKDF2_ITERATIONS };
  root.VXExport = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(typeof globalThis !== "undefined" ? globalThis : self);
