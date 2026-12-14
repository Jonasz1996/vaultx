// @vitest-environment node
import { createPrivateKey, createPublicKey, generateKeyPairSync, sign, verify } from "node:crypto";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { setLocale } from "../i18n";
import {
  SSH_LOGIN_FIELD,
  SshKeyError,
  Writer,
  describePrivateKey,
  encodeOpenSsh,
  fingerprintOf,
  generateSshKey,
  linkedLoginIds,
  parseOpenSsh,
  parsePublicKeyLine,
  publicBlobOf,
  readPrivateKey,
  sshKeysForLogin,
  sshTargets,
  toB64,
  withLinkedLogins,
} from "./sshkeys";

// De fouten hieronder zijn Nederlands; "in het Engels" controleert dezelfde fouten in het Engels.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

// Publieke sleutels met hun vingerafdruk volgens `ssh-keygen -lf` (OpenSSH 10). Enkel het publieke
// deel: de bijhorende private sleutels werden gecontroleerd met ssh-keygen maar staan niet in de repo.
const REAL: [string, string][] = [
  [
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIP60zdSdxpmlTi4QKaHUrJo6+OshvvFWB4vV0r2Z92f8 test-ed25519",
    "SHA256:B0tXhzxCn4ltAQAM/qgtVvNC1Qj41U7KnPcBnwacHT0",
  ],
  [
    "ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTYAAABBBPNRUeopvb0lwRd94jXdvkFZ2ycGx0gq1Rr8Tivmm+gzOVPnxYYvIlWZMk/+sEaHyBufQQuoLxzUwOXuT6ecsyo= test-ecdsab256",
    "SHA256:WVkvZcVUME2WPHfxp4dpRoa4IB71PklHI8FmzY6D1Hc",
  ],
  [
    "ecdsa-sha2-nistp521 AAAAE2VjZHNhLXNoYTItbmlzdHA1MjEAAAAIbmlzdHA1MjEAAACFBAFjYmdIn4bMShpMcRhynTKXfQkVfp7+mPewVM5pR4nUV24fGdF5UKC30v08RAUdxRugUuJRyQvKIEn2nEnvy/VaMAEu6bgZpTYxkfEKo2ZxhqZ6D4E/Hs9AzQOdb8Zy4ku5nt3FKoN/47g64RSujNjYnzC6wBRS3LS/84Q5CK4vv3effg== test-ecdsab521",
    "SHA256:KDsR76h0WCezNjdC/VvSn/j+Z6h00xq96yWmspLZfXA",
  ],
];

type Kind = ["ed25519"] | ["rsa", number] | ["ec", "P-256" | "P-384" | "P-521"];
const KINDS: Kind[] = [["ed25519"], ["rsa", 2048], ["ec", "P-256"], ["ec", "P-384"], ["ec", "P-521"]];

function nodeKey(kind: Kind) {
  const pair =
    kind[0] === "ed25519"
      ? generateKeyPairSync("ed25519")
      : kind[0] === "rsa"
        ? generateKeyPairSync("rsa", { modulusLength: kind[1] })
        : generateKeyPairSync("ec", { namedCurve: kind[1] });
  return pair.privateKey;
}

/** Ondertekenen met de sleutel zoals de agent het doet, en nakijken met de publieke sleutel van Node. */
function signsLike(jwk: JsonWebKey, original: ReturnType<typeof nodeKey>) {
  const key = createPrivateKey({ key: jwk as never, format: "jwk" });
  const data = Buffer.from("VaultX SSH-kluis");
  const hash = jwk.kty === "OKP" ? null : "sha256";
  return verify(hash, data, createPublicKey(original), sign(hash, data, key));
}

describe("publieke sleutels", () => {
  it.each(REAL)("vingerafdruk zoals ssh-keygen: %s", async (line, fp) => {
    const parsed = parsePublicKeyLine(line);
    expect(parsed).not.toBeNull();
    expect(await fingerprintOf(parsed!.blob)).toBe(fp);
  });

  it("herkent geen rommel als publieke sleutel", () => {
    expect(parsePublicKeyLine("ssh-ed25519 niet-base64!")).toBeNull();
    // Het type in de tekst en in de blob moeten overeenkomen.
    const [ed, ec] = [REAL[0][0].split(" "), REAL[1][0].split(" ")];
    expect(parsePublicKeyLine(`${ed[0]} ${ec[1]}`)).toBeNull();
  });
});

describe("OpenSSH-formaat", () => {
  it.each(KINDS)("heen en terug: %s %s", async (...kind) => {
    const original = nodeKey(kind as Kind);
    const jwk = original.export({ format: "jwk" }) as JsonWebKey;
    const { type, blob } = publicBlobOf(jwk);
    const text = encodeOpenSsh({ type, publicBlob: blob, comment: "jonas@laptop", jwk });
    expect(text).toMatch(/^-----BEGIN OPENSSH PRIVATE KEY-----\n/); // gitleaks:allow (enkel de kop)
    expect(text.split("\n").every((l) => l.length <= 70)).toBe(true);

    const back = parseOpenSsh(text);
    expect(back.type).toBe(type);
    expect(back.comment).toBe("jonas@laptop");
    expect(toB64(back.publicBlob)).toBe(toB64(blob));
    for (const k of ["n", "e", "d", "p", "q", "dp", "dq", "qi", "x", "y", "crv"] as const) {
      expect(back.jwk[k]).toBe(jwk[k]);
    }
    expect(signsLike(back.jwk, original)).toBe(true);
  });

  it("weigert een sleutel met wachtzin, een FIDO-sleutel en een beschadigde sleutel", () => {
    const head = (cipher: string) =>
      new Writer().raw(new TextEncoder().encode("openssh-key-v1\0")).string(cipher).string("bcrypt").string(new Uint8Array(0)).uint32(1).out();
    const pem = (b: Uint8Array) => `-----BEGIN OPENSSH PRIVATE KEY-----\n${toB64(b)}\n-----END OPENSSH PRIVATE KEY-----`;
    expect(() => parseOpenSsh(pem(head("aes256-ctr")))).toThrow(/wachtzin/);

    const original = nodeKey(["ed25519"]);
    const jwk = original.export({ format: "jwk" }) as JsonWebKey;
    const { type, blob } = publicBlobOf(jwk);
    const good = encodeOpenSsh({ type, publicBlob: blob, comment: "", jwk });
    const other = publicBlobOf(nodeKey(["ed25519"]).export({ format: "jwk" }) as JsonWebKey).blob;
    const bad = encodeOpenSsh({ type, publicBlob: other, comment: "", jwk });
    expect(() => parseOpenSsh(bad)).toThrow(/passen niet/);
    expect(() => parseOpenSsh(good.replace(/\n[A-Za-z0-9+/]{10}/, "\nAAAAAAAAAA"))).toThrow(SshKeyError);

    const sk = new Writer().uint32(7).uint32(7).string("sk-ssh-ed25519@openssh.com").out();
    const fido = new Writer()
      .raw(new TextEncoder().encode("openssh-key-v1\0"))
      .string("none")
      .string("none")
      .string(new Uint8Array(0))
      .uint32(1)
      .string(new Writer().string("sk-ssh-ed25519@openssh.com").out())
      .string(sk)
      .out();
    expect(() => parseOpenSsh(pem(fido))).toThrow(/FIDO/);
  });
});

describe("PEM-sleutels lezen", () => {
  const cases: [string, Kind, "pkcs8" | "pkcs1" | "sec1"][] = [
    ["Ed25519 PKCS#8", ["ed25519"], "pkcs8"],
    ["RSA PKCS#8", ["rsa", 2048], "pkcs8"],
    ["RSA PKCS#1 (BEGIN RSA PRIVATE KEY)", ["rsa", 2048], "pkcs1"],
    ["EC P-384 PKCS#8", ["ec", "P-384"], "pkcs8"],
    ["EC P-256 SEC1 (BEGIN EC PRIVATE KEY)", ["ec", "P-256"], "sec1"],
    ["EC P-521 SEC1", ["ec", "P-521"], "sec1"],
  ];
  it.each(cases)("%s", async (_, kind, format) => {
    const original = nodeKey(kind);
    const text = original.export({ type: format, format: "pem" }).toString();
    const key = await readPrivateKey(text);
    const want = publicBlobOf(createPublicKey(original).export({ format: "jwk" }) as JsonWebKey);
    expect(key.type).toBe(want.type);
    expect(toB64(key.publicBlob)).toBe(toB64(want.blob));
    expect(signsLike(key.jwk, original)).toBe(true);
    // En als OpenSSH-sleutel bewaard: dezelfde publieke sleutel.
    expect(toB64(parseOpenSsh(encodeOpenSsh(key)).publicBlob)).toBe(toB64(want.blob));
  });

  it("geeft een duidelijke fout bij een wachtzin, PuTTY of iets anders", async () => {
    const original = nodeKey(["rsa", 2048]);
    const encrypted = original.export({ type: "pkcs8", format: "pem", cipher: "aes-256-cbc", passphrase: "geheim" });
    await expect(readPrivateKey(encrypted.toString())).rejects.toThrow(/wachtzin/);
    const legacy = original.export({ type: "pkcs1", format: "pem", cipher: "aes-256-cbc", passphrase: "geheim" });
    await expect(readPrivateKey(legacy.toString())).rejects.toThrow(/wachtzin/);
    await expect(readPrivateKey("PuTTY-User-Key-File-3: ssh-ed25519\n")).rejects.toThrow(/PuTTYgen/);
    await expect(readPrivateKey(REAL[0][0])).rejects.toThrow(/Geen private SSH-sleutel/);
    await expect(readPrivateKey("   ")).rejects.toThrow(SshKeyError);
  });
});

describe("in het Engels", () => {
  it("dezelfde fouten in de taal van de gebruiker", async () => {
    setLocale("en");
    try {
      const encrypted = nodeKey(["ed25519"]).export({ type: "pkcs8", format: "pem", cipher: "aes-256-cbc", passphrase: "secret" });
      await expect(readPrivateKey(encrypted.toString())).rejects.toThrow(/^This key has a passphrase\./);
      await expect(readPrivateKey("PuTTY-User-Key-File-3: ssh-ed25519\n")).rejects.toThrow(/first convert it to OpenSSH with PuTTYgen/);
      await expect(readPrivateKey(REAL[0][0])).rejects.toThrow(/^No private SSH key recognised/);
      await expect(readPrivateKey("   ")).rejects.toThrow(/^No private key$/);
    } finally {
      setLocale("nl");
    }
  });
});

describe("in de webkluis", () => {
  it("leidt publieke sleutel en vingerafdruk af, met de naam van het item als commentaar", async () => {
    const original = nodeKey(["ed25519"]);
    const d = await describePrivateKey(original.export({ type: "pkcs8", format: "pem" }).toString(), "Proxmox root");
    const want = publicBlobOf(createPublicKey(original).export({ format: "jwk" }) as JsonWebKey);
    expect(d.publicKey).toBe(`ssh-ed25519 ${toB64(want.blob)} Proxmox root`);
    expect(d.keyFingerprint).toBe(await fingerprintOf(want.blob));
  });

  it.each(["ed25519", "rsa4096"] as const)("maakt een nieuwe %s-sleutel", async (kind) => {
    const g = await generateSshKey(kind, " vaultx: Proxmox ");
    const key = parseOpenSsh(g.privateKey);
    expect(key.comment).toBe("vaultx: Proxmox");
    expect(g.publicKey).toBe(`${g.type} ${toB64(key.publicBlob)} vaultx: Proxmox`);
    expect(g.keyFingerprint).toBe(await fingerprintOf(key.publicBlob));
    expect(g.type).toBe(kind === "ed25519" ? "ssh-ed25519" : "ssh-rsa");
  });

  it("koppelt een sleutel aan logins met vx:login-velden", () => {
    const fields = [
      { name: "omgeving", value: "prod", type: 0, linkedId: null },
      { name: SSH_LOGIN_FIELD, value: "a", type: 0, linkedId: null },
    ];
    const next = withLinkedLogins(fields, ["b", "c", "b"]);
    expect(next.map((f) => f.name)).toEqual(["omgeving", SSH_LOGIN_FIELD, SSH_LOGIN_FIELD]);
    expect(linkedLoginIds({ fields: next })).toEqual(["b", "c"]);
    expect(linkedLoginIds({ fields: withLinkedLogins(next, []) })).toEqual([]);

    const items = [
      { id: "k1", type: 5 as const, fields: next, deletedDate: null },
      { id: "k2", type: 5 as const, fields: withLinkedLogins([], ["c"]), deletedDate: "2026-12-01" },
      { id: "l1", type: 1 as const, fields: withLinkedLogins([], ["c"]), deletedDate: null },
    ];
    expect(sshKeysForLogin(items, "c").map((i) => i.id)).toEqual(["k1"]);
  });

  it("leest ssh://-adressen van een login", () => {
    expect(
      sshTargets(
        [
          "https://proxmox.example:8006",
          "ssh://192.168.1.5",
          "ssh://admin@nas.lan:2222/",
          "ssh://[fe80::1]:22",
          "ssh://x y",
          "ssh://%zz@kapot.lan",
        ],
        " root ",
      ),
    ).toEqual([
      { user: "root", host: "192.168.1.5", port: null },
      { user: "admin", host: "nas.lan", port: 2222 },
      { user: "root", host: "fe80::1", port: null },
    ]);
  });
});
