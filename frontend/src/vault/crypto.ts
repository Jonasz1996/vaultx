// Sleutels voor een nieuwe kluis, afgeleid in de browser (WebCrypto), in het formaat van de
// Bitwarden-clients. Het master password en de onversleutelde sleutels verlaten de browser nooit;
// VaultX krijgt enkel de versleutelde user key, de versleutelde private key, de publieke sleutel
// en een afgeleide hash om logins te controleren.
//
//   master key  = PBKDF2-SHA256(master password, salt = e-mailadres, iteraties)
//   login-hash  = PBKDF2-SHA256(master key, master password, 1)            -> naar de server
//   stretched   = HKDF-Expand(master key, "enc") || HKDF-Expand(master key, "mac")
//   user key    = 64 willekeurige bytes (32 enc + 32 mac), versleuteld met de stretched key
//   RSA-2048    = sleutelpaar; private key (PKCS#8) versleuteld met de user key
//
// Versleuteling is EncString type 2: AES-256-CBC + HMAC-SHA256 over iv||ciphertext.
//
// Dit bestand gebruikt alleen globalThis.crypto en i18n/core.ts (zonder Vite of React), zodat de e2e-test
// het ook in Node kan draaien (met e2e/ts_resolve.mjs voor imports zonder extensie).

import { t } from "../i18n/core";

export const PBKDF2_ITERATIONS = 600_000;

export interface VaultEnrollPayload {
  salt: string;
  kdf: 0;
  kdf_iterations: number;
  master_password_hash: string;
  user_key: string;
  public_key: string;
  private_key: string;
}

const subtle = () => {
  const s = globalThis.crypto?.subtle;
  if (!s) throw new Error(t("vault.crypto.noWebCrypto"));
  return s;
};

const enc = new TextEncoder();

function toB64(data: ArrayBuffer | Uint8Array): string {
  const bytes = data instanceof Uint8Array ? data : new Uint8Array(data);
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}

function concat(...parts: Uint8Array[]): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let offset = 0;
  for (const p of parts) {
    out.set(p, offset);
    offset += p.length;
  }
  return out;
}

async function pbkdf2(password: Uint8Array<ArrayBuffer>, salt: Uint8Array<ArrayBuffer>, iterations: number): Promise<Uint8Array<ArrayBuffer>> {
  const key = await subtle().importKey("raw", password, "PBKDF2", false, ["deriveBits"]);
  const bits = await subtle().deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations }, key, 256);
  return new Uint8Array(bits);
}

async function hmacSha256(key: Uint8Array<ArrayBuffer>, data: Uint8Array<ArrayBuffer>): Promise<Uint8Array<ArrayBuffer>> {
  const k = await subtle().importKey("raw", key, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return new Uint8Array(await subtle().sign("HMAC", k, data));
}

/** HKDF-Expand voor één blok van 32 bytes (Bitwarden doet geen extract-stap). */
async function hkdfExpand32(prk: Uint8Array<ArrayBuffer>, info: string): Promise<Uint8Array<ArrayBuffer>> {
  return hmacSha256(prk, concat(enc.encode(info), new Uint8Array([1])));
}

/** EncString type 2. key = 64 bytes: eerste helft AES-sleutel, tweede helft MAC-sleutel. */
async function encryptType2(plain: Uint8Array<ArrayBuffer>, key: Uint8Array<ArrayBuffer>): Promise<string> {
  const iv = globalThis.crypto.getRandomValues(new Uint8Array(16));
  const aes = await subtle().importKey("raw", key.slice(0, 32), "AES-CBC", false, ["encrypt"]);
  const ct = new Uint8Array(await subtle().encrypt({ name: "AES-CBC", iv }, aes, plain));
  const mac = await hmacSha256(key.slice(32, 64), concat(iv, ct));
  return `2.${toB64(iv)}|${toB64(ct)}|${toB64(mac)}`;
}

function fromB64(s: string): Uint8Array<ArrayBuffer> {
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export function sameBytes(a: Uint8Array, b: Uint8Array): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a[i] ^ b[i];
  return diff === 0;
}

/** Ontsleutelt een EncString type 2 met een sleutel van 64 bytes; gooit bij een foute MAC. */
async function decryptType2(encString: string, key: Uint8Array<ArrayBuffer>): Promise<Uint8Array<ArrayBuffer>> {
  const m = /^2\.([^|]+)\|([^|]+)\|([^|]+)$/.exec(encString);
  if (!m) throw new Error(t("vault.crypto.unknownFormat"));
  const [iv, ct, mac] = [fromB64(m[1]), fromB64(m[2]), fromB64(m[3])];
  if (!sameBytes(await hmacSha256(key.slice(32, 64), concat(iv, ct)), mac)) throw new Error(t("vault.crypto.wrongKey"));
  const aes = await subtle().importKey("raw", key.slice(0, 32), "AES-CBC", false, ["decrypt"]);
  return new Uint8Array(await subtle().decrypt({ name: "AES-CBC", iv }, aes, ct));
}

/**
 * De user key van een ontgrendelde kluis, als niet-exporteerbare WebCrypto-sleutels.
 * Zo kan zelfs code in dezelfde pagina de ruwe sleutel niet meer uitlezen.
 */
export interface UserKey {
  aes: CryptoKey;
  mac: CryptoKey;
}

export interface UnlockParams {
  salt: string;
  kdf: number;
  iterations: number;
  /** Argon2id: geheugen in MiB en parallelisme. */
  memory?: number | null;
  parallelism?: number | null;
}

/** Bitwarden-standaard voor Argon2id. */
export const ARGON2_DEFAULTS = { iterations: 3, memory: 64, parallelism: 4 };

/**
 * Master key afleiden zoals de Bitwarden-clients.
 *   PBKDF2:   PBKDF2-SHA256(wachtwoord, salt, iteraties)
 *   Argon2id: Argon2id(wachtwoord, SHA-256(salt), iteraties, geheugen in KiB, parallelisme), 32 bytes
 * De ondergrenzen worden hier gecontroleerd: een (gecompromitteerde) server die 1 iteratie
 * terugstuurt, zou anders een login-hash krijgen die offline in een oogwenk te kraken is.
 */
async function deriveMasterKey(params: UnlockParams, password: Uint8Array<ArrayBuffer>): Promise<Uint8Array<ArrayBuffer>> {
  const salt = enc.encode(params.salt);
  if (params.kdf === 0) {
    if (!Number.isInteger(params.iterations) || params.iterations < PBKDF2_ITERATIONS)
      throw new Error(t("vault.crypto.weakPbkdf2"));
    return pbkdf2(password, salt, params.iterations);
  }
  if (params.kdf === 1) {
    const { iterations } = params;
    const memory = params.memory ?? 0;
    const parallelism = params.parallelism ?? 0;
    if (!Number.isInteger(iterations) || iterations < 2 || memory < 16 || parallelism < 1)
      throw new Error(t("vault.crypto.weakArgon2"));
    const { argon2id } = await import("hash-wasm");
    const out = await argon2id({
      password,
      salt: new Uint8Array(await subtle().digest("SHA-256", salt)),
      iterations,
      memorySize: memory * 1024,
      parallelism,
      hashLength: 32,
      outputType: "binary",
    });
    return new Uint8Array(out);
  }
  throw new Error(t("vault.crypto.unknownKdf"));
}

/** Stap 1 van ontgrendelen: master key en login-hash afleiden (de hash gaat naar de server). */
export async function deriveLogin(params: UnlockParams, masterPassword: string) {
  const password = enc.encode(masterPassword);
  const masterKey = await deriveMasterKey(params, password);
  const loginHash = toB64(await pbkdf2(masterKey, password, 1));
  return { masterKey, loginHash };
}

async function stretchKey(masterKey: Uint8Array<ArrayBuffer>): Promise<Uint8Array<ArrayBuffer>> {
  return concat(await hkdfExpand32(masterKey, "enc"), await hkdfExpand32(masterKey, "mac"));
}

export interface PasswordChangePayload {
  current_master_password_hash: string;
  kdf: number;
  kdf_iterations: number;
  kdf_memory: number | null;
  kdf_parallelism: number | null;
  master_password_hash: string;
  user_key: string;
}

/**
 * Master password en/of sleutelafleiding wijzigen. De user key zelf blijft dezelfde (dus
 * alle items, mappen en notities blijven leesbaar); hij wordt enkel opnieuw ingepakt met de
 * nieuwe master key. `current` komt van deriveLogin met het huidige wachtwoord, `encUserKey`
 * van de server na controle van die login-hash.
 */
export async function changeMasterPassword(
  current: { masterKey: Uint8Array<ArrayBuffer>; loginHash: string },
  encUserKey: string,
  salt: string,
  newPassword: string,
  next: Omit<UnlockParams, "salt">,
): Promise<PasswordChangePayload> {
  const rawUserKey = await decryptType2(encUserKey, await stretchKey(current.masterKey));
  try {
    if (rawUserKey.length !== 64) throw new Error(t("vault.crypto.unexpectedUserKey"));
    const fresh = await deriveLogin({ ...next, salt }, newPassword);
    return {
      current_master_password_hash: current.loginHash,
      kdf: next.kdf,
      kdf_iterations: next.iterations,
      kdf_memory: next.kdf === 1 ? (next.memory ?? null) : null,
      kdf_parallelism: next.kdf === 1 ? (next.parallelism ?? null) : null,
      master_password_hash: fresh.loginHash,
      user_key: await encryptType2(rawUserKey, await stretchKey(fresh.masterKey)),
    };
  } finally {
    rawUserKey.fill(0);
  }
}

/**
 * Sleutelrotatie (backlog 203): een nieuwe user key, ingepakt met de master key van het (nieuwe of
 * hetzelfde) master password, zoals changeMasterPassword maar met een andere sleutel erin. Het
 * inpakken wordt meteen gecontroleerd. `raw` is de nieuwe sleutel: nodig om hem voor noodtoegang te
 * versleutelen; wis hem daarna (fill(0)).
 */
export async function rotationPayload(
  current: { masterKey: Uint8Array<ArrayBuffer>; loginHash: string },
  salt: string,
  newPassword: string,
  next: Omit<UnlockParams, "salt">,
): Promise<{ payload: PasswordChangePayload; raw: Uint8Array<ArrayBuffer> }> {
  const raw = globalThis.crypto.getRandomValues(new Uint8Array(64));
  const fresh = await deriveLogin({ ...next, salt }, newPassword);
  try {
    const stretched = await stretchKey(fresh.masterKey);
    const userKey = await encryptType2(raw, stretched);
    const check = await decryptType2(userKey, stretched);
    const ok = sameBytes(check, raw);
    check.fill(0);
    stretched.fill(0);
    if (!ok) throw new Error(t("vault.crypto.newKeyCheckFailed"));
    return {
      payload: {
        current_master_password_hash: current.loginHash,
        kdf: next.kdf,
        kdf_iterations: next.iterations,
        kdf_memory: next.kdf === 1 ? (next.memory ?? null) : null,
        kdf_parallelism: next.kdf === 1 ? (next.parallelism ?? null) : null,
        master_password_hash: fresh.loginHash,
        user_key: userKey,
      },
      raw,
    };
  } catch (err) {
    raw.fill(0);
    throw err;
  } finally {
    fresh.masterKey.fill(0);
  }
}

/** SHA-256 (hex) van een publieke sleutel (base64 SPKI), zoals de vingerafdruk bij noodtoegang. */
export async function publicKeyFingerprint(publicKeyB64: string): Promise<string> {
  const digest = new Uint8Array(await subtle().digest("SHA-256", fromB64(publicKeyB64)));
  return Array.from(digest, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** Stap 2: de user key uitpakken die de server na controle van de login-hash teruggeeft. */
export async function openUserKey(masterKey: Uint8Array<ArrayBuffer>, encUserKey: string): Promise<UserKey> {
  const raw = await decryptType2(encUserKey, await stretchKey(masterKey));
  if (raw.length !== 64) throw new Error(t("vault.crypto.unexpectedUserKey"));
  try {
    return {
      aes: await subtle().importKey("raw", raw.slice(0, 32), "AES-CBC", false, ["encrypt", "decrypt"]),
      mac: await subtle().importKey("raw", raw.slice(32, 64), { name: "HMAC", hash: "SHA-256" }, false, [
        "sign",
        "verify",
      ]),
    };
  } finally {
    raw.fill(0);
  }
}

/** Tekst versleutelen met de user key (EncString type 2, leesbaar voor de Bitwarden-SDK). */
export async function encryptText(text: string, key: UserKey): Promise<string> {
  const iv = globalThis.crypto.getRandomValues(new Uint8Array(16));
  const ct = new Uint8Array(await subtle().encrypt({ name: "AES-CBC", iv }, key.aes, enc.encode(text)));
  const mac = new Uint8Array(await subtle().sign("HMAC", key.mac, concat(iv, ct)));
  return `2.${toB64(iv)}|${toB64(ct)}|${toB64(mac)}`;
}

export async function decryptText(encString: string, key: UserKey): Promise<string> {
  const m = /^2\.([^|]+)\|([^|]+)\|([^|]+)$/.exec(encString);
  if (!m) throw new Error(t("vault.crypto.unknownFormat"));
  const [iv, ct, mac] = [fromB64(m[1]), fromB64(m[2]), fromB64(m[3])];
  if (!(await subtle().verify("HMAC", key.mac, mac, concat(iv, ct)))) throw new Error(t("vault.crypto.noteDamaged"));
  return new TextDecoder().decode(await subtle().decrypt({ name: "AES-CBC", iv }, key.aes, ct));
}

/** Bestand versleutelen als EncArrayBuffer (zoals Bitwarden-bijlagen): 2 | iv | mac | ct. */
export async function encryptBytes(data: Uint8Array<ArrayBuffer>, key: UserKey): Promise<Uint8Array<ArrayBuffer>> {
  const iv = globalThis.crypto.getRandomValues(new Uint8Array(16));
  const ct = new Uint8Array(await subtle().encrypt({ name: "AES-CBC", iv }, key.aes, data));
  const mac = new Uint8Array(await subtle().sign("HMAC", key.mac, concat(iv, ct)));
  return concat(new Uint8Array([2]), iv, mac, ct);
}

export async function decryptBytes(buf: Uint8Array<ArrayBuffer>, key: UserKey): Promise<Uint8Array<ArrayBuffer>> {
  if (buf.length < 65 || buf[0] !== 2) throw new Error(t("vault.crypto.unknownFormat"));
  const iv = buf.slice(1, 17);
  const mac = buf.slice(17, 49);
  const ct = buf.slice(49);
  if (!(await subtle().verify("HMAC", key.mac, mac, concat(iv, ct)))) throw new Error(t("vault.crypto.attachmentDamaged"));
  return new Uint8Array(await subtle().decrypt({ name: "AES-CBC", iv }, key.aes, ct));
}

/** Ruwe bytes uit een EncString (bv. een itemsleutel of bijlagesleutel). */
export async function decryptToBytes(encString: string, key: UserKey): Promise<Uint8Array<ArrayBuffer>> {
  const m = /^2\.([^|]+)\|([^|]+)\|([^|]+)$/.exec(encString);
  if (!m) throw new Error(t("vault.crypto.unknownFormat"));
  const [iv, ct, mac] = [fromB64(m[1]), fromB64(m[2]), fromB64(m[3])];
  if (!(await subtle().verify("HMAC", key.mac, mac, concat(iv, ct)))) throw new Error(t("vault.crypto.dataDamaged"));
  return new Uint8Array(await subtle().decrypt({ name: "AES-CBC", iv }, key.aes, ct));
}

/** Ruwe bytes versleutelen tot een EncString (type 2). */
export async function encryptFromBytes(data: Uint8Array<ArrayBuffer>, key: UserKey): Promise<string> {
  const iv = globalThis.crypto.getRandomValues(new Uint8Array(16));
  const ct = new Uint8Array(await subtle().encrypt({ name: "AES-CBC", iv }, key.aes, data));
  const mac = new Uint8Array(await subtle().sign("HMAC", key.mac, concat(iv, ct)));
  return `2.${toB64(iv)}|${toB64(ct)}|${toB64(mac)}`;
}

/** 64 ruwe bytes (32 enc + 32 mac) als niet-exporteerbare sleutel; de bytes worden gewist. */
export async function importSymmetricKey(raw: Uint8Array<ArrayBuffer>): Promise<UserKey> {
  try {
    if (raw.length !== 64) throw new Error(t("vault.crypto.unexpectedKeyLength"));
    return {
      aes: await subtle().importKey("raw", raw.slice(0, 32), "AES-CBC", false, ["encrypt", "decrypt"]),
      mac: await subtle().importKey("raw", raw.slice(32, 64), { name: "HMAC", hash: "SHA-256" }, false, [
        "sign",
        "verify",
      ]),
    };
  } finally {
    raw.fill(0);
  }
}

/**
 * Kluis ontgrendelen met een passkey (backlog 264). De PRF-uitvoer van de passkey (32 bytes) wordt
 * uitgerekt zoals een master key (HKDF-Expand "enc" en "mac", zoals Bitwarden met zijn PRF-sleutel) en
 * pakt de ruwe user key in (EncString type 2). VaultX bewaart enkel dat resultaat; zonder de passkey
 * opent niemand het.
 */
export async function wrapUserKeyWithPrf(
  masterKey: Uint8Array<ArrayBuffer>,
  encUserKey: string,
  prf: Uint8Array<ArrayBuffer>,
): Promise<string> {
  if (prf.length < 32) throw new Error(t("vault.crypto.unexpectedPrf"));
  const stretched = await stretchKey(prf);
  try {
    return await wrapUserKeyWithKey(masterKey, encUserKey, stretched);
  } finally {
    stretched.fill(0);
  }
}

/**
 * De ruwe user key inpakken met een andere sleutel van 64 bytes (32 enc + 32 mac): voor een passkey of
 * de herstelsleutel. Meteen gecontroleerd: een fout hier mag nooit iets opleveren dat niets opent.
 */
export async function wrapUserKeyWithKey(
  masterKey: Uint8Array<ArrayBuffer>,
  encUserKey: string,
  wrapKey: Uint8Array<ArrayBuffer>,
): Promise<string> {
  if (wrapKey.length !== 64) throw new Error(t("vault.crypto.unexpectedKeyLength"));
  let raw: Uint8Array<ArrayBuffer> | null = null;
  let check: Uint8Array<ArrayBuffer> | null = null;
  try {
    raw = await decryptType2(encUserKey, await stretchKey(masterKey));
    if (raw.length !== 64) throw new Error(t("vault.crypto.unexpectedUserKey"));
    const wrapped = await encryptType2(raw, wrapKey);
    check = await decryptType2(wrapped, wrapKey);
    if (!sameBytes(check, raw)) throw new Error(t("vault.crypto.wrappedKeyMismatch"));
    return wrapped;
  } finally {
    raw?.fill(0);
    check?.fill(0);
  }
}

/**
 * Master password vergeten (herstelsleutel): de user key uitpakken met `wrapKey` en opnieuw inpakken met
 * een nieuw master password, zoals changeMasterPassword maar zonder het oude wachtwoord.
 */
export async function newPasswordFromWrapped(
  wrapped: string,
  wrapKey: Uint8Array<ArrayBuffer>,
  salt: string,
  newPassword: string,
  next: Omit<UnlockParams, "salt">,
): Promise<Omit<PasswordChangePayload, "current_master_password_hash">> {
  const rawUserKey = await decryptType2(wrapped, wrapKey);
  try {
    if (rawUserKey.length !== 64) throw new Error(t("vault.crypto.unexpectedUserKey"));
    const fresh = await deriveLogin({ ...next, salt }, newPassword);
    try {
      return {
        kdf: next.kdf,
        kdf_iterations: next.iterations,
        kdf_memory: next.kdf === 1 ? (next.memory ?? null) : null,
        kdf_parallelism: next.kdf === 1 ? (next.parallelism ?? null) : null,
        master_password_hash: fresh.loginHash,
        user_key: await encryptType2(rawUserKey, await stretchKey(fresh.masterKey)),
      };
    } finally {
      fresh.masterKey.fill(0);
    }
  } finally {
    rawUserKey.fill(0);
  }
}

/** De user key uitpakken met de PRF-uitvoer van de passkey (backlog 264). */
export async function openUserKeyWithPrf(wrapped: string, prf: Uint8Array<ArrayBuffer>): Promise<UserKey> {
  const stretched = await stretchKey(prf);
  try {
    return await importSymmetricKey(await decryptType2(wrapped, stretched));
  } finally {
    stretched.fill(0);
  }
}

/** SHA-256 in base64, zoals de uriChecksum van Bitwarden. */
export async function sha256B64(text: string): Promise<string> {
  return toB64(await subtle().digest("SHA-256", enc.encode(text)));
}

/** Normalisatie zoals de clients: e-mailadres zonder spaties, kleine letters. */
export function normalizeSalt(email: string): string {
  return email.trim().toLowerCase();
}

export async function createVaultKeys(
  email: string,
  masterPassword: string,
  iterations = PBKDF2_ITERATIONS,
): Promise<VaultEnrollPayload> {
  const salt = normalizeSalt(email);
  const password = enc.encode(masterPassword);
  const masterKey = await pbkdf2(password, enc.encode(salt), iterations);
  const loginHash = await pbkdf2(masterKey, password, 1);
  const stretched = concat(await hkdfExpand32(masterKey, "enc"), await hkdfExpand32(masterKey, "mac"));

  const userKey = globalThis.crypto.getRandomValues(new Uint8Array(64));
  const rsa = await subtle().generateKey(
    { name: "RSA-OAEP", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-1" },
    true,
    ["encrypt", "decrypt"],
  );
  const spki = await subtle().exportKey("spki", rsa.publicKey);
  const pkcs8 = new Uint8Array(await subtle().exportKey("pkcs8", rsa.privateKey));

  return {
    salt,
    kdf: 0,
    kdf_iterations: iterations,
    master_password_hash: toB64(loginHash),
    user_key: await encryptType2(userKey, stretched),
    public_key: toB64(spki),
    private_key: await encryptType2(pkcs8, userKey),
  };
}

/** Sleutelafleiding van een export met wachtwoord, zoals in het bestand (Bitwarden: PBKDF2 of Argon2id). */
export interface ExportKdf {
  salt: string;
  kdfType: number;
  kdfIterations: number;
  kdfMemory?: number | null;
  kdfParallelism?: number | null;
}

/**
 * De sleutel van een export met wachtwoord (64 bytes): de master key uit het wachtwoord en de salt
 * van het bestand, uitgerekt met HKDF, zoals Bitwarden. Anders dan bij ontgrendelen gelden hier geen
 * ondergrenzen (een oude export met 100.000 iteraties moet nog open), enkel grenzen tegen een bestand
 * dat de browser laat vastlopen.
 */
async function exportKeyBytes(password: string, kdf: ExportKdf): Promise<Uint8Array<ArrayBuffer>> {
  const pw = enc.encode(password);
  let master: Uint8Array<ArrayBuffer>;
  if (kdf.kdfType === 0) {
    if (!Number.isInteger(kdf.kdfIterations) || kdf.kdfIterations < 1 || kdf.kdfIterations > 10_000_000)
      throw new Error(t("vault.crypto.exportKdfInvalid"));
    master = await pbkdf2(pw, enc.encode(kdf.salt), kdf.kdfIterations);
  } else if (kdf.kdfType === 1) {
    const memory = kdf.kdfMemory ?? 0;
    const parallelism = kdf.kdfParallelism ?? 0;
    if (!Number.isInteger(kdf.kdfIterations) || kdf.kdfIterations < 1 || kdf.kdfIterations > 100)
      throw new Error(t("vault.crypto.exportKdfInvalid"));
    if (!Number.isInteger(memory) || memory < 1 || memory > 1024 || !Number.isInteger(parallelism) || parallelism < 1 || parallelism > 16)
      throw new Error(t("vault.crypto.exportKdfInvalid"));
    const { argon2id } = await import("hash-wasm");
    master = new Uint8Array(
      await argon2id({
        password: pw,
        salt: new Uint8Array(await subtle().digest("SHA-256", enc.encode(kdf.salt))),
        iterations: kdf.kdfIterations,
        memorySize: memory * 1024,
        parallelism,
        hashLength: 32,
        outputType: "binary",
      }),
    );
  } else {
    throw new Error(t("vault.crypto.exportKdfUnknown"));
  }
  try {
    return await stretchKey(master);
  } finally {
    master.fill(0);
    pw.fill(0);
  }
}

/**
 * Export met wachtwoord in het standaardformaat van Bitwarden ("JSON, met wachtwoord beveiligd"):
 * PBKDF2-SHA256 met een eigen salt, de JSON als EncString type 2. Bitwarden, Vaultwarden en VaultX
 * lezen dit bestand met enkel het wachtwoord.
 */
export async function encryptExport(plainJson: string, password: string, iterations = PBKDF2_ITERATIONS): Promise<string> {
  if (!password) throw new Error(t("vault.crypto.exportPasswordMissing"));
  const salt = toB64(globalThis.crypto.getRandomValues(new Uint8Array(16)));
  const key = await exportKeyBytes(password, { salt, kdfType: 0, kdfIterations: iterations });
  try {
    const validation = await encryptType2(enc.encode(globalThis.crypto.randomUUID()), key);
    const data = await encryptType2(enc.encode(plainJson), key);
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

export class ExportPasswordError extends Error {}

/** Een export met wachtwoord openen (ook van Bitwarden, met PBKDF2 of Argon2id). */
export async function decryptExport(fileJson: string, password: string): Promise<string> {
  const f = JSON.parse(fileJson) as ExportKdf & { encKeyValidation_DO_NOT_EDIT?: unknown; data?: unknown };
  if (typeof f.salt !== "string" || typeof f.data !== "string" || typeof f.encKeyValidation_DO_NOT_EDIT !== "string")
    throw new Error(t("vault.crypto.notPasswordExport"));
  const key = await exportKeyBytes(password, f);
  try {
    try {
      await decryptType2(f.encKeyValidation_DO_NOT_EDIT, key);
    } catch {
      throw new ExportPasswordError(t("vault.crypto.wrongExportPassword"));
    }
    return new TextDecoder().decode(await decryptType2(f.data, key));
  } finally {
    key.fill(0);
  }
}

/** Een nieuwe sleutel (64 bytes) voor één bestand, met de base64-vorm om hem versleuteld mee te geven. */
export async function newFileKey(): Promise<{ key: UserKey; b64: string }> {
  const raw = globalThis.crypto.getRandomValues(new Uint8Array(64));
  const b64 = toB64(raw);
  return { key: await importSymmetricKey(raw), b64 };
}

/** De sleutel van een bestand uit zijn base64-vorm (newFileKey). */
export async function fileKey(b64: string): Promise<UserKey> {
  let raw: Uint8Array<ArrayBuffer>;
  try {
    raw = fromB64(b64);
  } catch {
    throw new Error(t("vault.crypto.attachmentKeyInvalid"));
  }
  if (raw.length !== 64) throw new Error(t("vault.crypto.attachmentKeyInvalid"));
  return importSymmetricKey(raw);
}

// --- Gedeelde kluizen: organisatiesleutel per lid (EncString type 4, RSA-OAEP met SHA-1) -------
// Zoals Bitwarden: de organisatiesleutel (64 bytes) gaat versleuteld met de publieke sleutel van
// elk lid naar de server. Enkel het lid zelf opent hem met zijn private key.

const RSA_OAEP = { name: "RSA-OAEP", hash: "SHA-1" } as const;

/** De eigen private key (PKCS#8, versleuteld met de user key), enkel bruikbaar om te ontsleutelen. */
export async function openPrivateKey(encPrivateKey: string, userKey: UserKey): Promise<CryptoKey> {
  const pkcs8 = await decryptToBytes(encPrivateKey, userKey);
  try {
    return await subtle().importKey("pkcs8", pkcs8, RSA_OAEP, false, ["decrypt"]);
  } finally {
    pkcs8.fill(0);
  }
}

/**
 * De eigen publieke sleutel (SPKI, base64), afgeleid uit de eigen private key zoals de Bitwarden-apps
 * dat doen: niet de kopie op de server, want net die moet de vingerafdrukzin controleren.
 */
export async function ownPublicKey(encPrivateKey: string, userKey: UserKey): Promise<string> {
  const pkcs8 = await decryptToBytes(encPrivateKey, userKey);
  try {
    const priv = await subtle().importKey("pkcs8", pkcs8, RSA_OAEP, true, ["decrypt"]);
    const { n, e } = await subtle().exportKey("jwk", priv);
    const pub = await subtle().importKey("jwk", { kty: "RSA", n, e, alg: "RSA-OAEP", ext: true }, RSA_OAEP, true, ["encrypt"]);
    return toB64(await subtle().exportKey("spki", pub));
  } finally {
    pkcs8.fill(0);
  }
}

// Vingerafdrukzin (backlog 187), zoals Bitwarden: wie een gedeelde kluis of noodtoegang voor iemand
// versleutelt, vergelijkt eerst vijf woorden met wat die persoon zelf ziet. Verschillen ze, dan is de
// publieke sleutel die de server gaf niet van die persoon (ETH Zürich 2026, BW01/BW09).
//   vingerafdruk = HKDF-Expand(SHA-256(publieke sleutel als SPKI), info = gebruikers-id, 32 bytes)
//   woorden      = dat getal (big-endian), telkens modulo de woordenlijst (EFF, 7776): 5 woorden

/** De vingerafdrukzin ("woord-woord-woord-woord-woord") van publieke sleutel `publicKeyB64` van `userId`. */
export async function fingerprintPhrase(userId: string, publicKeyB64: string, words: readonly string[]): Promise<string> {
  const keyHash = new Uint8Array(await subtle().digest("SHA-256", fromB64(publicKeyB64)));
  const print = await hkdfExpand32(keyHash, userId);
  let rest = 0n;
  for (const b of print) rest = (rest << 8n) | BigInt(b);
  const size = BigInt(words.length);
  // Minstens 64 bits: 5 woorden van elk 12,9 bits.
  const count = Math.ceil(64 / Math.log2(words.length));
  const out: string[] = [];
  for (let i = 0; i < count; i++) {
    out.push(words[Number(rest % size)]);
    rest /= size;
  }
  return out.join("-");
}

/** Een organisatiesleutel (EncString type 4) openen met de eigen private key. */
export async function openOrgKey(enc: string, privateKey: CryptoKey): Promise<UserKey> {
  return importSymmetricKey(await openOrgKeyRaw(enc, privateKey));
}

/** De ruwe bytes van een organisatiesleutel, enkel om hem voor een nieuw lid te versleutelen. Wis ze na gebruik. */
export async function openOrgKeyRaw(enc: string, privateKey: CryptoKey): Promise<Uint8Array<ArrayBuffer>> {
  if (!enc.startsWith("4.")) throw new Error(t("vault.crypto.unknownKeyType"));
  return new Uint8Array(await subtle().decrypt(RSA_OAEP, privateKey, fromB64(enc.slice(2))));
}

/** Ruwe bytes versleutelen voor een publieke sleutel (SPKI, base64): EncString type 4. */
export async function wrapForPublicKey(publicKeyB64: string, raw: Uint8Array<ArrayBuffer>): Promise<string> {
  const pub = await subtle().importKey("spki", fromB64(publicKeyB64), RSA_OAEP, false, ["encrypt"]);
  return "4." + toB64(await subtle().encrypt(RSA_OAEP, pub, raw));
}

/**
 * De user key versleutelen voor een publieke sleutel (noodtoegang). De WebCrypto-sleutels van een
 * open kluis zijn niet exporteerbaar, dus de ruwe user key komt opnieuw uit het master password;
 * hij bestaat enkel even in het geheugen en wordt meteen gewist.
 */
export async function wrapUserKeyFor(
  params: UnlockParams,
  masterPassword: string,
  encUserKey: string,
  publicKeyB64: string,
): Promise<string> {
  const { masterKey } = await deriveLogin(params, masterPassword);
  let raw: Uint8Array<ArrayBuffer> | null = null;
  try {
    try {
      raw = await decryptType2(encUserKey, await stretchKey(masterKey));
    } catch {
      throw new Error(t("vault.crypto.wrongMaster"));
    }
    if (raw.length !== 64) throw new Error(t("vault.crypto.unexpectedUserKey"));
    return await wrapForPublicKey(publicKeyB64, raw);
  } finally {
    masterKey.fill(0);
    raw?.fill(0);
  }
}

/**
 * Noodtoegang overnemen (backlog 37): de user key van de eigenaar (versleuteld voor mijn publieke
 * sleutel) opnieuw inpakken met een nieuw master password, met de KDF en salt van de eigenaar.
 * Het nieuwe wachtwoord en de ruwe sleutel verlaten deze browser niet.
 */
export async function takeoverPayload(
  keyEncrypted: string,
  privateKey: CryptoKey,
  params: UnlockParams,
  newPassword: string,
): Promise<{ master_password_hash: string; user_key: string }> {
  const raw = await openOrgKeyRaw(keyEncrypted, privateKey);
  try {
    if (raw.length !== 64) throw new Error(t("vault.crypto.unexpectedUserKey"));
    const fresh = await deriveLogin(params, newPassword);
    try {
      return { master_password_hash: fresh.loginHash, user_key: await encryptType2(raw, await stretchKey(fresh.masterKey)) };
    } finally {
      fresh.masterKey.fill(0);
    }
  } finally {
    raw.fill(0);
  }
}

/** Een nieuwe organisatiesleutel: de ruwe bytes (om per lid te versleutelen) en de sleutel zelf. */
export async function newOrgKey(): Promise<{ raw: Uint8Array<ArrayBuffer>; key: UserKey }> {
  const raw = crypto.getRandomValues(new Uint8Array(64));
  return { raw, key: await importSymmetricKey(raw.slice()) };
}
