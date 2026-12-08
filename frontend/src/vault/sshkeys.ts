// SSH-sleutels in de kluis (plugin ssh-kluis, backlog 118): het OpenSSH-formaat lezen en schrijven,
// de publieke sleutel en de vingerafdruk afleiden uit de private sleutel, en een nieuwe sleutel
// maken met WebCrypto. Gedeeld door de webkluis en vaultx-ssh-agent (Node 20+), dus enkel
// globalThis.crypto en geen Node-modules.
//
// Formaten (RFC 4253 voor het draadformaat, PROTOCOL.key van OpenSSH voor de private sleutel):
//   publieke sleutel  = string type || (ed25519: string x | rsa: mpint e, mpint n |
//                       ecdsa: string curve, string 0x04||x||y)
//   vingerafdruk      = "SHA256:" + base64(sha256(publieke sleutel)) zonder "="
//   private sleutel   = "openssh-key-v1\0" + cipher "none" + kdf "none" + 1 sleutel, zonder wachtzin:
//                       de kluis versleutelt hem al.

import type { FieldView, ItemView } from "./items";

export class SshKeyError extends Error {}

export type SshKeyType =
  | "ssh-ed25519"
  | "ssh-rsa"
  | "ecdsa-sha2-nistp256"
  | "ecdsa-sha2-nistp384"
  | "ecdsa-sha2-nistp521";

export interface SshPrivateKey {
  type: SshKeyType;
  /** De publieke sleutel in het draadformaat (het base64-deel van een authorized_keys-regel). */
  publicBlob: Uint8Array<ArrayBuffer>;
  comment: string;
  /** De private sleutel als JWK, voor WebCrypto of node:crypto. */
  jwk: JsonWebKey;
}

/** Wat de webkluis bij een SSH-item bewaart, zoals de Bitwarden-apps het tonen. */
export interface SshKeyFields {
  privateKey: string;
  publicKey: string;
  keyFingerprint: string;
}

const PASSPHRASE =
  "Deze sleutel heeft een wachtzin. De kluis versleutelt hem al: haal de wachtzin eraf met " +
  '`ssh-keygen -p -N "" -f <bestand>` (op een kopie) en plak hem dan.';

// --------------------------------------------------------------------------- bytes

const enc = new TextEncoder();
const dec = new TextDecoder();

function concat(...parts: Uint8Array[]): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}

function equal(a: Uint8Array, b: Uint8Array): boolean {
  return a.length === b.length && a.every((x, i) => x === b[i]);
}

export function toB64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

export function fromB64(text: string): Uint8Array<ArrayBuffer> {
  const clean = text.replace(/\s+/g, "").replace(/-/g, "+").replace(/_/g, "/");
  let bin: string;
  try {
    bin = atob(clean + "=".repeat((4 - (clean.length % 4)) % 4));
  } catch {
    throw new SshKeyError("Geen geldige base64 in de sleutel");
  }
  return Uint8Array.from(bin, (c) => c.charCodeAt(0));
}

const toB64url = (b: Uint8Array) => toB64(b).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");

function jwkBytes(jwk: JsonWebKey, name: keyof JsonWebKey): Uint8Array<ArrayBuffer> {
  const v = jwk[name];
  if (typeof v !== "string" || !v) throw new SshKeyError(`Sleutel mist ${String(name)}`);
  return fromB64(v);
}

/** Zonder voorloopnullen (de grootte van een mpint of JWK-getal). */
function trimZeros(b: Uint8Array<ArrayBuffer>): Uint8Array<ArrayBuffer> {
  let i = 0;
  while (i < b.length - 1 && b[i] === 0) i++;
  return b.slice(i);
}

/** Links aanvullen met nullen tot `size` bytes (coördinaten en d van een EC-sleutel). */
function padTo(b: Uint8Array<ArrayBuffer>, size: number): Uint8Array<ArrayBuffer> {
  const t = trimZeros(b);
  if (t.length > size) throw new SshKeyError("Ongeldige EC-sleutel");
  return concat(new Uint8Array(size - t.length), t);
}

class Reader {
  private at = 0;
  constructor(private readonly buf: Uint8Array<ArrayBuffer>) {}

  get rest(): number {
    return this.buf.length - this.at;
  }

  bytes(n: number): Uint8Array<ArrayBuffer> {
    if (n < 0 || this.at + n > this.buf.length) throw new SshKeyError("Sleutel is onvolledig of beschadigd");
    const out = this.buf.slice(this.at, this.at + n);
    this.at += n;
    return out;
  }

  uint32(): number {
    const b = this.bytes(4);
    return ((b[0] << 24) | (b[1] << 16) | (b[2] << 8) | b[3]) >>> 0;
  }

  string(): Uint8Array<ArrayBuffer> {
    return this.bytes(this.uint32());
  }

  text(): string {
    return dec.decode(this.string());
  }

  /** Een mpint als positief getal zonder voorloopnullen. */
  mpint(): Uint8Array<ArrayBuffer> {
    const b = this.string();
    if (b.length && b[0] & 0x80) throw new SshKeyError("Negatief getal in de sleutel");
    return trimZeros(b.length ? b : new Uint8Array(1));
  }
}

export class Writer {
  private parts: Uint8Array[] = [];

  raw(b: Uint8Array): this {
    this.parts.push(b);
    return this;
  }

  uint32(n: number): this {
    return this.raw(new Uint8Array([(n >>> 24) & 0xff, (n >>> 16) & 0xff, (n >>> 8) & 0xff, n & 0xff]));
  }

  string(v: Uint8Array | string): this {
    const b = typeof v === "string" ? enc.encode(v) : v;
    return this.uint32(b.length).raw(b);
  }

  /** Een positief getal als mpint (met een 0-byte ervoor als de hoogste bit gezet is). */
  mpint(v: Uint8Array<ArrayBuffer>): this {
    const t = trimZeros(v);
    if (t.length === 1 && t[0] === 0) return this.uint32(0);
    return this.string(t[0] & 0x80 ? concat(new Uint8Array([0]), t) : t);
  }

  get length(): number {
    return this.parts.reduce((n, p) => n + p.length, 0);
  }

  out(): Uint8Array<ArrayBuffer> {
    return concat(...this.parts);
  }
}

// --------------------------------------------------------------------------- publieke sleutel

const CURVES = {
  "P-256": { name: "nistp256", size: 32 },
  "P-384": { name: "nistp384", size: 48 },
  "P-521": { name: "nistp521", size: 66 },
} as const;
type Curve = keyof typeof CURVES;

function curveOf(name: string): Curve {
  const hit = (Object.keys(CURVES) as Curve[]).find((c) => CURVES[c].name === name);
  if (!hit) throw new SshKeyError(`Onbekende curve ${name}`);
  return hit;
}

/** Het draadformaat van de publieke sleutel, uit de JWK (privé of publiek). */
export function publicBlobOf(jwk: JsonWebKey): { type: SshKeyType; blob: Uint8Array<ArrayBuffer> } {
  if (jwk.kty === "OKP" && jwk.crv === "Ed25519") {
    return { type: "ssh-ed25519", blob: new Writer().string("ssh-ed25519").string(jwkBytes(jwk, "x")).out() };
  }
  if (jwk.kty === "RSA") {
    const blob = new Writer().string("ssh-rsa").mpint(jwkBytes(jwk, "e")).mpint(jwkBytes(jwk, "n")).out();
    return { type: "ssh-rsa", blob };
  }
  if (jwk.kty === "EC" && jwk.crv && jwk.crv in CURVES) {
    const { name, size } = CURVES[jwk.crv as Curve];
    const point = concat(new Uint8Array([4]), padTo(jwkBytes(jwk, "x"), size), padTo(jwkBytes(jwk, "y"), size));
    const type = `ecdsa-sha2-${name}` as SshKeyType;
    return { type, blob: new Writer().string(type).string(name).string(point).out() };
  }
  throw new SshKeyError("Dit sleuteltype wordt niet ondersteund (enkel Ed25519, RSA en ECDSA)");
}

/** De regel voor ~/.ssh/authorized_keys. */
export function publicKeyLine(type: SshKeyType, blob: Uint8Array, comment = ""): string {
  const c = comment.replace(/\s+/g, " ").trim();
  return `${type} ${toB64(blob)}${c ? ` ${c}` : ""}`;
}

/** Een regel "type base64 [commentaar]" lezen; null als het geen publieke SSH-sleutel is. */
export function parsePublicKeyLine(line: string): { type: string; blob: Uint8Array<ArrayBuffer>; comment: string } | null {
  const m = /^\s*(ssh-ed25519|ssh-rsa|ecdsa-sha2-nistp(?:256|384|521)|sk-[\w.@-]+)\s+([A-Za-z0-9+/=]+)(?:\s+(.*?))?\s*$/.exec(line);
  if (!m) return null;
  try {
    const blob = fromB64(m[2]);
    if (new Reader(blob).text() !== m[1]) return null;
    return { type: m[1], blob, comment: m[3] ?? "" };
  } catch {
    return null;
  }
}

/** Vingerafdruk zoals `ssh-keygen -l` en de Bitwarden-apps: SHA256:… zonder "=". */
export async function fingerprintOf(blob: Uint8Array<ArrayBuffer>): Promise<string> {
  const digest = new Uint8Array(await globalThis.crypto.subtle.digest("SHA-256", blob));
  return `SHA256:${toB64(digest).replace(/=+$/, "")}`;
}

// --------------------------------------------------------------------------- OpenSSH-formaat

const MAGIC = enc.encode("openssh-key-v1\0");
const BEGIN = "-----BEGIN OPENSSH PRIVATE KEY-----";
const END = "-----END OPENSSH PRIVATE KEY-----";

function bigint(b: Uint8Array): bigint {
  let n = 0n;
  for (const x of b) n = (n << 8n) | BigInt(x);
  return n;
}

function bytesOf(n: bigint): Uint8Array<ArrayBuffer> {
  const out: number[] = [];
  while (n > 0n) {
    out.unshift(Number(n & 0xffn));
    n >>= 8n;
  }
  return new Uint8Array(out.length ? out : [0]);
}

/** Een private sleutel in het OpenSSH-formaat (zoals ssh-keygen en Bitwarden ze maken). */
export function parseOpenSsh(text: string): SshPrivateKey {
  const start = text.indexOf(BEGIN);
  const end = text.indexOf(END);
  if (start < 0 || end < start) throw new SshKeyError("Geen OpenSSH-sleutel");
  const r = new Reader(fromB64(text.slice(start + BEGIN.length, end)));
  if (!equal(r.bytes(MAGIC.length), MAGIC)) throw new SshKeyError("Geen OpenSSH-sleutel (openssh-key-v1)");
  const cipher = r.text();
  const kdf = r.text();
  r.string(); // kdf-opties
  if (cipher !== "none" || kdf !== "none") throw new SshKeyError(PASSPHRASE);
  if (r.uint32() !== 1) throw new SshKeyError("Meer dan één sleutel in dit bestand: plak er één per item");
  const publicBlob = r.string();
  const p = new Reader(r.string());
  if (p.uint32() !== p.uint32()) throw new SshKeyError("Sleutel is beschadigd (controlegetallen verschillen)");
  const type = p.text();
  let jwk: JsonWebKey;
  if (type === "ssh-ed25519") {
    const x = p.string();
    const secret = p.string(); // seed || publieke sleutel
    if (x.length !== 32 || secret.length !== 64) throw new SshKeyError("Ongeldige Ed25519-sleutel");
    jwk = { kty: "OKP", crv: "Ed25519", x: toB64url(x), d: toB64url(secret.slice(0, 32)) };
  } else if (type === "ssh-rsa") {
    const [n, e, d, iqmp, pp, q] = [p.mpint(), p.mpint(), p.mpint(), p.mpint(), p.mpint(), p.mpint()];
    const D = bigint(d);
    const dp = bytesOf(D % (bigint(pp) - 1n));
    const dq = bytesOf(D % (bigint(q) - 1n));
    jwk = {
      kty: "RSA",
      n: toB64url(n),
      e: toB64url(e),
      d: toB64url(d),
      p: toB64url(pp),
      q: toB64url(q),
      dp: toB64url(dp),
      dq: toB64url(dq),
      qi: toB64url(iqmp),
    };
  } else if (type.startsWith("ecdsa-sha2-")) {
    const curve = curveOf(p.text());
    const { size } = CURVES[curve];
    const point = p.string();
    if (point.length !== 1 + 2 * size || point[0] !== 4) throw new SshKeyError("Ongeldige ECDSA-sleutel");
    jwk = {
      kty: "EC",
      crv: curve,
      x: toB64url(point.slice(1, 1 + size)),
      y: toB64url(point.slice(1 + size)),
      d: toB64url(padTo(p.mpint(), size)),
    };
  } else if (type.startsWith("sk-")) {
    throw new SshKeyError("Een FIDO-sleutel (sk-…) blijft op je beveiligingssleutel en hoort niet in de kluis");
  } else {
    throw new SshKeyError(`Sleuteltype ${type} wordt niet ondersteund (enkel Ed25519, RSA en ECDSA)`);
  }
  const comment = p.text();
  const derived = publicBlobOf(jwk);
  if (!equal(derived.blob, publicBlob)) throw new SshKeyError("Sleutel is beschadigd (publiek en privé passen niet)");
  return { type: derived.type, publicBlob, comment, jwk };
}

/** Terug naar het OpenSSH-formaat, zonder wachtzin, zoals `ssh-keygen -N ""`. */
export function encodeOpenSsh(key: SshPrivateKey): string {
  const { jwk } = key;
  const check = globalThis.crypto.getRandomValues(new Uint32Array(1))[0];
  const p = new Writer().uint32(check).uint32(check).string(key.type);
  if (key.type === "ssh-ed25519") {
    const x = jwkBytes(jwk, "x");
    p.string(x).string(concat(jwkBytes(jwk, "d"), x));
  } else if (key.type === "ssh-rsa") {
    for (const k of ["n", "e", "d", "qi", "p", "q"] as const) p.mpint(jwkBytes(jwk, k));
  } else {
    const { name, size } = CURVES[jwk.crv as Curve];
    const point = concat(new Uint8Array([4]), padTo(jwkBytes(jwk, "x"), size), padTo(jwkBytes(jwk, "y"), size));
    p.string(name).string(point).mpint(jwkBytes(jwk, "d"));
  }
  p.string(key.comment.replace(/[\r\n]+/g, " "));
  for (let i = 1; p.length % 8 !== 0; i++) p.raw(new Uint8Array([i]));
  const body = new Writer()
    .raw(MAGIC)
    .string("none")
    .string("none")
    .string(new Uint8Array(0))
    .uint32(1)
    .string(key.publicBlob)
    .string(p.out())
    .out();
  const lines = toB64(body).match(/.{1,70}/g) ?? [];
  return `${BEGIN}\n${lines.join("\n")}\n${END}\n`;
}

// --------------------------------------------------------------------------- PEM (PKCS#8, PKCS#1, SEC1)

interface Tlv {
  tag: number;
  start: number;
  end: number;
}

function tlv(buf: Uint8Array, at: number): Tlv {
  if (at + 2 > buf.length) throw new SshKeyError("Ongeldige PEM-sleutel");
  const tag = buf[at];
  let len = buf[at + 1];
  let p = at + 2;
  if (len & 0x80) {
    const n = len & 0x7f;
    if (n === 0 || n > 3 || p + n > buf.length) throw new SshKeyError("Ongeldige PEM-sleutel");
    len = 0;
    for (let i = 0; i < n; i++) len = (len << 8) | buf[p++];
  }
  if (p + len > buf.length) throw new SshKeyError("Ongeldige PEM-sleutel");
  return { tag, start: p, end: p + len };
}

function children(buf: Uint8Array, outer: Tlv): Tlv[] {
  const out: Tlv[] = [];
  for (let at = outer.start; at < outer.end; ) {
    const t = tlv(buf, at);
    out.push(t);
    at = t.end;
  }
  return out;
}

function derLength(n: number): number[] {
  if (n < 0x80) return [n];
  const out: number[] = [];
  for (; n > 0; n >>= 8) out.unshift(n & 0xff);
  return [0x80 | out.length, ...out];
}

function der(tag: number, ...parts: Uint8Array[]): Uint8Array<ArrayBuffer> {
  const body = concat(...parts);
  return concat(new Uint8Array([tag, ...derLength(body.length)]), body);
}

const OID = {
  rsa: new Uint8Array([0x06, 0x09, 0x2a, 0x86, 0x48, 0x86, 0xf7, 0x0d, 0x01, 0x01, 0x01]),
  ec: new Uint8Array([0x06, 0x07, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x02, 0x01]),
  ed25519: new Uint8Array([0x06, 0x03, 0x2b, 0x65, 0x70]),
};
const CURVE_OIDS: [Curve, Uint8Array][] = [
  ["P-256", new Uint8Array([0x06, 0x08, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x03, 0x01, 0x07])],
  ["P-384", new Uint8Array([0x06, 0x05, 0x2b, 0x81, 0x04, 0x00, 0x22])],
  ["P-521", new Uint8Array([0x06, 0x05, 0x2b, 0x81, 0x04, 0x00, 0x23])],
];

function pkcs8(algorithm: Uint8Array, key: Uint8Array): Uint8Array<ArrayBuffer> {
  return der(0x30, der(0x02, new Uint8Array([0])), algorithm, der(0x04, key));
}

/** PKCS#8 importeren met het algoritme uit de AlgorithmIdentifier, en terug als JWK. */
async function importPkcs8(body: Uint8Array<ArrayBuffer>): Promise<JsonWebKey> {
  const top = children(body, tlv(body, 0));
  const alg = top[1] && top[1].tag === 0x30 ? children(body, top[1]) : [];
  const oid = alg[0] ? body.slice(alg[0].start - 2, alg[0].end) : new Uint8Array(0);
  let params: RsaHashedImportParams | EcKeyImportParams | Algorithm;
  if (equal(oid, OID.rsa)) params = { name: "RSASSA-PKCS1-v1_5", hash: "SHA-256" };
  else if (equal(oid, OID.ed25519)) params = { name: "Ed25519" };
  else if (equal(oid, OID.ec) && alg[1]) {
    const curveOid = body.slice(alg[1].start - 2, alg[1].end);
    const hit = CURVE_OIDS.find(([, o]) => equal(o, curveOid));
    if (!hit) throw new SshKeyError("Onbekende curve in de PEM-sleutel");
    params = { name: "ECDSA", namedCurve: hit[0] };
  } else throw new SshKeyError("Dit sleuteltype wordt niet ondersteund (enkel Ed25519, RSA en ECDSA)");
  try {
    const key = await globalThis.crypto.subtle.importKey("pkcs8", body, params, true, ["sign"]);
    return await globalThis.crypto.subtle.exportKey("jwk", key);
  } catch {
    throw new SshKeyError("PEM-sleutel kon niet gelezen worden");
  }
}

/** SEC1 ("EC PRIVATE KEY") naar PKCS#8: de curve staat in [0] van de SEC1-structuur. */
function sec1ToPkcs8(body: Uint8Array): Uint8Array<ArrayBuffer> {
  const params = children(body, tlv(body, 0)).find((t) => t.tag === 0xa0);
  if (!params) throw new SshKeyError("EC-sleutel zonder curve");
  const curveOid = body.slice(params.start, params.end);
  return pkcs8(der(0x30, OID.ec, curveOid), body);
}

// --------------------------------------------------------------------------- lezen en maken

/** Een geplakte private sleutel lezen: OpenSSH, of PEM (PKCS#8, PKCS#1 "RSA", SEC1 "EC"). */
export async function readPrivateKey(text: string): Promise<SshPrivateKey> {
  const t = text.trim();
  if (!t) throw new SshKeyError("Geen private sleutel");
  if (t.startsWith("PuTTY-User-Key-File")) {
    throw new SshKeyError("Een PuTTY-sleutel (.ppk): zet hem eerst om naar OpenSSH met PuTTYgen (Conversions > Export OpenSSH key)");
  }
  if (t.includes(BEGIN)) return parseOpenSsh(t);
  const m = /-----BEGIN ([A-Z0-9 ]+)-----([\s\S]*?)-----END \1-----/.exec(t);
  if (!m) throw new SshKeyError("Geen private SSH-sleutel herkend (verwacht -----BEGIN … PRIVATE KEY-----)");
  const label = m[1];
  if (label === "ENCRYPTED PRIVATE KEY" || /Proc-Type:\s*4,ENCRYPTED/i.test(m[2])) throw new SshKeyError(PASSPHRASE);
  const body = fromB64(
    m[2]
      .split(/\r?\n/)
      .filter((l) => !l.includes(":"))
      .join(""),
  );
  let jwk: JsonWebKey;
  if (label === "PRIVATE KEY") jwk = await importPkcs8(body);
  else if (label === "RSA PRIVATE KEY") jwk = await importPkcs8(pkcs8(der(0x30, OID.rsa, new Uint8Array([0x05, 0x00])), body));
  else if (label === "EC PRIVATE KEY") jwk = await importPkcs8(sec1ToPkcs8(body));
  else throw new SshKeyError(`Geen private SSH-sleutel (${label.toLowerCase()})`);
  const { type, blob } = publicBlobOf(jwk);
  return { type, publicBlob: blob, comment: "", jwk };
}

/** Publieke sleutel en vingerafdruk bij een geplakte private sleutel (voor het SSH-item). */
export async function describePrivateKey(text: string, fallbackComment = ""): Promise<SshKeyFields & { type: SshKeyType }> {
  const key = await readPrivateKey(text);
  return {
    type: key.type,
    privateKey: text,
    publicKey: publicKeyLine(key.type, key.publicBlob, key.comment || fallbackComment),
    keyFingerprint: await fingerprintOf(key.publicBlob),
  };
}

export type NewKeyKind = "ed25519" | "rsa4096";

/** Een nieuwe sleutel in de browser (WebCrypto), in het formaat van ssh-keygen. */
export async function generateSshKey(kind: NewKeyKind, comment: string): Promise<SshKeyFields & { type: SshKeyType }> {
  const subtle = globalThis.crypto.subtle;
  const pair = (
    kind === "ed25519"
      ? await subtle.generateKey({ name: "Ed25519" }, true, ["sign", "verify"])
      : await subtle.generateKey(
          { name: "RSASSA-PKCS1-v1_5", modulusLength: 4096, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" },
          true,
          ["sign", "verify"],
        )
  ) as CryptoKeyPair;
  const jwk = await subtle.exportKey("jwk", pair.privateKey);
  const { type, blob } = publicBlobOf(jwk);
  const key: SshPrivateKey = { type, publicBlob: blob, comment: comment.trim(), jwk };
  return {
    type,
    privateKey: encodeOpenSsh(key),
    publicKey: publicKeyLine(type, blob, key.comment),
    keyFingerprint: await fingerprintOf(blob),
  };
}

// --------------------------------------------------------------------------- koppeling met logins

/** Eigen veld op een SSH-item met de id van een login waar de sleutel bij hoort (één per login). */
export const SSH_LOGIN_FIELD = "vx:login";

export function linkedLoginIds(item: Pick<ItemView, "fields">): string[] {
  const ids = item.fields.filter((f) => f.name.trim() === SSH_LOGIN_FIELD).map((f) => f.value.trim());
  return [...new Set(ids.filter(Boolean))];
}

/** Dezelfde velden, met de koppelingen vervangen door `ids` (andere velden blijven staan). */
export function withLinkedLogins(fields: FieldView[], ids: string[]): FieldView[] {
  const rest = fields.filter((f) => f.name.trim() !== SSH_LOGIN_FIELD);
  return [...rest, ...[...new Set(ids)].map((id) => ({ name: SSH_LOGIN_FIELD, value: id, type: 0, linkedId: null }))];
}

/** De SSH-items die naar deze login verwijzen (voor "SSH-sleutels" bij een login). */
export function sshKeysForLogin<T extends Pick<ItemView, "id" | "type" | "fields" | "deletedDate">>(items: T[], loginId: string): T[] {
  return items.filter((i) => i.type === 5 && !i.deletedDate && linkedLoginIds(i).includes(loginId));
}

/** De ssh://-adressen van een login: gebruiker, host en poort voor een Host-regel. */
export function sshTargets(uris: string[], defaultUser: string): { user: string; host: string; port: number | null }[] {
  const out: { user: string; host: string; port: number | null }[] = [];
  for (const raw of uris) {
    const m = /^ssh:\/\/(?:([^@/\s]+)@)?(\[[0-9a-fA-F:.]+\]|[^:/\s]+)(?::(\d{1,5}))?\/?$/.exec(raw.trim());
    if (!m) continue;
    const port = m[3] ? Number(m[3]) : null;
    let user = defaultUser.trim();
    try {
      if (m[1]) user = decodeURIComponent(m[1]);
    } catch {
      continue; // %-codering die niet klopt: geen bruikbaar adres
    }
    out.push({
      user,
      host: m[2].replace(/^\[|\]$/g, ""),
      port: port && port !== 22 && port < 65536 ? port : null,
    });
  }
  return out;
}
