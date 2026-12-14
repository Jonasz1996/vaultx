import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { statusLabel, type EmergencyRow } from "./emergency";
import { loadAll, setLocale } from "../i18n";

const row: EmergencyRow = {
  id: "1",
  user_id: "2",
  name: "Bob",
  email: "bob@example.com",
  wait_days: 7,
  status: "confirmed",
  requested_at: null,
  auto_approve_at: null,
  approved_at: null,
  last_viewed_at: null,
  taken_over_at: null,
  access_type: "view",
  key_valid: true,
  created_at: "2026-12-01T00:00:00Z",
};

// Deze tests controleren de Nederlandse teksten; vitest draait standaard in het Engels.
beforeAll(async () => {
  await loadAll();
  setLocale("nl");
});
afterAll(() => setLocale("en"));

describe("noodtoegang: status", () => {
  it("toont wachttijd, aanvraag en toegang", () => {
    expect(statusLabel(row, "granted").text).toBe("klaar, wachttijd 7 dagen");
    expect(statusLabel({ ...row, wait_days: 1 }, "granted").text).toBe("klaar, wachttijd 1 dag");
    expect(statusLabel({ ...row, status: "requested", auto_approve_at: "2026-12-08T00:00:00Z" }, "granted").tone).toBe("warn");
    expect(statusLabel({ ...row, status: "approved" }, "granted")).toEqual({ text: "heeft toegang", tone: "bad" });
  });

  it("vraagt opnieuw bevestigen na een nieuw sleutelpaar", () => {
    expect(statusLabel({ ...row, key_valid: false }, "granted").text).toBe("opnieuw bevestigen");
    expect(statusLabel({ ...row, key_valid: false }, "trusted").text).toBe("wacht op nieuwe bevestiging");
  });

  it("volgt de taal van de gebruiker", () => {
    setLocale("en");
    try {
      expect(statusLabel(row, "granted").text).toBe("ready, waiting period 7 days");
      expect(statusLabel({ ...row, wait_days: 1 }, "granted").text).toBe("ready, waiting period 1 day");
      expect(statusLabel({ ...row, key_valid: false }, "granted").text).toBe("confirm again");
    } finally {
      setLocale("nl");
    }
  });
});

describe("Noodtoegang overnemen", () => {
  it("pakt de user key van de eigenaar opnieuw in met het nieuwe master password", async () => {
    const c = await import("./crypto");
    const pair = (await globalThis.crypto.subtle.generateKey(
      { name: "RSA-OAEP", modulusLength: 2048, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-1" },
      true,
      ["encrypt", "decrypt"],
    )) as CryptoKeyPair;
    const spki = new Uint8Array(await globalThis.crypto.subtle.exportKey("spki", pair.publicKey));
    const raw = globalThis.crypto.getRandomValues(new Uint8Array(64));
    const wrapped = await c.wrapForPublicKey(btoa(String.fromCharCode(...spki)), raw.slice());
    const params = { salt: "jonas@example.com", kdf: 0, iterations: c.PBKDF2_ITERATIONS };
    const out = await c.takeoverPayload(wrapped, pair.privateKey, params, "nieuw wachtwoord");
    const login = await c.deriveLogin(params, "nieuw wachtwoord");
    expect(out.master_password_hash).toBe(login.loginHash);
    const opened = await c.openUserKey(login.masterKey, out.user_key);
    const original = await c.importSymmetricKey(raw);
    expect(await c.decryptText(await c.encryptText("pve-root", original), opened)).toBe("pve-root");
  });
});
