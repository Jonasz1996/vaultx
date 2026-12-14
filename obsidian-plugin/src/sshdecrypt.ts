/// <reference types="node" />
// vaultx-ssh-agent (client-apps 14/12, punt 4): een private sleutel met een wachtzin openen en een
// PuTTY-sleutel (.ppk) omzetten, enkel in het geheugen. De agent vraagt de wachtzin in de terminal;
// hij gaat nooit naar VaultX of op schijf. De kluis zelf blijft de sleutel bewaren zoals hij is.
//
// Formaten:
//   OpenSSH (ssh-keygen -N …)   kdf "bcrypt" (bcryptPbkdf.ts) met aes{128,192,256}-{ctr,cbc} of
//                               aes{128,256}-gcm@openssh.com; chacha20-poly1305 niet (geeft een fout)
//   PEM (PKCS#8, PKCS#1 "Proc-Type: 4,ENCRYPTED")   node:crypto opent ze met de wachtzin
//   PuTTY (.ppk) versie 2 en 3   zonder of met wachtzin (aes256-cbc; v3 met Argon2 uit hash-wasm),
//                               met controle van de Private-MAC

import { createDecipheriv, createHash, createHmac, createPrivateKey, timingSafeEqual } from "node:crypto";
import { argon2d, argon2i, argon2id } from "hash-wasm";
import {
  SshKeyError,
  type SshPrivateKey,
  fromB64,
  parseOpenSsh,
  publicBlobOf,
  readPrivateKey,
  toB64,
} from "../../frontend/src/vault/sshkeys";
import { bcryptPbkdf } from "./bcryptPbkdf";

/** De wachtzin past niet (of de sleutel is beschadigd: dat is niet te onderscheiden). */
export class WrongPassphrase extends SshKeyError {
  constructor() {
    super("De wachtzin klopt niet");
  }
}

const enc = new TextEncoder();
const dec = new TextDecoder();

// --------------------------------------------------------------------------- draadformaat

class Reader {
  at = 0;
  constructor(readonly buf: Uint8Array) {}

  bytes(n: number): Uint8Array {
    if (n < 0 || this.at + n > this.buf.length) throw new SshKeyError("Sleutel is onvolledig of beschadigd");
    const out = this.buf.slice(this.at, this.at + n);
    this.at += n;
    return out;
  }

  uint32(): number {
    const b = this.bytes(4);
    return ((b[0] << 24) | (b[1] << 16) | (b[2] << 8) | b[3]) >>> 0;
  }

  string(): Uint8Array {
    return this.bytes(this.uint32());
  }

  text(): string {
    return dec.decode(this.string());
  }

  rest(): Uint8Array {
    return this.bytes(this.buf.length - this.at);
  }
}

function u32(n: number): Uint8Array {
  return new Uint8Array([n >>> 24, n >>> 16, n >>> 8, n]);
}

function sshString(b: Uint8Array): Uint8Array {
  return concat(u32(b.length), b);
}

function concat(...parts: Uint8Array[]): Uint8Array {
  const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
  let at = 0;
  for (const p of parts) {
    out.set(p, at);
    at += p.length;
  }
  return out;
}

const b64url = (b: Uint8Array) => Buffer.from(b).toString("base64url");

/** Een mpint zonder voorloopnullen, eventueel aangevuld tot size bytes (EC-coördinaten). */
function unsigned(b: Uint8Array, size = 0): Uint8Array {
  let i = 0;
  while (i < b.length - 1 && b[i] === 0) i++;
  const v = b.slice(i);
  if (size && v.length > size) throw new SshKeyError("Ongeldige sleutel (getal te groot)");
  return size && v.length < size ? concat(new Uint8Array(size - v.length), v) : v;
}

function bigint(b: Uint8Array): bigint {
  let n = 0n;
  for (const x of b) n = (n << 8n) | BigInt(x);
  return n;
}

function bytesOf(n: bigint): Uint8Array {
  const out: number[] = [];
  while (n > 0n) {
    out.unshift(Number(n & 0xffn));
    n >>= 8n;
  }
  return new Uint8Array(out.length ? out : [0]);
}

// --------------------------------------------------------------------------- herkennen

const OPENSSH_BEGIN = "-----BEGIN OPENSSH PRIVATE KEY-----";
const OPENSSH_END = "-----END OPENSSH PRIVATE KEY-----";
const MAGIC = enc.encode("openssh-key-v1\0");

interface OpenSshFile {
  cipher: string;
  kdf: string;
  kdfOptions: Uint8Array;
  publicBlob: Uint8Array;
  /** Het versleutelde privédeel (length bytes), bij GCM met de tag van 16 bytes erachter. */
  sealed: Uint8Array;
  length: number;
}

function readOpenSsh(text: string): OpenSshFile {
  const start = text.indexOf(OPENSSH_BEGIN);
  const end = text.indexOf(OPENSSH_END);
  if (start < 0 || end < start) throw new SshKeyError("Geen OpenSSH-sleutel");
  const r = new Reader(fromB64(text.slice(start + OPENSSH_BEGIN.length, end)));
  const magic = r.bytes(MAGIC.length);
  if (!magic.every((x, i) => x === MAGIC[i])) throw new SshKeyError("Geen OpenSSH-sleutel (openssh-key-v1)");
  const cipher = r.text();
  const kdf = r.text();
  const kdfOptions = r.string();
  if (r.uint32() !== 1) throw new SshKeyError("Meer dan één sleutel in dit bestand: plak er één per item");
  const publicBlob = r.string();
  const length = r.uint32();
  const sealed = r.bytes(Math.min(r.buf.length - r.at, length + 16));
  if (sealed.length < length) throw new SshKeyError("Sleutel is onvolledig of beschadigd");
  return { cipher, kdf, kdfOptions, publicBlob, sealed, length };
}

export interface PpkFile {
  version: 2 | 3;
  algorithm: string;
  encryption: string;
  comment: string;
  publicBlob: Uint8Array;
  privateBlob: Uint8Array;
  mac: string;
  /** Enkel v3 met wachtzin: Key-Derivation, Argon2-Memory, -Passes, -Parallelism, -Salt. */
  argon2?: { kind: string; memory: number; passes: number; parallelism: number; salt: Uint8Array };
}

export function isPpk(text: string): boolean {
  return text.trimStart().startsWith("PuTTY-User-Key-File-");
}

export function readPpk(text: string): PpkFile {
  const lines = text.replace(/\r\n?/g, "\n").trim().split("\n");
  const head = /^PuTTY-User-Key-File-(\d+): (\S+)$/.exec(lines[0] ?? "");
  if (!head) throw new SshKeyError("Geen PuTTY-sleutel (.ppk)");
  const version = Number(head[1]);
  if (version !== 2 && version !== 3) {
    throw new SshKeyError(`PuTTY-sleutel versie ${version} wordt niet ondersteund: bewaar hem opnieuw met een recente PuTTYgen`);
  }
  const fields = new Map<string, string>();
  const blobs = new Map<string, Uint8Array>();
  for (let i = 1; i < lines.length; i++) {
    const m = /^([A-Za-z0-9-]+): ?(.*)$/.exec(lines[i]);
    if (!m) throw new SshKeyError("PuTTY-sleutel is beschadigd");
    const [, key, value] = m;
    if (key === "Public-Lines" || key === "Private-Lines") {
      const n = Number(value);
      if (!Number.isInteger(n) || n < 0 || i + n >= lines.length + 1) throw new SshKeyError("PuTTY-sleutel is beschadigd");
      blobs.set(key, fromB64(lines.slice(i + 1, i + 1 + n).join("")));
      i += n;
    } else fields.set(key, value);
  }
  const need = (key: string) => {
    const v = fields.get(key);
    if (v === undefined) throw new SshKeyError(`PuTTY-sleutel mist ${key}`);
    return v;
  };
  const publicBlob = blobs.get("Public-Lines");
  const privateBlob = blobs.get("Private-Lines");
  if (!publicBlob || !privateBlob) throw new SshKeyError("PuTTY-sleutel mist Public-Lines of Private-Lines");
  const encryption = need("Encryption");
  if (encryption !== "none" && encryption !== "aes256-cbc") {
    throw new SshKeyError(`PuTTY-versleuteling ${encryption} wordt niet ondersteund`);
  }
  const out: PpkFile = {
    version,
    algorithm: head[2],
    encryption,
    comment: fields.get("Comment") ?? "",
    publicBlob,
    privateBlob,
    mac: need("Private-MAC").toLowerCase(),
  };
  if (version === 3 && encryption !== "none") {
    const salt = need("Argon2-Salt");
    if (!/^(?:[0-9a-fA-F]{2})+$/.test(salt)) throw new SshKeyError("PuTTY-sleutel: ongeldige Argon2-Salt");
    out.argon2 = {
      kind: need("Key-Derivation"),
      memory: Number(need("Argon2-Memory")),
      passes: Number(need("Argon2-Passes")),
      parallelism: Number(need("Argon2-Parallelism")),
      salt: new Uint8Array(Buffer.from(salt, "hex")),
    };
  }
  return out;
}

/** Vraagt deze sleutel een wachtzin? (Onleesbare tekst: nee, dan zegt readPrivateKey wat er scheelt.) */
export function needsPassphrase(text: string): boolean {
  const t = text.trim();
  try {
    if (isPpk(t)) return readPpk(t).encryption !== "none";
    if (t.includes(OPENSSH_BEGIN)) return readOpenSsh(t).cipher !== "none";
  } catch {
    return false;
  }
  return t.includes("-----BEGIN ENCRYPTED PRIVATE KEY-----") || /Proc-Type:\s*4,ENCRYPTED/i.test(t);
}

// --------------------------------------------------------------------------- OpenSSH

const OPENSSH_CIPHERS: Record<string, { node: string; key: number; iv: number; tag: number }> = {
  "aes128-ctr": { node: "aes-128-ctr", key: 16, iv: 16, tag: 0 },
  "aes192-ctr": { node: "aes-192-ctr", key: 24, iv: 16, tag: 0 },
  "aes256-ctr": { node: "aes-256-ctr", key: 32, iv: 16, tag: 0 },
  "aes128-cbc": { node: "aes-128-cbc", key: 16, iv: 16, tag: 0 },
  "aes192-cbc": { node: "aes-192-cbc", key: 24, iv: 16, tag: 0 },
  "aes256-cbc": { node: "aes-256-cbc", key: 32, iv: 16, tag: 0 },
  "aes128-gcm@openssh.com": { node: "aes-128-gcm", key: 16, iv: 12, tag: 16 },
  "aes256-gcm@openssh.com": { node: "aes-256-gcm", key: 32, iv: 12, tag: 16 },
};

function decryptOpenSsh(text: string, passphrase: string): SshPrivateKey {
  const f = readOpenSsh(text);
  if (f.cipher === "none") return parseOpenSsh(text);
  const spec = OPENSSH_CIPHERS[f.cipher];
  if (!spec) {
    throw new SshKeyError(
      `Versleuteling ${f.cipher} wordt niet ondersteund: haal de wachtzin eraf met \`ssh-keygen -p -N "" -f <bestand>\` (op een kopie)`,
    );
  }
  if (f.kdf !== "bcrypt") throw new SshKeyError(`Sleutelafleiding ${f.kdf} wordt niet ondersteund`);
  const opts = new Reader(f.kdfOptions);
  const salt = opts.string();
  const rounds = opts.uint32();
  if (!passphrase) throw new WrongPassphrase();
  const derived = bcryptPbkdf(enc.encode(passphrase), salt, spec.key + spec.iv, rounds);
  const key = derived.slice(0, spec.key);
  const iv = derived.slice(spec.key);
  // Zoals OpenSSH: een veelvoud van de blokgrootte, en bij GCM de volledige tag erachter.
  if (f.length < 16 || f.length % 16 || f.sealed.length < f.length + spec.tag) {
    throw new SshKeyError("Sleutel is onvolledig of beschadigd");
  }
  const body = f.sealed.slice(0, f.length);
  let plain: Uint8Array;
  try {
    if (spec.tag) {
      const d = createDecipheriv(spec.node as "aes-256-gcm", key, iv);
      d.setAuthTag(f.sealed.slice(f.length, f.length + spec.tag));
      plain = concat(d.update(body), d.final());
    } else {
      const d = createDecipheriv(spec.node, key, iv);
      d.setAutoPadding(false);
      plain = concat(d.update(body), d.final());
    }
  } catch {
    throw new WrongPassphrase();
  }
  const r = new Reader(plain);
  if (r.uint32() !== r.uint32()) throw new WrongPassphrase();
  // Dezelfde sleutel zonder wachtzin, en die leest de gewone code (ook de controles op het type).
  const raw = concat(
    MAGIC,
    sshString(enc.encode("none")),
    sshString(enc.encode("none")),
    sshString(new Uint8Array(0)),
    u32(1),
    sshString(f.publicBlob),
    sshString(plain),
  );
  return parseOpenSsh(`${OPENSSH_BEGIN}\n${toB64(raw)}\n${OPENSSH_END}`);
}

// --------------------------------------------------------------------------- PEM

function decryptPem(text: string, passphrase: string): SshPrivateKey {
  let jwk: JsonWebKey;
  try {
    jwk = createPrivateKey({ key: text.trim(), format: "pem", passphrase }).export({ format: "jwk" }) as JsonWebKey;
  } catch (err) {
    const code = (err as { code?: string }).code ?? "";
    if (/BAD_DECRYPT|bad decrypt|INTERRUPTED_OR_CANCELLED|ERR_OSSL/i.test(`${code} ${String(err)}`)) throw new WrongPassphrase();
    throw new SshKeyError("PEM-sleutel kon niet gelezen worden");
  }
  const { type, blob } = publicBlobOf(jwk);
  return { type, publicBlob: blob, comment: "", jwk };
}

// --------------------------------------------------------------------------- PuTTY

const ARGON2 = new Map([
  ["Argon2id", argon2id],
  ["Argon2i", argon2i],
  ["Argon2d", argon2d],
]);

async function ppkKeys(ppk: PpkFile, passphrase: string): Promise<{ key: Uint8Array; iv: Uint8Array; mac: Uint8Array }> {
  const pass = enc.encode(passphrase);
  if (ppk.version === 2) {
    const sha1 = (...parts: Uint8Array[]) => {
      const h = createHash("sha1");
      for (const p of parts) h.update(p);
      return new Uint8Array(h.digest());
    };
    return {
      key: concat(sha1(u32(0), pass), sha1(u32(1), pass)).slice(0, 32),
      iv: new Uint8Array(16),
      mac: sha1(enc.encode("putty-private-key-file-mac-key"), ppk.encryption === "none" ? new Uint8Array(0) : pass),
    };
  }
  if (ppk.encryption === "none") return { key: new Uint8Array(0), iv: new Uint8Array(0), mac: new Uint8Array(0) };
  const a = ppk.argon2;
  if (!a) throw new SshKeyError("PuTTY-sleutel mist de Argon2-instellingen");
  const fn = ARGON2.get(a.kind);
  if (!fn) throw new SshKeyError(`PuTTY-sleutelafleiding ${a.kind} wordt niet ondersteund`);
  const limits = [a.memory >= 8 && a.memory <= 4_194_304, a.passes >= 1 && a.passes <= 1000, a.parallelism >= 1 && a.parallelism <= 64];
  if (!limits.every(Boolean)) throw new SshKeyError("PuTTY-sleutel: ongeldige Argon2-instellingen");
  const out = await fn({
    password: pass,
    salt: a.salt,
    iterations: a.passes,
    memorySize: a.memory,
    parallelism: a.parallelism,
    hashLength: 80,
    outputType: "binary",
  });
  return { key: out.slice(0, 32), iv: out.slice(32, 48), mac: out.slice(48, 80) };
}

/** Een PuTTY-sleutel (.ppk v2 of v3) omzetten; passphrase leeg voor een sleutel zonder wachtzin. */
export async function convertPpk(text: string, passphrase = ""): Promise<SshPrivateKey> {
  const ppk = readPpk(text);
  if (ppk.encryption !== "none" && !passphrase) throw new WrongPassphrase();
  const keys = await ppkKeys(ppk, passphrase);
  let priv = ppk.privateBlob;
  if (ppk.encryption !== "none") {
    if (priv.length % 16) throw new SshKeyError("PuTTY-sleutel is beschadigd");
    const d = createDecipheriv("aes-256-cbc", keys.key, keys.iv);
    d.setAutoPadding(false);
    priv = concat(d.update(priv), d.final());
  }
  const macData = concat(
    sshString(enc.encode(ppk.algorithm)),
    sshString(enc.encode(ppk.encryption)),
    sshString(enc.encode(ppk.comment)),
    sshString(ppk.publicBlob),
    sshString(priv),
  );
  const mac = new Uint8Array(createHmac(ppk.version === 2 ? "sha1" : "sha256", keys.mac).update(macData).digest());
  const given = new Uint8Array(Buffer.from(ppk.mac, "hex"));
  if (given.length !== mac.length || !timingSafeEqual(given, mac)) {
    if (ppk.encryption !== "none") throw new WrongPassphrase();
    throw new SshKeyError("PuTTY-sleutel is beschadigd (Private-MAC klopt niet)");
  }
  const jwk = ppkJwk(ppk.algorithm, new Reader(ppk.publicBlob), new Reader(priv));
  const { type, blob } = publicBlobOf(jwk);
  if (type !== ppk.algorithm || !blob.every((x, i) => x === ppk.publicBlob[i]) || blob.length !== ppk.publicBlob.length) {
    throw new SshKeyError("PuTTY-sleutel is beschadigd (publiek en privé passen niet)");
  }
  return { type, publicBlob: blob, comment: ppk.comment, jwk };
}

const CURVES: Record<string, { crv: string; size: number }> = {
  nistp256: { crv: "P-256", size: 32 },
  nistp384: { crv: "P-384", size: 48 },
  nistp521: { crv: "P-521", size: 66 },
};

function ppkJwk(algorithm: string, pub: Reader, priv: Reader): JsonWebKey {
  if (pub.text() !== algorithm) throw new SshKeyError("PuTTY-sleutel is beschadigd (soort klopt niet)");
  if (algorithm === "ssh-ed25519") {
    const x = pub.string();
    let seed = priv.string();
    // PuTTY schrijft het geheim als little-endian getal: bovenaan wegvallende nullen staan achteraan.
    if (seed.length < 32) seed = concat(seed, new Uint8Array(32 - seed.length));
    if (x.length !== 32 || seed.length !== 32) throw new SshKeyError("Ongeldige Ed25519-sleutel");
    return { kty: "OKP", crv: "Ed25519", x: b64url(x), d: b64url(seed) };
  }
  if (algorithm === "ssh-rsa") {
    const e = unsigned(pub.string());
    const n = unsigned(pub.string());
    const [d, p, q, iqmp] = [priv.string(), priv.string(), priv.string(), priv.string()].map((b) => unsigned(b));
    const D = bigint(d);
    return {
      kty: "RSA",
      n: b64url(n),
      e: b64url(e),
      d: b64url(d),
      p: b64url(p),
      q: b64url(q),
      dp: b64url(bytesOf(D % (bigint(p) - 1n))),
      dq: b64url(bytesOf(D % (bigint(q) - 1n))),
      qi: b64url(iqmp),
    };
  }
  const ec = /^ecdsa-sha2-(nistp\d+)$/.exec(algorithm);
  if (ec && CURVES[ec[1]]) {
    const { crv, size } = CURVES[ec[1]];
    if (pub.text() !== ec[1]) throw new SshKeyError("PuTTY-sleutel is beschadigd (curve klopt niet)");
    const point = pub.string();
    if (point.length !== 1 + 2 * size || point[0] !== 4) throw new SshKeyError("Ongeldige ECDSA-sleutel");
    return {
      kty: "EC",
      crv,
      x: b64url(point.slice(1, 1 + size)),
      y: b64url(point.slice(1 + size)),
      d: b64url(unsigned(priv.string(), size)),
    };
  }
  throw new SshKeyError(`Sleuteltype ${algorithm} wordt niet ondersteund (enkel Ed25519, RSA en ECDSA)`);
}

// --------------------------------------------------------------------------- samen

/**
 * Een private sleutel uit de kluis lezen, ook met een wachtzin of in PuTTY-formaat.
 * Zonder wachtzin (null) voor een sleutel die er een vraagt: WrongPassphrase.
 */
export async function openSshKey(text: string, passphrase: string | null = null): Promise<SshPrivateKey> {
  const t = text.trim();
  if (isPpk(t)) return convertPpk(t, passphrase ?? "");
  if (!needsPassphrase(t)) return readPrivateKey(t);
  if (passphrase === null || passphrase === "") throw new WrongPassphrase();
  if (t.includes(OPENSSH_BEGIN)) return decryptOpenSsh(t, passphrase);
  return decryptPem(t, passphrase);
}
