// Herstelsleutel: een sleutel om af te drukken, voor als je je master password vergeet. Zonder herstelsleutel
// (of noodtoegang) is de kluis dan verloren: VaultX kent je master password niet en kan de items niet lezen.
//
// De herstelsleutel is 32 willekeurige bytes R, getoond als base32 (52 tekens in groepjes van 4). Uit R
// leidt de browser twee dingen af (HKDF-SHA256, zonder salt):
//   wrap = HKDF(R, "vaultx-recovery-wrap", 64 bytes): pakt de user key in (EncString type 2);
//   auth = HKDF(R, "vaultx-recovery-auth", 32 bytes): het bewijs; VaultX bewaart er enkel een SHA-256 van.
// VaultX ziet R en wrap nooit. Herstellen vraagt bovendien een verse VaultX-login (minder dan 10 minuten),
// en na 5 foute pogingen een kwartier wachten. Na een sleutelrotatie werkt een oude herstelsleutel niet meer.

import { api } from "../api/client";
import { t } from "../i18n/core";
import {
  ARGON2_DEFAULTS,
  deriveLogin,
  newPasswordFromWrapped,
  PBKDF2_ITERATIONS,
  wrapUserKeyWithKey,
  type UnlockParams,
} from "./crypto";

export const RECOVERY_BASE = "/api/v1/me/vault/recovery-key";

const ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
const enc = new TextEncoder();

export class RecoveryKeyFormatError extends Error {
  constructor() {
    super(t("vault.recoveryKey.badFormat"));
  }
}

function b64(bytes: Uint8Array): string {
  let bin = "";
  for (const b of bytes) bin += String.fromCharCode(b);
  return btoa(bin);
}

export function newRecoverySecret(): Uint8Array<ArrayBuffer> {
  return crypto.getRandomValues(new Uint8Array(32));
}

/** 32 bytes als base32 (RFC 4648, zonder =), in groepjes van 4 met een streepje. */
export function formatRecoveryKey(secret: Uint8Array): string {
  let bits = 0;
  let value = 0;
  let out = "";
  for (const byte of secret) {
    value = (value << 8) | byte;
    bits += 8;
    while (bits >= 5) {
      out += ALPHABET[(value >>> (bits - 5)) & 31];
      bits -= 5;
    }
  }
  if (bits > 0) out += ALPHABET[(value << (5 - bits)) & 31];
  return out.match(/.{1,4}/g)!.join("-");
}

/** Terug naar 32 bytes. Spaties, streepjes en kleine letters mogen; 0, 1 en 8 worden O, I en B. */
export function parseRecoveryKey(text: string): Uint8Array<ArrayBuffer> {
  const clean = text
    .toUpperCase()
    .replace(/[\s\-_.]/g, "")
    .replace(/0/g, "O")
    .replace(/1/g, "I")
    .replace(/8/g, "B");
  if (clean.length !== 52) throw new RecoveryKeyFormatError();
  const out = new Uint8Array(32);
  let bits = 0;
  let value = 0;
  let i = 0;
  for (const ch of clean) {
    const v = ALPHABET.indexOf(ch);
    if (v < 0) throw new RecoveryKeyFormatError();
    value = ((value << 5) | v) & 0xfff;
    bits += 5;
    if (bits >= 8) {
      out[i++] = (value >>> (bits - 8)) & 0xff;
      bits -= 8;
    }
  }
  // 52 tekens = 260 bits: de laatste 4 zijn opvulling en moeten 0 zijn (een tikfout valt zo vaak al op).
  if (value & ((1 << bits) - 1)) throw new RecoveryKeyFormatError();
  return out;
}

async function hkdf(secret: Uint8Array<ArrayBuffer>, info: string, length: number): Promise<Uint8Array<ArrayBuffer>> {
  const key = await crypto.subtle.importKey("raw", secret, "HKDF", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits(
    { name: "HKDF", hash: "SHA-256", salt: new Uint8Array(), info: enc.encode(info) },
    key,
    length * 8,
  );
  return new Uint8Array(bits);
}

/** De sleutel die de user key inpakt (64 bytes) en het bewijs voor VaultX (base64 van 32 bytes). */
export async function deriveRecovery(secret: Uint8Array<ArrayBuffer>): Promise<{ wrap: Uint8Array<ArrayBuffer>; auth: string }> {
  const wrap = await hkdf(secret, "vaultx-recovery-wrap", 64);
  const auth = await hkdf(secret, "vaultx-recovery-auth", 32);
  try {
    return { wrap, auth: b64(auth) };
  } finally {
    auth.fill(0);
  }
}

export interface RecoveryKeyStatus {
  exists: boolean;
  valid: boolean;
  created_at: string | null;
  used_at: string | null;
}

/** Een (nieuwe) herstelsleutel maken: geeft de tekst om af te drukken. Een vorige werkt daarna niet meer. */
export async function createRecoveryKey(params: UnlockParams, masterPassword: string): Promise<string> {
  const { masterKey, loginHash } = await deriveLogin(params, masterPassword);
  const secret = newRecoverySecret();
  let wrap: Uint8Array<ArrayBuffer> | null = null;
  try {
    const { user_key } = await api.post<{ user_key: string }>("/api/v1/me/vault/unlock", {
      master_password_hash: loginHash,
    });
    const derived = await deriveRecovery(secret);
    wrap = derived.wrap;
    const encUserKey = await wrapUserKeyWithKey(masterKey, user_key, wrap);
    await api.post<RecoveryKeyStatus>(RECOVERY_BASE, {
      master_password_hash: loginHash,
      enc_user_key: encUserKey,
      auth: derived.auth,
    });
    return formatRecoveryKey(secret);
  } finally {
    masterKey.fill(0);
    secret.fill(0);
    wrap?.fill(0);
  }
}

interface StartOut {
  enc_user_key: string;
  kdf: number;
  kdf_iterations: number;
  kdf_memory: number | null;
  kdf_parallelism: number | null;
}

/**
 * De sleutelafleiding voor het nieuwe master password: dezelfde als nu, behalve als die onder de
 * ondergrens van de server ligt (een oude kluis met 100.000 PBKDF2-iteraties, of een import). VaultX
 * weigert dan het nieuwe master password, dus herstellen zou nooit lukken; dan de standaard van nu.
 */
export function recoveryKdf(start: Pick<StartOut, "kdf" | "kdf_iterations" | "kdf_memory" | "kdf_parallelism">): Omit<UnlockParams, "salt"> {
  if (start.kdf === 1) {
    const ok =
      start.kdf_iterations >= 2 &&
      start.kdf_iterations <= 10 &&
      start.kdf_memory != null &&
      start.kdf_memory >= 16 &&
      start.kdf_memory <= 1024 &&
      start.kdf_parallelism != null &&
      start.kdf_parallelism >= 1 &&
      start.kdf_parallelism <= 16;
    return ok
      ? { kdf: 1, iterations: start.kdf_iterations, memory: start.kdf_memory, parallelism: start.kdf_parallelism }
      : { kdf: 1, ...ARGON2_DEFAULTS };
  }
  return { kdf: 0, iterations: Math.min(Math.max(start.kdf_iterations, PBKDF2_ITERATIONS), 2_000_000) };
}

/**
 * Master password vergeten: met de herstelsleutel een nieuw master password instellen. De sleutelafleiding
 * blijft zoals ze was (zie recoveryKdf). Alle apparaten worden afgemeld; de herstelsleutel blijft geldig.
 */
export async function recoverWithKey(salt: string, keyText: string, newPassword: string): Promise<void> {
  const secret = parseRecoveryKey(keyText);
  let wrap: Uint8Array<ArrayBuffer> | null = null;
  try {
    const derived = await deriveRecovery(secret);
    wrap = derived.wrap;
    const start = await api.post<StartOut>(`${RECOVERY_BASE}/start`, { auth: derived.auth });
    const payload = await newPasswordFromWrapped(start.enc_user_key, wrap, salt, newPassword, recoveryKdf(start));
    await api.post(`${RECOVERY_BASE}/finish`, { auth: derived.auth, ...payload });
  } finally {
    secret.fill(0);
    wrap?.fill(0);
  }
}
