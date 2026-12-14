import { describe, expect, it } from "vitest";
import {
  createVaultKeys,
  decryptExport,
  decryptText,
  deriveLogin,
  encryptExport,
  encryptText,
  importSymmetricKey,
  newOrgKey,
  openOrgKey,
  openPrivateKey,
  openUserKey,
  openUserKeyWithPrf,
  wrapForPublicKey,
  wrapUserKeyWithPrf,
} from "./crypto";

// Vectoren gemaakt met de onafhankelijke Python-implementatie in backend/tests/bw_crypto.py.
const KEY = Uint8Array.from({ length: 64 }, (_, i) => i);
const ENC =
  "2.vyTTa01R2EzPs6dQM+SZ4w==|ST92zdSZ8U/fW6QDT57254uc93pC6ydrCGgXOjMkV9k=|OR6+MBDNkDFsVoonLNcLY4C1d5BsdE1p7nBzlqYhwHE=";

// Backlog 264: de user key KEY, ingepakt met de PRF-uitvoer PRF (HKDF-Expand "enc"/"mac"), en met de
// master key MKEY, ook uit backend/tests/bw_crypto.py.
const PRF = Uint8Array.from({ length: 32 }, (_, i) => 100 + i);
const MKEY = Uint8Array.from({ length: 32 }, (_, i) => 200 + i);
const PRF_WRAPPED =
  "2.0HFDM6792xSJ2Kvo8Ft+IQ==|2kAkdm2pnloFYyDHzxf5PfwFEPs9Hfsks1MGVeLxYtXVU/DprMkiM+P/rdNDhM6z4EhozgKxTSKmc6iHUi44HgB/ztAXjpryhrnbQSirbag=|L7wFWXtYZDQ2u438SD26LPB9QLGSjC675xa5ShFsfn0=";
const ENC_USER_KEY =
  "2.O4hdGZHFRd2cN/4LSmOzxA==|phYYRSf62BGzMxUVrmm/mlvGeb5tixg4F2MyI47ZK0odDJNvqEXZMSlf0s5PA6Ck9EfcvK9095ia7kvFwUNSQhZT6nXLMCYEc4ULN5ScKmQ=|1QULPqy8AaV4cuNn+NnDpMHWtSLypKQQ2UWq6SsiASU=";

describe("kluis ontgrendelen met een passkey (backlog 264)", () => {
  it("opent een user key die de Python-implementatie met de PRF-uitvoer inpakte", async () => {
    const key = await openUserKeyWithPrf(PRF_WRAPPED, PRF.slice());
    expect(await decryptText(ENC, key)).toBe("VaultX testvector");
  });

  it("pakt de user key in met de PRF-uitvoer; een andere passkey opent hem niet", async () => {
    const wrapped = await wrapUserKeyWithPrf(MKEY.slice(), ENC_USER_KEY, PRF.slice());
    expect(wrapped).toMatch(/^2\./);
    expect(wrapped).not.toBe(PRF_WRAPPED); // nieuwe iv
    const key = await openUserKeyWithPrf(wrapped, PRF.slice());
    expect(await decryptText(ENC, key)).toBe("VaultX testvector");
    const other = PRF.slice();
    other[0] ^= 1;
    await expect(openUserKeyWithPrf(wrapped, other)).rejects.toThrow();
  });

  it("weigert een fout master password en een te korte PRF-uitvoer", async () => {
    const wrong = MKEY.slice();
    wrong[0] ^= 1;
    await expect(wrapUserKeyWithPrf(wrong, ENC_USER_KEY, PRF.slice())).rejects.toThrow();
    await expect(wrapUserKeyWithPrf(MKEY.slice(), ENC_USER_KEY, new Uint8Array(16))).rejects.toThrow();
  });
});

describe("crypto", () => {
  it("ontsleutelt een EncString van de Python-implementatie", async () => {
    const key = await importSymmetricKey(KEY.slice());
    expect(await decryptText(ENC, key)).toBe("VaultX testvector");
  });

  it("weigert een gewijzigde EncString (MAC)", async () => {
    const key = await importSymmetricKey(KEY.slice());
    const [iv, ct, mac] = ENC.slice(2).split("|");
    const tampered = `2.${iv}|${ct.replace(/^./, ct[0] === "A" ? "B" : "A")}|${mac}`;
    await expect(decryptText(tampered, key)).rejects.toThrow();
  });

  it("versleutelen en ontsleutelen gaat heen en terug", async () => {
    const key = await importSymmetricKey(KEY.slice());
    const enc = await encryptText("héllo 🔑", key);
    expect(enc.startsWith("2.")).toBe(true);
    expect(await decryptText(enc, key)).toBe("héllo 🔑");
  });

  it("leidt master key en login-hash af zoals Bitwarden (PBKDF2, 600.000)", async () => {
    const { masterKey, loginHash } = await deriveLogin(
      { salt: "jonas@example.com", kdf: 0, iterations: 600_000 },
      "correct horse battery staple",
    );
    expect(btoa(String.fromCharCode(...masterKey))).toBe("ZQU8gJyleg+ifBT+3x2KYp5qqd3T6OmYHnr5igtUeNI=");
    expect(loginHash).toBe("8ncPVOP7IPr6E8bzHCnlOqCAFUy2e/YiqtjrMlPZ4zI=");
  });

  it("weigert te weinig iteraties van een (kwaadwillige) server", async () => {
    await expect(deriveLogin({ salt: "x", kdf: 0, iterations: 1 }, "pw")).rejects.toThrow(/too few PBKDF2 iterations/);
  });

  it("noodkit: export met wachtwoord gaat enkel met het juiste wachtwoord open", async () => {
    const file = await encryptExport('{"encrypted":false,"items":[]}', "export-ww", 600_000);
    expect(JSON.parse(file)).toMatchObject({ encrypted: true, passwordProtected: true, kdfType: 0 });
    expect(await decryptExport(file, "export-ww")).toBe('{"encrypted":false,"items":[]}');
    await expect(decryptExport(file, "fout")).rejects.toThrow();
  });

  it("gedeelde kluis: organisatiesleutel voor een lid versleutelen en met zijn private key openen", async () => {
    const vault = await createVaultKeys("lid@example.com", "een lang master password 42");
    const { masterKey } = await deriveLogin(
      { salt: vault.salt, kdf: 0, iterations: vault.kdf_iterations },
      "een lang master password 42",
    );
    const userKey = await openUserKey(masterKey, vault.user_key);
    const priv = await openPrivateKey(vault.private_key, userKey);
    const org = await newOrgKey();
    const wrapped = await wrapForPublicKey(vault.public_key, org.raw);
    expect(wrapped.startsWith("4.")).toBe(true);
    const opened = await openOrgKey(wrapped, priv);
    expect(await decryptText(await encryptText("Servers", org.key), opened)).toBe("Servers");
  });
});
