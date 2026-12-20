import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";
import { createVaultKeys, decryptText, deriveLogin, encryptText, openUserKey, type UnlockParams } from "./crypto";
import {
  createRecoveryKey,
  deriveRecovery,
  formatRecoveryKey,
  parseRecoveryKey,
  RECOVERY_BASE,
  RecoveryKeyFormatError,
  recoverWithKey,
  recoveryKdf,
} from "./recoveryKey";

afterEach(() => vi.restoreAllMocks());

describe("herstelsleutel: tekst", () => {
  it("52 tekens in groepjes van 4, en terug naar dezelfde bytes", () => {
    const secret = crypto.getRandomValues(new Uint8Array(32));
    const text = formatRecoveryKey(secret);
    expect(text).toMatch(/^([A-Z2-7]{4}-){12}[A-Z2-7]{4}$/);
    expect(parseRecoveryKey(text)).toEqual(secret);
  });

  it("vergeeft spaties, kleine letters en 0/1/8 voor O/I/B", () => {
    const secret = new Uint8Array(32).fill(0xff);
    secret.set([0x73, 0x90, 0x41, 0x0e], 0); // geeft OOIE...: O en I in de tekst
    const text = formatRecoveryKey(secret);
    const sloppy = text.toLowerCase().replace(/-/g, " ").replace(/O/gi, "0").replace(/I/gi, "1").replace(/B/gi, "8");
    expect(parseRecoveryKey(sloppy)).toEqual(secret);
  });

  it("weigert een verkeerde lengte, een vreemd teken of opvulling die niet 0 is", () => {
    const text = formatRecoveryKey(new Uint8Array(32)).replace(/-/g, "");
    expect(() => parseRecoveryKey(text.slice(1))).toThrow(RecoveryKeyFormatError);
    expect(() => parseRecoveryKey(`${text.slice(0, 51)}!`)).toThrow(RecoveryKeyFormatError);
    // Laatste teken "B" = 00001: de 4 opvulbits zijn niet 0.
    expect(() => parseRecoveryKey(`${text.slice(0, 51)}B`)).toThrow(RecoveryKeyFormatError);
  });

  it("wrap en bewijs zijn vast per sleutel en verschillend", async () => {
    const secret = new Uint8Array(32).fill(7);
    const a = await deriveRecovery(secret);
    const b = await deriveRecovery(secret);
    expect(a.wrap).toHaveLength(64);
    expect(a.wrap).toEqual(b.wrap);
    expect(a.auth).toBe(b.auth);
    expect(atob(a.auth)).toHaveLength(32);
    expect(Array.from(a.wrap.slice(0, 32))).not.toEqual(Array.from(atob(a.auth), (c) => c.charCodeAt(0)));
  });
});

describe("herstelsleutel: maken en een nieuw master password instellen", () => {
  it("de kluis blijft leesbaar met het nieuwe master password, zonder het oude", async () => {
    const email = "ana@example.org";
    const enroll = await createVaultKeys(email, "oud wachtwoord", 600_000);
    const params: UnlockParams = { salt: enroll.salt, kdf: 0, iterations: 600_000 };
    const server = { hash: enroll.master_password_hash, user_key: enroll.user_key, stored: null as null | Record<string, string> };
    const oldKey = await openUserKey((await deriveLogin(params, "oud wachtwoord")).masterKey, enroll.user_key);
    const secretItem = await encryptText("geheim", oldKey);

    vi.spyOn(api, "post").mockImplementation((async (url: string, body: Record<string, string>) => {
      if (url === "/api/v1/me/vault/unlock") {
        expect(body.master_password_hash).toBe(server.hash);
        return { user_key: server.user_key };
      }
      if (url === RECOVERY_BASE) {
        expect(body.master_password_hash).toBe(server.hash);
        server.stored = { enc_user_key: body.enc_user_key, auth: body.auth };
        return { exists: true, valid: true };
      }
      if (url === `${RECOVERY_BASE}/start`) {
        if (body.auth !== server.stored?.auth) throw new Error("fout bewijs");
        return { enc_user_key: server.stored.enc_user_key, kdf: 0, kdf_iterations: 600_000, kdf_memory: null, kdf_parallelism: null };
      }
      if (url === `${RECOVERY_BASE}/finish`) {
        expect(body.auth).toBe(server.stored?.auth);
        server.hash = body.master_password_hash;
        server.user_key = body.user_key;
        return {};
      }
      throw new Error(url);
    }) as typeof api.post);

    const text = await createRecoveryKey(params, "oud wachtwoord");
    expect(server.stored?.enc_user_key).toMatch(/^2\./);

    // Een andere (geldige) sleutel geeft een fout bewijs.
    await expect(recoverWithKey(enroll.salt, formatRecoveryKey(new Uint8Array(32)), "x")).rejects.toThrow("fout bewijs");

    await recoverWithKey(enroll.salt, text.toLowerCase(), "nieuw wachtwoord");
    const fresh = await deriveLogin(params, "nieuw wachtwoord");
    expect(server.hash).toBe(fresh.loginHash);
    const newKey = await openUserKey(fresh.masterKey, server.user_key);
    expect(await decryptText(secretItem, newKey)).toBe("geheim");
  });
});

describe("herstelsleutel: sleutelafleiding", () => {
  it("houdt een geldige afleiding, en tilt een te zwakke op tot wat de server aanvaardt", () => {
    const pb = (kdf_iterations: number) => ({ kdf: 0, kdf_iterations, kdf_memory: null, kdf_parallelism: null });
    expect(recoveryKdf(pb(800_000))).toEqual({ kdf: 0, iterations: 800_000 });
    expect(recoveryKdf(pb(100_000))).toEqual({ kdf: 0, iterations: 600_000 });
    expect(recoveryKdf({ kdf: 1, kdf_iterations: 4, kdf_memory: 128, kdf_parallelism: 2 })).toEqual({
      kdf: 1,
      iterations: 4,
      memory: 128,
      parallelism: 2,
    });
    expect(recoveryKdf({ kdf: 1, kdf_iterations: 1, kdf_memory: 8, kdf_parallelism: 1 })).toEqual({
      kdf: 1,
      iterations: 3,
      memory: 64,
      parallelism: 4,
    });
  });
});
