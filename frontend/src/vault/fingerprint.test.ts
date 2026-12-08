import { describe, expect, it } from "vitest";
import { encryptFromBytes, fingerprintPhrase, importSymmetricKey, ownPublicKey } from "./crypto";
import { EFF_WORDS } from "./effWords";

// Testvector uit Bitwarden zelf: bitwarden-crypto 3.0.0 (de SDK van de Bitwarden-apps),
// src/fingerprint.rs, test_fingerprint. Dezelfde gebruiker en publieke sleutel (SPKI, 294 bytes).
const BW_USER = "a09726a0-9590-49d1-a5f5-afe300b6a515";
const BW_KEY =
  "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAuyYs8W7NWf0Zv35Ueco93730dtRKi4Jhc6Snar+86drE+ruSfaCWMcbgsAoAj2Pm6KAz" +
  "aJrTIVCqBERQ23OncpzjfcGAeyf+v3w/gSw/EjihMJ4AG5ICY4hLFYcGdgwa+7is+TVO0i6PEWjKQa3l2+mQo2XY7pg2ngHDMssV4gxSqq+qoBX3" +
  "+FBhewCYdOV+3cebwsAzz7HwoFTxKViwNW8crbHonhZPhZgfIAzEkzo5MvzQg5azhLKW6vuPfaOQFC5HqPykVnh8OPzO0uzUi3+97CguAu4N2Cgw" +
  "VYXltZuw2fGamdVw3kjbxQPbOE1tL0j7gyTwYKkfUl2m8gMh1QIDAQAB";

const b64 = (buf: ArrayBuffer) => btoa(String.fromCharCode(...new Uint8Array(buf)));

describe("vingerafdrukzin (backlog 187)", () => {
  it("geeft dezelfde vijf woorden als de Bitwarden-SDK", async () => {
    expect(await fingerprintPhrase(BW_USER, BW_KEY, EFF_WORDS)).toBe("turban-deftly-anime-chatroom-unselfish");
  });

  it("hangt af van de gebruiker en van de sleutel", async () => {
    const other = await fingerprintPhrase("b09726a0-9590-49d1-a5f5-afe300b6a515", BW_KEY, EFF_WORDS);
    expect(other).not.toBe("turban-deftly-anime-chatroom-unselfish");
    const pair = await crypto.subtle.generateKey(
      { name: "RSA-OAEP", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-1" },
      true,
      ["encrypt", "decrypt"],
    );
    const fresh = b64(await crypto.subtle.exportKey("spki", pair.publicKey));
    expect(await fingerprintPhrase(BW_USER, fresh, EFF_WORDS)).not.toBe("turban-deftly-anime-chatroom-unselfish");
  });

  it("leidt de eigen publieke sleutel af uit de eigen private key, byte voor byte", async () => {
    const pair = await crypto.subtle.generateKey(
      { name: "RSA-OAEP", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-1" },
      true,
      ["encrypt", "decrypt"],
    );
    const spki = b64(await crypto.subtle.exportKey("spki", pair.publicKey));
    const pkcs8 = new Uint8Array(await crypto.subtle.exportKey("pkcs8", pair.privateKey));
    const userKey = await importSymmetricKey(crypto.getRandomValues(new Uint8Array(64)));
    const encPrivateKey = await encryptFromBytes(pkcs8, userKey);
    expect(await ownPublicKey(encPrivateKey, userKey)).toBe(spki);
  });
});
