// Klonen in de webkluis (backlog 181): dezelfde inhoud, zonder passkeys, bijlagen en geschiedenis.
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { decryptText, newOrgKey } from "./crypto";
import { cloneItem, emptyItem, encryptCipher, type ItemView, type OrgView, type PasskeyView, type RawCipher } from "./items";
import { loadAll, setLocale } from "../i18n";

const PASSKEY = {
  credentialId: "6f3c1e2a-9b4d-4c1e-8f00-1234567890ab",
  rpId: "github.com",
  userName: "jonas",
  creationDate: "2026-12-01T10:00:00.000Z",
} as unknown as PasskeyView;

function login(extra: Partial<ItemView> = {}): ItemView {
  const v = emptyItem(1, "map-1");
  return {
    ...v,
    id: "c1",
    name: "GitHub",
    notes: "notitie",
    favorite: true,
    reprompt: true,
    login: {
      username: "jonas",
      password: "geheim",
      totp: "JBSWY3DPEHPK3PXP",
      uris: [{ uri: "https://github.com", match: null }],
      passwordRevisionDate: "2026-12-01T10:00:00.000Z",
      passkeys: [PASSKEY],
    },
    fields: [{ name: "pin", value: "1234", type: 1, linkedId: null }],
    passwordHistory: [{ password: "oud", lastUsedDate: "2026-11-01T00:00:00.000Z" }],
    attachments: [
      { id: "a1", fileName: "plan.pdf", sizeName: "1 KB", url: "", key: null },
      { id: "a2", fileName: "foto.png", sizeName: "2 KB", url: "", key: null },
    ],
    revisionDate: "2026-12-01T10:00:00.000Z",
    creationDate: "2026-11-01T10:00:00.000Z",
    raw: { id: "c1", key: "2.oud|oud|oud", revisionDate: "2026-12-01T10:00:00.000Z" } as unknown as RawCipher,
    ...extra,
  };
}

const org = (manager: boolean, readOnly: Record<string, boolean>): OrgView => ({
  id: "o1",
  name: "Acme",
  manager,
  collections: Object.entries(readOnly).map(([id, ro]) => ({ id, name: id, readOnly: ro })),
});

// Deze tests controleren de Nederlandse teksten; vitest draait standaard in het Engels.
beforeAll(async () => {
  await loadAll();
  setLocale("nl");
});
afterAll(() => setLocale("en"));

describe("cloneItem", () => {
  it("kopieert de inhoud als nieuw item, zonder passkeys, bijlagen en geschiedenis", () => {
    const original = login();
    const c = cloneItem(original);
    expect(c).not.toBeNull();
    const { view, left, personal } = c!;
    expect(view.id).toBe("");
    expect(view.raw).toBeNull();
    expect(view.name).toBe("GitHub - kopie");
    expect(view.folderId).toBe("map-1");
    expect([view.favorite, view.reprompt, view.notes]).toEqual([true, true, "notitie"]);
    expect(view.login.username).toBe("jonas");
    expect(view.login.password).toBe("geheim");
    expect(view.login.totp).toBe("JBSWY3DPEHPK3PXP");
    expect(view.login.uris).toEqual([{ uri: "https://github.com", match: null }]);
    expect(view.login.passwordRevisionDate).toBeNull();
    expect(view.fields).toEqual(original.fields);
    expect(view.login.passkeys).toEqual([]);
    expect(view.attachments).toEqual([]);
    expect(view.passwordHistory).toEqual([]);
    expect([view.revisionDate, view.creationDate, view.deletedDate, view.archivedDate]).toEqual(["", "", null, null]);
    expect(left).toEqual(["1 passkey", "2 bijlagen", "de wachtwoordgeschiedenis"]);
    expect(personal).toBe(false);

    // Een echte kopie: de kloon aanpassen raakt het origineel niet.
    view.login.uris[0].uri = "https://evil.test";
    view.fields[0].value = "0000";
    expect(original.login.uris[0].uri).toBe("https://github.com");
    expect(original.fields[0].value).toBe("1234");
  });

  it("niets achtergelaten: een lege lijst", () => {
    const c = cloneItem(login({ attachments: [], passwordHistory: [], login: { ...login().login, passkeys: [] } }));
    expect(c!.left).toEqual([]);
  });

  it("geen kloon van een verborgen wachtwoord of een beschadigd item", () => {
    expect(cloneItem(login({ viewPassword: false }))).toBeNull();
    expect(cloneItem(login({ broken: true }))).toBeNull();
  });

  it("gedeelde kluis: in de collecties waar je mag bewerken, anders persoonlijk", () => {
    const shared = login({ organizationId: "o1", collectionIds: ["ro", "rw"], edit: true });
    expect(cloneItem(shared, org(false, { ro: true, rw: false }))!.view).toMatchObject({
      organizationId: "o1",
      collectionIds: ["rw"],
    });
    // Enkel in een collectie met leesrecht: de eerste waar je wel mag bewerken.
    const readOnly = login({ organizationId: "o1", collectionIds: ["ro"], edit: false });
    expect(cloneItem(readOnly, org(false, { ro: true, rw: false }))!.view.collectionIds).toEqual(["rw"]);
    // Nergens bewerken: de kopie wordt persoonlijk.
    const c = cloneItem(readOnly, org(false, { ro: true }))!;
    expect(c.personal).toBe(true);
    expect([c.view.organizationId, c.view.collectionIds]).toEqual([null, []]);
    // Een beheerder houdt alle collecties.
    expect(cloneItem(shared, org(true, { ro: true, rw: false }))!.view.collectionIds).toEqual(["ro", "rw"]);
    // De gedeelde kluis is er niet meer (geen sleutel): persoonlijk.
    expect(cloneItem(shared)!.personal).toBe(true);
  });

  it("bewaren: een nieuw item, zonder de sleutel, revisie of passkeys van het origineel", async () => {
    const { key } = await newOrgKey();
    const body = await encryptCipher(cloneItem(login())!.view, key);
    expect(body.key).toBeNull();
    expect(body.lastKnownRevisionDate).toBeNull();
    expect(body.passwordHistory).toBeNull();
    const out = body.login as Record<string, unknown>;
    expect("fido2Credentials" in out).toBe(false);
    expect(await decryptText(String(body.name), key)).toBe("GitHub - kopie");
    expect(await decryptText(String(out.password), key)).toBe("geheim");
  });
});
