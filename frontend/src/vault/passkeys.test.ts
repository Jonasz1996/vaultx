// Passkeys (login.fido2Credentials) in de webkluis: tonen, verwijderen, delen en de noodkit.
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { decryptText, encryptText, newOrgKey, type UserKey } from "./crypto";
import { toExportItem } from "./exportKit";
import { PASSKEY_FIELDS, decryptCipher, encryptCipher, forgetOrgKeys, passkeyLabel, setOrgKeys, type RawCipher } from "./items";
import { loadAll, setLocale } from "../i18n";

const PLAIN = {
  credentialId: "6f3c1e2a-9b4d-4c1e-8f00-1234567890ab",
  keyType: "public-key",
  keyAlgorithm: "ECDSA",
  keyCurve: "P-256",
  keyValue: "MIGHAgEAMBMGByqGSM49AgEGCCqGSM49AwEHBG0wawIBAQQg-fake-key",
  rpId: "github.com",
  rpName: "GitHub",
  userHandle: "dXNlci1oYW5kbGU",
  userName: "jonas",
  userDisplayName: "Jonas",
  counter: "0",
  discoverable: "true",
};

async function rawCred(key: UserKey, plain: Record<string, string> = PLAIN) {
  const out: Record<string, unknown> = { creationDate: "2026-12-01T10:00:00.000Z" };
  for (const f of PASSKEY_FIELDS) out[f] = plain[f] ? await encryptText(plain[f], key) : null;
  return out;
}

async function rawLogin(key: UserKey, creds: Record<string, unknown>[] | undefined): Promise<RawCipher> {
  const login: Record<string, unknown> = { username: await encryptText("jonas", key), password: null, totp: null, uris: [] };
  if (creds) login.fido2Credentials = creds;
  return {
    id: "c1",
    type: 1,
    folderId: null,
    favorite: false,
    key: null,
    name: await encryptText("GitHub", key),
    login,
    revisionDate: "2026-12-01T10:00:00.000Z",
    creationDate: "2026-12-01T10:00:00.000Z",
    deletedDate: null,
  } as RawCipher;
}

async function plainOf(cred: Record<string, unknown>, key: UserKey) {
  const out: Record<string, string> = {};
  for (const f of PASSKEY_FIELDS) out[f] = cred[f] ? await decryptText(cred[f] as string, key) : "";
  return out;
}

afterEach(() => forgetOrgKeys());

// Deze tests controleren de Nederlandse teksten; vitest draait standaard in het Engels.
beforeAll(async () => {
  await loadAll();
  setLocale("nl");
});
afterAll(() => setLocale("en"));

describe("passkeys in de webkluis", () => {
  it("ontsleutelt elke passkey en versleutelt ze bij opslaan opnieuw, met dezelfde inhoud", async () => {
    const { key } = await newOrgKey();
    const view = await decryptCipher(await rawLogin(key, [await rawCred(key)]), key);
    expect(view.broken).toBe(false);
    expect(view.login.passkeys).toHaveLength(1);
    expect(view.login.passkeys[0]).toMatchObject({ ...PLAIN, creationDate: "2026-12-01T10:00:00.000Z" });
    expect(passkeyLabel(view.login.passkeys[0])).toBe("jonas op github.com");

    const body = await encryptCipher(view, key);
    const creds = (body.login as { fido2Credentials: Record<string, unknown>[] }).fido2Credentials;
    expect(creds).toHaveLength(1);
    expect(await plainOf(creds[0], key)).toEqual(PLAIN);
    expect(creds[0].creationDate).toBe("2026-12-01T10:00:00.000Z");
  });

  it("delen met een gedeelde kluis: de passkey gaat mee met de sleutel van de organisatie", async () => {
    const { key } = await newOrgKey();
    const org = await newOrgKey();
    setOrgKeys(new Map([["org-1", org.key]]));
    const view = await decryptCipher(await rawLogin(key, [await rawCred(key)]), key);
    // Zoals ShareDialog: een eigen itemsleutel valt weg, alles met de organisatiesleutel.
    const body = await encryptCipher({ ...view, raw: { ...view.raw!, key: null }, organizationId: "org-1" }, key);
    const creds = (body.login as { fido2Credentials: Record<string, unknown>[] }).fido2Credentials;
    expect(await plainOf(creds[0], org.key)).toEqual(PLAIN);
    await expect(decryptText(creds[0].keyValue as string, key)).rejects.toThrow();
  });

  it("een verwijderde passkey valt weg; alle weg geeft null, een item zonder passkeys blijft zonder veld", async () => {
    const { key } = await newOrgKey();
    const view = await decryptCipher(await rawLogin(key, [await rawCred(key), await rawCred(key, { ...PLAIN, userName: "tweede" })]), key);
    const one = await encryptCipher({ ...view, login: { ...view.login, passkeys: [view.login.passkeys[1]] } }, key);
    const creds = (one.login as { fido2Credentials: Record<string, unknown>[] }).fido2Credentials;
    expect(creds).toHaveLength(1);
    expect((await plainOf(creds[0], key)).userName).toBe("tweede");
    const none = await encryptCipher({ ...view, login: { ...view.login, passkeys: [] } }, key);
    expect((none.login as Record<string, unknown>).fido2Credentials).toBeNull();

    const plain = await decryptCipher(await rawLogin(key, undefined), key);
    expect(plain.login.passkeys).toEqual([]);
    expect("fido2Credentials" in ((await encryptCipher(plain, key)).login as object)).toBe(false);
  });

  it("een passkey die niet opengaat blijft ongewijzigd staan (en het item heet deels kapot)", async () => {
    const { key } = await newOrgKey();
    const other = await newOrgKey();
    const foreign = await rawCred(other.key);
    const view = await decryptCipher(await rawLogin(key, [foreign, await rawCred(key)]), key);
    expect(view.broken).toBe(true);
    expect(view.login.passkeys[0].raw).toBe(foreign);
    expect(passkeyLabel(view.login.passkeys[0])).toBe("(niet te ontsleutelen)");
    const body = await encryptCipher(view, key);
    const creds = (body.login as { fido2Credentials: Record<string, unknown>[] }).fido2Credentials;
    expect(creds[0]).toBe(foreign);
    expect(await plainOf(creds[1], key)).toEqual(PLAIN);
  });

  it("noodkit: passkeys gaan mee zoals in een Bitwarden-export", async () => {
    const { key } = await newOrgKey();
    const view = await decryptCipher(await rawLogin(key, [await rawCred(key)]), key);
    const out = toExportItem(view) as { login: { fido2Credentials: Record<string, unknown>[] } };
    expect(out.login.fido2Credentials).toEqual([{ ...PLAIN, creationDate: "2026-12-01T10:00:00.000Z" }]);
  });
});
