import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { emptyItem, type ItemView } from "./items";
import { parseSharedText } from "./send";
import { shareParts, sharePreview, shareText } from "./shareItem";
import { loadAll, setLocale } from "../i18n";

function login(extra: Partial<ItemView> = {}): ItemView {
  const item = emptyItem(1);
  item.name = "Router";
  item.login = {
    username: "admin",
    password: "S3cret: met dubbelpunt",
    totp: "JBSWY3DPEHPK3PXP",
    uris: [{ uri: "https://router.lan", match: null }, { uri: "", match: null }],
    passwordRevisionDate: null,
    passkeys: [],
  };
  item.notes = "Eerste regel\ntweede regel";
  item.fields = [
    { name: "PIN", value: "4321", type: 1, linkedId: null },
    { name: "vx:verloopt", value: "2027-01-01", type: 0, linkedId: null },
    { name: "Gekoppeld", value: "", type: 3, linkedId: 100 },
    { name: "Poort: intern", value: "8443", type: 0, linkedId: null },
  ];
  return Object.assign(item, extra);
}

// Deze tests controleren de Nederlandse teksten; vitest draait standaard in het Engels.
beforeAll(async () => {
  await loadAll();
  setLocale("nl");
});
afterAll(() => setLocale("en"));

describe("kluisitem delen via een link", () => {
  it("kiest standaard gebruikersnaam, wachtwoord en website; TOTP, velden en notities enkel bewust", () => {
    const parts = shareParts(login());
    expect(parts.map((p) => p.id)).toEqual(["username", "password", "uri-0", "totp", "field-0", "field-3", "notes"]);
    expect(parts.filter((p) => p.preselect).map((p) => p.id)).toEqual(["username", "password", "uri-0"]);
    // Geen ":" in een label (dat scheidt label en waarde); vx:-velden en gekoppelde velden niet.
    expect(parts.find((p) => p.id === "field-3")?.label).toBe("Poort intern");
    expect(parts.find((p) => p.id === "password")?.secret).toBe(true);
  });

  it("deelt geen verborgen wachtwoord of verborgen velden als de beheerder ze verbergt", () => {
    const ids = shareParts(login({ viewPassword: false })).map((p) => p.id);
    expect(ids).not.toContain("password");
    expect(ids).not.toContain("totp");
    expect(ids).not.toContain("field-0");
  });

  it("maakt een tekst die de publieke pagina weer in velden splitst", () => {
    const parts = shareParts(login());
    const text = shareText(parts, new Set(["username", "password", "uri-0", "field-0", "notes"]));
    expect(text).toBe(
      "Gebruikersnaam: admin\nWachtwoord: S3cret: met dubbelpunt\nWebsite: https://router.lan\nPIN: 4321\n\nNotities:\nEerste regel\ntweede regel",
    );
    expect(parseSharedText(text)).toEqual({
      fields: [
        { label: "Gebruikersnaam", value: "admin" },
        { label: "Wachtwoord", value: "S3cret: met dubbelpunt" },
        { label: "Website", value: "https://router.lan" },
        { label: "PIN", value: "4321" },
      ],
      rest: "Notities:\nEerste regel\ntweede regel",
    });
  });

  it("kaart, identiteit en SSH-sleutel", () => {
    const card = emptyItem(3);
    card.card = { cardholderName: "J. Peeters", brand: "Visa", number: "4111111111111111", expMonth: "3", expYear: "2028", code: "123" };
    expect(shareText(shareParts(card), new Set(["number", "exp", "code"]))).toBe(
      "Kaartnummer: 4111111111111111\nVervaldatum: 03 / 2028\nBeveiligingscode: 123",
    );
    const id = emptyItem(4);
    id.identity.firstName = "Jan";
    id.identity.ssn = "90.01.01-123.45";
    expect(shareParts(id).map((p) => [p.id, p.preselect])).toEqual([
      ["firstName", true],
      ["ssn", false],
    ]);
    const ssh = emptyItem(5);
    ssh.sshKey = { privateKey: "-----BEGIN-----\nabc\n-----END-----", publicKey: "ssh-ed25519 AAAA", keyFingerprint: "SHA256:x" };
    const parts = shareParts(ssh);
    expect(parts.filter((p) => p.preselect).map((p) => p.id)).toEqual(["fingerprint", "publicKey"]);
    expect(shareText(parts, new Set(["privateKey"]))).toBe("Private sleutel:\n-----BEGIN-----\nabc\n-----END-----");
    expect(sharePreview(parts.find((p) => p.id === "privateKey")!)).toMatch(/^•+$/);
  });

  it("gewone tekst blijft tekst", () => {
    expect(parseSharedText("wifi gasten: zomer-2026\ntweede regel")).toEqual({
      fields: [],
      rest: "wifi gasten: zomer-2026\ntweede regel",
    });
    expect(parseSharedText("pin kluis: 4321")).toEqual({ fields: [{ label: "pin kluis", value: "4321" }], rest: "" });
    expect(parseSharedText("Notities:\nx")).toEqual({ fields: [], rest: "Notities:\nx" });
  });
});
