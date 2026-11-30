/**
 * Een Send openen in de browser, zonder account: de sleutel zit in het #-deel van de link
 * (`/#/send/<id>/<sleutel>`) en gaat nooit naar de server.
 *
 * - Send-sleutel: HKDF-SHA256 van de 16 bytes uit de link, salt "bitwarden-send", info "send", 64 bytes.
 * - Wachtwoordbewijs: PBKDF2-SHA256(wachtwoord, 16 bytes uit de link, 100 000 rondes), base64.
 */
import { decryptText, decryptToBytes, encryptFromBytes, encryptText, importSymmetricKey, type UserKey } from "./crypto";

export const SEND_KDF_ITERATIONS = 100_000;

export interface SendLink {
  id: string;
  seed: Uint8Array<ArrayBuffer>;
}

function fromUrlB64(s: string): Uint8Array<ArrayBuffer> {
  const b64 = s.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (s.length % 4)) % 4);
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function toB64(data: Uint8Array): string {
  let s = "";
  for (const b of data) s += String.fromCharCode(b);
  return btoa(s);
}

/** Id en sleutel uit `#/send/<id>/<sleutel>` (zoals de CLI: de laatste twee delen). */
export function parseSendHash(hash: string): SendLink | null {
  const parts = hash.replace(/^#/, "").split("/").filter(Boolean);
  if (parts.length < 2) return null;
  const [id, key] = parts.slice(-2);
  if (!/^[A-Za-z0-9_-]{16,32}$/.test(id) || !/^[A-Za-z0-9_-]{16,}$/.test(key)) return null;
  try {
    const seed = fromUrlB64(key);
    return seed.length >= 16 ? { id, seed } : null;
  } catch {
    return null;
  }
}

export async function sendKey(seed: Uint8Array<ArrayBuffer>): Promise<UserKey> {
  const subtle = globalThis.crypto.subtle;
  const base = await subtle.importKey("raw", seed, "HKDF", false, ["deriveBits"]);
  const bits = await subtle.deriveBits(
    {
      name: "HKDF",
      hash: "SHA-256",
      salt: new TextEncoder().encode("bitwarden-send"),
      info: new TextEncoder().encode("send"),
    },
    base,
    512,
  );
  return importSymmetricKey(new Uint8Array(bits));
}

export async function sendPasswordProof(password: string, seed: Uint8Array<ArrayBuffer>): Promise<string> {
  const subtle = globalThis.crypto.subtle;
  const base = await subtle.importKey("raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveBits"]);
  const bits = await subtle.deriveBits(
    { name: "PBKDF2", hash: "SHA-256", salt: seed, iterations: SEND_KDF_ITERATIONS },
    base,
    256,
  );
  return toB64(new Uint8Array(bits));
}

export interface SendAccess {
  id: string;
  type: number;
  name: string;
  text: { text: string | null; hidden: boolean } | null;
  expirationDate: string | null;
  creatorIdentifier: string | null;
}

export interface OpenedSend {
  name: string;
  text: string;
  hidden: boolean;
  expirationDate: string | null;
  creator: string | null;
}

/** Fout bij het openen: `password` als er (opnieuw) een wachtwoord nodig is. */
export class SendError extends Error {
  constructor(
    message: string,
    readonly kind: "password" | "gone" | "other",
  ) {
    super(message);
  }
}

async function requestToken(id: string, proof: string | null): Promise<string> {
  const form = new URLSearchParams({
    grant_type: "send_access",
    client_id: "send",
    scope: "api.send.access",
    send_id: id,
  });
  if (proof) form.set("password_hash_b64", proof);
  const r = await fetch("/identity/connect/token", {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded", Accept: "application/json" },
    body: form,
  });
  const body = (await r.json().catch(() => ({}))) as Record<string, unknown>;
  if (r.ok && typeof body.access_token === "string") return body.access_token;
  const kind = body.send_access_error_type;
  if (kind === "password_hash_b64_required") throw new SendError("Deze Send is beveiligd met een wachtwoord.", "password");
  if (kind === "password_hash_b64_invalid") {
    const model = body.ErrorModel as { Message?: string } | undefined;
    throw new SendError(model?.Message ?? "Fout wachtwoord.", "password");
  }
  if (kind === "send_id_invalid")
    throw new SendError("Deze Send bestaat niet meer: verlopen, verwijderd of te vaak geopend.", "gone");
  throw new SendError("De Send kon niet geopend worden.", "other");
}

export async function openSend(link: SendLink, password: string | null): Promise<OpenedSend> {
  const proof = password ? await sendPasswordProof(password, link.seed) : null;
  const token = await requestToken(link.id, proof);
  const r = await fetch("/api/sends/access", { method: "POST", headers: { Authorization: `Bearer ${token}` } });
  if (r.status === 404) throw new SendError("Deze Send bestaat niet meer.", "gone");
  if (!r.ok) throw new SendError("De Send kon niet geopend worden.", "other");
  const send = (await r.json()) as SendAccess;
  if (send.type !== 0 || !send.text?.text) throw new SendError("Enkel tekst-Sends kan VaultX tonen.", "other");
  try {
    const key = await sendKey(link.seed);
    return {
      name: await decryptText(send.name, key),
      text: await decryptText(send.text.text, key),
      hidden: send.text.hidden,
      expirationDate: send.expirationDate,
      creator: send.creatorIdentifier,
    };
  } catch {
    throw new SendError("De sleutel in de link klopt niet. Kopieer de volledige link opnieuw.", "other");
  }
}

// --- Eigen Sends beheren in de webkluis ------------------------------------------------------

/** Een Send zoals de server hem aan de eigenaar geeft (versleuteld). */
export interface RawSend {
  id: string;
  accessId: string;
  type: number;
  name: string;
  notes: string | null;
  text: { text: string | null; hidden: boolean } | null;
  key: string;
  maxAccessCount: number | null;
  accessCount: number;
  password: string | null;
  disabled: boolean;
  hideEmail: boolean;
  revisionDate: string;
  expirationDate: string | null;
  deletionDate: string;
}

export interface SendView {
  id: string;
  name: string;
  text: string;
  hidden: boolean;
  link: string;
  accessCount: number;
  maxAccessCount: number | null;
  hasPassword: boolean;
  disabled: boolean;
  expirationDate: string | null;
  deletionDate: string;
  raw: RawSend;
}

export interface NewSend {
  name: string;
  text: string;
  hidden: boolean;
  password: string;
  maxAccessCount: number | null;
  deleteInDays: number;
  hideEmail: boolean;
}

function toUrlB64(data: Uint8Array): string {
  return toB64(data).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

/** De link zoals de Bitwarden-apps hem maken: de sleutel enkel in het #-deel. */
export function sendLink(origin: string, accessId: string, seed: Uint8Array): string {
  return `${origin}/#/send/${accessId}/${toUrlB64(seed)}`;
}

export async function decryptSend(raw: RawSend, userKey: UserKey, origin: string): Promise<SendView> {
  const seed = await decryptToBytes(raw.key, userKey);
  try {
    const key = await sendKey(seed.slice());
    return {
      id: raw.id,
      name: await decryptText(raw.name, key),
      text: raw.text?.text ? await decryptText(raw.text.text, key) : "",
      hidden: !!raw.text?.hidden,
      link: sendLink(origin, raw.accessId, seed),
      accessCount: raw.accessCount,
      maxAccessCount: raw.maxAccessCount,
      hasPassword: !!raw.password,
      disabled: raw.disabled,
      expirationDate: raw.expirationDate,
      deletionDate: raw.deletionDate,
      raw,
    };
  } finally {
    seed.fill(0);
  }
}

/** Body voor POST /api/sends, versleuteld zoals de Bitwarden-clients het doen. */
export async function encryptNewSend(input: NewSend, userKey: UserKey, now = new Date()): Promise<Record<string, unknown>> {
  const seed = globalThis.crypto.getRandomValues(new Uint8Array(16));
  try {
    const key = await sendKey(seed.slice());
    const deletion = new Date(now.getTime() + input.deleteInDays * 86_400_000);
    return {
      type: 0,
      name: await encryptText(input.name, key),
      notes: null,
      key: await encryptFromBytes(seed.slice(), userKey),
      text: { text: await encryptText(input.text, key), hidden: input.hidden },
      maxAccessCount: input.maxAccessCount,
      expirationDate: null,
      deletionDate: deletion.toISOString(),
      password: input.password ? await sendPasswordProof(input.password, seed.slice()) : null,
      emails: null,
      disabled: false,
      hideEmail: input.hideEmail,
      authType: input.password ? 1 : 2,
    };
  } finally {
    seed.fill(0);
  }
}
