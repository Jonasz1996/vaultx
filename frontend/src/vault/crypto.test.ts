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
  wrapForPublicKey,
} from "./crypto";

// Vectoren gemaakt met de onafhankelijke Python-implementatie in backend/tests/bw_crypto.py.
const KEY = Uint8Array.from({ length: 64 }, (_, i) => i);
const ENC =
  "2.vyTTa01R2EzPs6dQM+SZ4w==|ST92zdSZ8U/fW6QDT57254uc93pC6ydrCGgXOjMkV9k=|OR6+MBDNkDFsVoonLNcLY4C1d5BsdE1p7nBzlqYhwHE=";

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
    await expect(deriveLogin({ salt: "x", kdf: 0, iterations: 1 }, "pw")).rejects.toThrow(/iteraties/);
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
