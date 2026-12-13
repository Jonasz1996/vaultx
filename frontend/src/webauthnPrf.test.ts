// Backlog 264: de PRF-uitvoer van een passkey blijft in de browser. Hier speelt een nep-navigator.credentials
// de passkey; de antwoorden voor de server mogen de uitvoer nergens bevatten.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createWithPrf, getWithPrf, prfOfNewPasskey } from "./webauthnPrf";

const SECRET = Uint8Array.from({ length: 32 }, (_, i) => 7 * i);
const b64url = (bytes: Uint8Array) => btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const SALT = b64url(Uint8Array.from({ length: 32 }, (_, i) => i));

function fakeCredential(prf: AuthenticationExtensionsPRFOutputs, attestation: boolean) {
  const buf = (n: number) => new Uint8Array(n).fill(n).buffer;
  return {
    id: "cred-1",
    rawId: buf(16),
    type: "public-key",
    response: attestation
      ? { clientDataJSON: buf(3), attestationObject: buf(4), getTransports: () => ["internal"] }
      : { clientDataJSON: buf(3), authenticatorData: buf(5), signature: buf(6), userHandle: null },
    getClientExtensionResults: () => ({ prf }),
  };
}

function stubCredentials(create: unknown, get: unknown) {
  const calls: { create: unknown[]; get: unknown[] } = { create: [], get: [] };
  vi.stubGlobal("navigator", {
    ...navigator,
    credentials: {
      create: async (o: unknown) => (calls.create.push(o), create),
      get: async (o: unknown) => (calls.get.push(o), get),
    },
  });
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("passkeys met PRF", () => {
  it("koppelen: enkel 'PRF aan' gaat naar de server, de uitvoer blijft hier", async () => {
    const calls = stubCredentials(fakeCredential({ enabled: true, results: { first: SECRET.slice().buffer } }, true), null);
    const out = await createWithPrf(
      { challenge: "AAAA", user: { id: "AQID", name: "a", displayName: "a" }, rp: { id: "x" }, extensions: { prf: {} } },
      SALT,
    );
    expect(out.enabled).toBe(true);
    expect(Array.from(out.prf ?? [])).toEqual(Array.from(SECRET));
    expect(out.credential.clientExtensionResults).toEqual({ prf: { enabled: true } });
    expect(JSON.stringify(out.credential)).not.toContain(b64url(SECRET));
    const asked = (calls.create[0] as { publicKey: PublicKeyCredentialCreationOptions }).publicKey;
    expect(new Uint8Array(asked.extensions?.prf?.eval?.first as ArrayBuffer)[1]).toBe(1);
  });

  it("koppelen zonder PRF-uitvoer: een tweede aanraking geeft ze", async () => {
    stubCredentials(fakeCredential({ enabled: true }, true), fakeCredential({ results: { first: SECRET.slice() } }, false));
    const out = await createWithPrf({ challenge: "AAAA", user: { id: "AQID", name: "a", displayName: "a" } }, SALT);
    expect(out.prf).toBeNull();
    const prf = await prfOfNewPasskey(String(out.credential.rawId), SALT, "x");
    expect(Array.from(prf ?? [])).toEqual(Array.from(SECRET));
  });

  it("een passkey zonder PRF zegt het", async () => {
    stubCredentials(fakeCredential({ enabled: false }, true), null);
    const out = await createWithPrf({ challenge: "AAAA", user: { id: "AQID", name: "a", displayName: "a" } }, SALT);
    expect(out.enabled).toBe(false);
    expect(out.prf).toBeNull();
  });

  it("ontgrendelen: het antwoord voor de server bevat geen uitbreidingen", async () => {
    const calls = stubCredentials(null, fakeCredential({ results: { first: SECRET.slice().buffer } }, false));
    const { assertion, prf } = await getWithPrf({
      challenge: "AAAA",
      allowCredentials: [{ id: "AQID", type: "public-key" }],
      extensions: { prf: { eval: { first: SALT } } },
    });
    expect(Array.from(prf ?? [])).toEqual(Array.from(SECRET));
    expect(Object.keys(assertion)).toEqual(["id", "rawId", "type", "response"]);
    expect(JSON.stringify(assertion)).not.toContain(b64url(SECRET));
    const asked = (calls.get[0] as { publicKey: PublicKeyCredentialRequestOptions }).publicKey;
    expect(new Uint8Array(asked.extensions?.prf?.eval?.first as ArrayBuffer)).toHaveLength(32);
  });

  it("zonder PRF-invoer van de server: niet", async () => {
    stubCredentials(null, null);
    await expect(getWithPrf({ challenge: "AAAA" })).rejects.toThrow(/PRF/);
  });
});
