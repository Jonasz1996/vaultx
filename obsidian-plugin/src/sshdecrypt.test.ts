/// <reference types="node" />
// Sleutels met een wachtzin en PuTTY-sleutels (client-apps 14/12, punt 4). Geen private sleutels in
// de repo: elke test maakt zijn sleutels zelf, en versleutelt ze hier zoals ssh-keygen en PuTTYgen
// dat doen. Het lezen is daarnaast lokaal nagekeken met echte bestanden van ssh-keygen (OpenSSH 9.6)
// en puttygen 0.81; met ssh-keygen op het pad (zoals in CI) draait die controle hieronder ook.

import { execFileSync } from "node:child_process";
import { createCipheriv, createHash, createHmac, createPrivateKey, generateKeyPairSync, randomBytes } from "node:crypto";
import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { argon2id } from "hash-wasm";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { type SshPrivateKey, encodeOpenSsh, fromB64, publicBlobOf, publicKeyLine, toB64 } from "../../frontend/src/vault/sshkeys";
import { bcryptPbkdf } from "./bcryptPbkdf";
import { WrongPassphrase, convertPpk, isPpk, needsPassphrase, openSshKey, readPpk } from "./sshdecrypt";
import { chooseLanguage } from "./texts";

// De meldingen van vault/sshkeys.ts komen uit de taalbestanden: deze tests lezen ze in het Nederlands.
beforeAll(() => chooseLanguage("nl"));
afterAll(() => chooseLanguage("en"));

const PASS = "correct horse battery staple";
const enc = new TextEncoder();

// --------------------------------------------------------------------------- hulpjes

function concat(...parts: Uint8Array[]): Uint8Array {
  return new Uint8Array(Buffer.concat(parts));
}

const u32 = (n: number) => new Uint8Array([n >>> 24, n >>> 16, n >>> 8, n]);
const str = (b: Uint8Array | string) => {
  const bytes = typeof b === "string" ? enc.encode(b) : b;
  return concat(u32(bytes.length), bytes);
};
const sha1 = (...parts: Uint8Array[]) => new Uint8Array(createHash("sha1").update(concat(...parts)).digest());
const b64url = (s: string | undefined) => new Uint8Array(Buffer.from(s ?? "", "base64url"));

/** mpint zoals SSH: big-endian, zonder overbodige nullen, met een 0 vooraan als de hoogste bit staat. */
function mpint(b: Uint8Array): Uint8Array {
  let i = 0;
  while (i < b.length && b[i] === 0) i++;
  const v = b.slice(i);
  return str(v.length && v[0] & 0x80 ? concat(new Uint8Array([0]), v) : v);
}

function lines(b: Uint8Array): string[] {
  return toB64(b).match(/.{1,64}/g) ?? [];
}

type Kind = "ed25519" | "rsa" | "ecdsa";

function sshKey(jwk: JsonWebKey, comment: string): SshPrivateKey {
  const { type, blob } = publicBlobOf(jwk);
  return { type, publicBlob: blob, comment, jwk };
}

function makeKey(kind: Kind): SshPrivateKey {
  const pair =
    kind === "rsa"
      ? generateKeyPairSync("rsa", { modulusLength: 2048 })
      : kind === "ecdsa"
        ? generateKeyPairSync("ec", { namedCurve: "P-256" })
        : generateKeyPairSync("ed25519");
  return sshKey(pair.privateKey.export({ format: "jwk" }) as JsonWebKey, `test-${kind}`);
}

const KEYS: Record<Kind, SshPrivateKey> = { ed25519: makeKey("ed25519"), rsa: makeKey("rsa"), ecdsa: makeKey("ecdsa") };
const line = (k: SshPrivateKey) => publicKeyLine(k.type, k.publicBlob);

/** Een sleutel zonder wachtzin (encodeOpenSsh) versleutelen zoals ssh-keygen -N … [-Z cipher]. */
function encryptOpenSsh(key: SshPrivateKey, pass: string, cipher = "aes256-ctr", rounds = 4): string {
  const raw = fromB64(encodeOpenSsh(key).replace(/-----[A-Z ]+-----/g, ""));
  let at = 15; // "openssh-key-v1\0"
  const next = () => {
    const n = Buffer.from(raw.slice(at, at + 4)).readUInt32BE();
    const out = raw.slice(at + 4, at + 4 + n);
    at += 4 + n;
    return out;
  };
  next(); // cipher none
  next(); // kdf none
  next(); // kdf-opties
  at += 4; // aantal sleutels
  const pub = next();
  let priv: Uint8Array = next();
  // De opvulling 1, 2, 3 … voor blokken van 8 weghalen en opnieuw opvullen voor blokken van 16.
  const pad = priv[priv.length - 1];
  if (pad < 8 && priv.slice(priv.length - pad).every((x, i) => x === i + 1)) priv = priv.slice(0, priv.length - pad);
  const fill = (16 - (priv.length % 16)) % 16;
  priv = concat(priv, new Uint8Array(Array.from({ length: fill }, (_, i) => i + 1)));
  const spec: Record<string, [string, number, number]> = {
    "aes256-ctr": ["aes-256-ctr", 32, 16],
    "aes128-ctr": ["aes-128-ctr", 16, 16],
    "aes256-cbc": ["aes-256-cbc", 32, 16],
    "aes256-gcm@openssh.com": ["aes-256-gcm", 32, 12],
  };
  const [node, keyLen, ivLen] = spec[cipher];
  const salt = randomBytes(16);
  const derived = bcryptPbkdf(enc.encode(pass), salt, keyLen + ivLen, rounds);
  const c = createCipheriv(node, derived.slice(0, keyLen), derived.slice(keyLen));
  if (!node.endsWith("gcm")) (c as ReturnType<typeof createCipheriv>).setAutoPadding(false);
  const sealed = concat(c.update(priv), c.final());
  const tag = node.endsWith("gcm") ? new Uint8Array((c as unknown as { getAuthTag(): Buffer }).getAuthTag()) : new Uint8Array(0);
  const body = concat(
    enc.encode("openssh-key-v1\0"),
    str(cipher),
    str("bcrypt"),
    str(concat(str(salt), u32(rounds))),
    u32(1),
    str(pub),
    u32(sealed.length),
    sealed,
    tag,
  );
  const armored = toB64(body).match(/.{1,70}/g)?.join("\n");
  return `-----BEGIN OPENSSH PRIVATE KEY-----\n${armored}\n-----END OPENSSH PRIVATE KEY-----\n`;
}

/** Het privédeel zoals PuTTY het schrijft. */
function ppkPrivate(key: SshPrivateKey): Uint8Array {
  const j = key.jwk;
  if (key.type === "ssh-ed25519") {
    // PuTTY: het geheim als little-endian getal, dus zonder nullen achteraan.
    let seed = b64url(j.d);
    while (seed.length && seed[seed.length - 1] === 0) seed = seed.slice(0, -1);
    return str(seed);
  }
  if (key.type === "ssh-rsa") return concat(mpint(b64url(j.d)), mpint(b64url(j.p)), mpint(b64url(j.q)), mpint(b64url(j.qi)));
  return mpint(b64url(j.d));
}

/** Een .ppk zoals puttygen -O private [--ppk-param version=2] [--new-passphrase]. */
async function makePpk(key: SshPrivateKey, version: 2 | 3, pass = ""): Promise<string> {
  const encryption = pass ? "aes256-cbc" : "none";
  let priv = ppkPrivate(key);
  if (pass) priv = concat(priv, randomBytes((16 - (priv.length % 16)) % 16));
  let cipherKey = new Uint8Array(0);
  let iv = new Uint8Array(16);
  let macKey: Uint8Array;
  const kdf: string[] = [];
  if (version === 2) {
    cipherKey = concat(sha1(u32(0), enc.encode(pass)), sha1(u32(1), enc.encode(pass))).slice(0, 32);
    macKey = sha1(enc.encode("putty-private-key-file-mac-key"), enc.encode(pass));
  } else if (pass) {
    const salt = randomBytes(16);
    const out = await argon2id({
      password: pass,
      salt,
      iterations: 2,
      memorySize: 64,
      parallelism: 1,
      hashLength: 80,
      outputType: "binary",
    });
    [cipherKey, iv, macKey] = [out.slice(0, 32), out.slice(32, 48), out.slice(48, 80)];
    kdf.push("Key-Derivation: Argon2id", "Argon2-Memory: 64", "Argon2-Passes: 2", "Argon2-Parallelism: 1");
    kdf.push(`Argon2-Salt: ${Buffer.from(salt).toString("hex")}`);
  } else macKey = new Uint8Array(0);
  const macData = concat(str(key.type), str(encryption), str(key.comment), str(key.publicBlob), str(priv));
  const mac = createHmac(version === 2 ? "sha1" : "sha256", macKey).update(macData).digest("hex");
  let sealed = priv;
  if (pass) {
    const c = createCipheriv("aes-256-cbc", cipherKey, iv);
    c.setAutoPadding(false);
    sealed = concat(c.update(priv), c.final());
  }
  const pub = lines(key.publicBlob);
  const prv = lines(sealed);
  return `${[
    `PuTTY-User-Key-File-${version}: ${key.type}`,
    `Encryption: ${encryption}`,
    `Comment: ${key.comment}`,
    `Public-Lines: ${pub.length}`,
    ...pub,
    ...kdf,
    `Private-Lines: ${prv.length}`,
    ...prv,
    `Private-MAC: ${mac}`,
  ].join("\r\n")}\r\n`;
}

async function wrong(text: string, pass: string | null): Promise<unknown> {
  return openSshKey(text, pass).then(
    () => "geopend",
    (err: unknown) => err,
  );
}

// --------------------------------------------------------------------------- OpenSSH en PEM

describe("OpenSSH met wachtzin", () => {
  it.each(["ed25519", "rsa", "ecdsa"] as Kind[])("opent %s (aes256-ctr, bcrypt)", async (kind) => {
    const text = encryptOpenSsh(KEYS[kind], PASS);
    expect(needsPassphrase(text)).toBe(true);
    const k = await openSshKey(text, PASS);
    expect(line(k)).toBe(line(KEYS[kind]));
    expect(k.comment).toBe(`test-${kind}`);
    expect(k.jwk.d).toBe(KEYS[kind].jwk.d);
    // node:crypto kan er meteen mee tekenen (zo gebruikt de agent hem).
    expect(() => createPrivateKey({ key: k.jwk as never, format: "jwk" })).not.toThrow();
  });

  it.each(["aes128-ctr", "aes256-cbc", "aes256-gcm@openssh.com"])("opent %s", async (cipher) => {
    const k = await openSshKey(encryptOpenSsh(KEYS.ed25519, PASS, cipher, 2), PASS);
    expect(line(k)).toBe(line(KEYS.ed25519));
  });

  it("verkeerde of geen wachtzin: WrongPassphrase", async () => {
    const text = encryptOpenSsh(KEYS.ecdsa, PASS);
    expect(await wrong(text, "fout")).toBeInstanceOf(WrongPassphrase);
    expect(await wrong(text, null)).toBeInstanceOf(WrongPassphrase);
    expect(await wrong(text, "")).toBeInstanceOf(WrongPassphrase);
    const gcm = encryptOpenSsh(KEYS.ed25519, PASS, "aes256-gcm@openssh.com", 2);
    expect(await wrong(gcm, "fout")).toBeInstanceOf(WrongPassphrase);
  });

  it("onbekende versleuteling: duidelijke fout met de uitweg", async () => {
    const text = encryptOpenSsh(KEYS.ed25519, PASS);
    const raw = fromB64(text.replace(/-----[A-Z ]+-----/g, ""));
    const other = concat(
      raw.slice(0, 15),
      str("chacha20-poly1305@openssh.com"),
      raw.slice(15 + 4 + "aes256-ctr".length),
    );
    const err = await wrong(`-----BEGIN OPENSSH PRIVATE KEY-----\n${toB64(other)}\n-----END OPENSSH PRIVATE KEY-----`, PASS);
    expect(err).not.toBeInstanceOf(WrongPassphrase);
    expect(String(err)).toMatch(/chacha20-poly1305@openssh\.com wordt niet ondersteund.*ssh-keygen -p/);
  });

  it("zonder wachtzin: gewoon gelezen", async () => {
    const text = encodeOpenSsh(KEYS.rsa);
    expect(needsPassphrase(text)).toBe(false);
    expect(line(await openSshKey(text))).toBe(line(KEYS.rsa));
  });
});

describe("PEM met wachtzin", () => {
  const rsa = createPrivateKey({ key: KEYS.rsa.jwk as never, format: "jwk" });
  const ec = createPrivateKey({ key: KEYS.ecdsa.jwk as never, format: "jwk" });

  it("PKCS#8 (BEGIN ENCRYPTED PRIVATE KEY) en PKCS#1 (Proc-Type: 4,ENCRYPTED)", async () => {
    const pkcs8 = String(ec.export({ type: "pkcs8", format: "pem", cipher: "aes-256-cbc", passphrase: PASS }));
    const pkcs1 = String(rsa.export({ type: "pkcs1", format: "pem", cipher: "aes-128-cbc", passphrase: PASS }));
    expect(pkcs1).toContain("Proc-Type: 4,ENCRYPTED");
    for (const [text, key] of [
      [pkcs8, KEYS.ecdsa],
      [pkcs1, KEYS.rsa],
    ] as const) {
      expect(needsPassphrase(text)).toBe(true);
      expect(line(await openSshKey(text, PASS))).toBe(line(key));
      expect(await wrong(text, "fout")).toBeInstanceOf(WrongPassphrase);
      expect(await wrong(text, null)).toBeInstanceOf(WrongPassphrase);
    }
  });
});

// --------------------------------------------------------------------------- PuTTY

describe("PuTTY (.ppk)", () => {
  for (const version of [2, 3] as const) {
    it.each(["ed25519", "rsa", "ecdsa"] as Kind[])(`versie ${version}: %s zonder en met wachtzin`, async (kind) => {
      const key = KEYS[kind];
      const plain = await makePpk(key, version);
      expect(isPpk(plain)).toBe(true);
      expect(needsPassphrase(plain)).toBe(false);
      const a = await openSshKey(plain);
      expect(line(a)).toBe(line(key));
      expect(a.comment).toBe(`test-${kind}`);
      expect(a.jwk.d).toBe(key.jwk.d);
      expect(() => createPrivateKey({ key: a.jwk as never, format: "jwk" })).not.toThrow();

      const locked = await makePpk(key, version, PASS);
      expect(needsPassphrase(locked)).toBe(true);
      const b = await openSshKey(locked, PASS);
      expect(line(b)).toBe(line(key));
      if (kind === "rsa") expect([b.jwk.dp, b.jwk.dq, b.jwk.qi]).toEqual([key.jwk.dp, key.jwk.dq, key.jwk.qi]);
      expect(await wrong(locked, "fout")).toBeInstanceOf(WrongPassphrase);
      expect(await wrong(locked, null)).toBeInstanceOf(WrongPassphrase);
    });
  }

  it("Ed25519 met nullen achteraan in het geheim (PuTTY laat ze weg)", async () => {
    const seed = concat(randomBytes(29), new Uint8Array(3));
    const der = concat(new Uint8Array(Buffer.from("302e020100300506032b657004220420", "hex")), seed);
    const jwk = createPrivateKey({ key: Buffer.from(der), format: "der", type: "pkcs8" }).export({ format: "jwk" }) as JsonWebKey;
    const key = sshKey(jwk, "nullen");
    const text = await makePpk(key, 3);
    expect(readPpk(text).privateBlob.length).toBe(4 + 29);
    const k = await openSshKey(text);
    expect(line(k)).toBe(line(key));
    expect(k.jwk.d).toBe(jwk.d);
  });

  it("beschadigd of niet ondersteund: duidelijke fout", async () => {
    const plain = await makePpk(KEYS.ed25519, 3);
    const tampered = plain.replace(/Private-MAC: (.)/, (_, c: string) => `Private-MAC: ${c === "0" ? "1" : "0"}`);
    await expect(convertPpk(tampered)).rejects.toThrow(/Private-MAC klopt niet/);
    await expect(convertPpk(plain.replace("PuTTY-User-Key-File-3", "PuTTY-User-Key-File-1"))).rejects.toThrow(
      /versie 1 wordt niet ondersteund/,
    );
    await expect(convertPpk(plain.replace("Encryption: none", "Encryption: aes128-cbc"))).rejects.toThrow(
      /aes128-cbc wordt niet ondersteund/,
    );
    await expect(convertPpk(plain.replace(/Public-Lines: 2/, "Public-Lines: 9"))).rejects.toThrow(/beschadigd|mist/);
    const locked = await makePpk(KEYS.ed25519, 3, PASS);
    await expect(convertPpk(locked.replace("Argon2id", "Scrypt"), PASS)).rejects.toThrow(/Scrypt wordt niet ondersteund/);
    await expect(convertPpk(locked.replace(/Argon2-Memory: \d+/, "Argon2-Memory: 99999999"), PASS)).rejects.toThrow(
      /ongeldige Argon2-instellingen/,
    );
  });
});

describe("needsPassphrase", () => {
  it("herkent elke soort, en zegt nee bij iets onleesbaars (dan legt readPrivateKey uit wat er scheelt)", async () => {
    expect(needsPassphrase(encodeOpenSsh(KEYS.ed25519))).toBe(false);
    expect(needsPassphrase(encryptOpenSsh(KEYS.ed25519, PASS))).toBe(true);
    expect(needsPassphrase(await makePpk(KEYS.ed25519, 2))).toBe(false);
    expect(needsPassphrase(await makePpk(KEYS.ed25519, 2, PASS))).toBe(true);
    expect(needsPassphrase("-----BEGIN ENCRYPTED PRIVATE KEY-----\nAAAA\n-----END ENCRYPTED PRIVATE KEY-----")).toBe(true);
    expect(needsPassphrase("geen sleutel")).toBe(false);
    expect(needsPassphrase("-----BEGIN OPENSSH PRIVATE KEY-----\nkapot\n-----END OPENSSH PRIVATE KEY-----")).toBe(false);
    await expect(openSshKey("geen sleutel")).rejects.toThrow(/Geen private SSH-sleutel/);
    // Met LANG=en_US.UTF-8 (of Obsidian in het Engels) dezelfde fout in het Engels.
    chooseLanguage("en_US.UTF-8");
    try {
      await expect(openSshKey("no key")).rejects.toThrow(/No private SSH key recognised/);
    } finally {
      chooseLanguage("nl");
    }
  });
});

// --------------------------------------------------------------------------- echte ssh-keygen

const hasSshKeygen = (() => {
  try {
    execFileSync("ssh-keygen", ["-?"], { stdio: "ignore" });
    return true;
  } catch (err) {
    // ssh-keygen -? stopt met code 1 maar bestaat wel; ENOENT = niet geïnstalleerd.
    return (err as NodeJS.ErrnoException).code !== "ENOENT";
  }
})();

describe.skipIf(!hasSshKeygen)("echte ssh-keygen", () => {
  it.each([
    ["ed25519", []],
    ["ecdsa", []],
    ["rsa", ["-b", "2048"]],
    ["ed25519", ["-Z", "aes256-gcm@openssh.com"]],
    ["rsa", ["-b", "2048", "-m", "PEM"]],
    ["ecdsa", ["-m", "PKCS8"]],
  ] as const)("%s %j", async (kind, extra) => {
    const dir = mkdtempSync(join(tmpdir(), "vx-sshkey-"));
    try {
      const file = join(dir, "key");
      execFileSync("ssh-keygen", ["-q", "-t", kind, ...extra, "-N", PASS, "-C", "", "-f", file], { stdio: "ignore" });
      const want = execFileSync("ssh-keygen", ["-y", "-P", PASS, "-f", file], { encoding: "utf8" }).trim().split(/\s+/);
      const text = readFileSync(file, "utf8");
      expect(needsPassphrase(text)).toBe(true);
      const k = await openSshKey(text, PASS);
      expect(line(k)).toBe(want.slice(0, 2).join(" "));
      expect(await wrong(text, "fout")).toBeInstanceOf(WrongPassphrase);
    } finally {
      rmSync(dir, { recursive: true, force: true });
    }
  });
});
