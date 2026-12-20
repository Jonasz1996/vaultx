import { describe, expect, it } from "vitest";
import { findDuplicates, planMerge, siteOf } from "./duplicates";
import { emptyItem, type ItemView } from "./items";

let n = 0;
function login(name: string, user: string, password: string, uris: string[], extra: Partial<ItemView> = {}): ItemView {
  const base = emptyItem(1);
  n += 1;
  return {
    ...base,
    id: `00000000-0000-0000-0000-${String(n).padStart(12, "0")}`,
    name,
    edit: true,
    viewPassword: true,
    revisionDate: `2026-01-${String(n).padStart(2, "0")}T00:00:00Z`,
    login: { ...base.login, username: user, password, uris: uris.map((uri) => ({ uri, match: null })) },
    ...extra,
  };
}

describe("dubbele items", () => {
  it("site: host en poort, zonder www", () => {
    expect(siteOf("https://www.GitHub.com/login")).toBe("github.com");
    expect(siteOf("nas.lan:5001")).toBe("nas.lan:5001");
    expect(siteOf("")).toBeNull();
  });

  it("groepeert dezelfde gebruikersnaam op dezelfde site, per kluis", () => {
    const a = login("GitHub", "jonas", "een", ["https://github.com"]);
    const b = login("github.com", "Jonas", "twee", ["https://www.github.com/login"]);
    const c = login("GitHub werk", "werk", "drie", ["https://github.com"]);
    const d = login("GitHub gedeeld", "jonas", "vier", ["https://github.com"], { organizationId: "org" });
    const e = login("Router", "admin", "x", []);
    const f = login("router", "admin", "x", []);
    const gone = login("GitHub oud", "jonas", "vijf", ["github.com"], { deletedDate: "2026-02-01" });
    const groups = findDuplicates([a, b, c, d, e, f, gone]);
    expect(groups.map((g) => g.items.map((i) => i.name).sort())).toEqual([
      ["GitHub", "github.com"],
      ["Router", "router"],
    ]);
  });

  it("samenvoegen: het laatst gewijzigde blijft en krijgt alles van de andere", () => {
    const old = login("Oud", "jonas", "oud-wachtwoord", ["https://example.com", "https://login.example.com"], {
      notes: "notitie oud",
      fields: [{ name: "pin", value: "1234", type: 1, linkedId: null }],
    });
    old.login.totp = "JBSWY3DPEHPK3PXP";
    const fresh = login("Nieuw", "jonas", "nieuw-wachtwoord", ["https://example.com"], { notes: "notitie nieuw", favorite: false });
    const plan = planMerge([old, fresh]);
    expect(plan.merged.id).toBe(fresh.id);
    expect(plan.trash).toEqual([old.id]);
    expect(plan.merged.login.password).toBe("nieuw-wachtwoord");
    expect(plan.merged.login.uris.map((u) => u.uri)).toEqual(["https://example.com", "https://login.example.com"]);
    expect(plan.merged.login.totp).toBe("JBSWY3DPEHPK3PXP");
    expect(plan.merged.fields).toHaveLength(1);
    expect(plan.merged.notes).toContain("notitie nieuw");
    expect(plan.merged.notes).toContain("notitie oud");
    expect(plan.merged.passwordHistory.map((h) => h.password)).toEqual(["oud-wachtwoord"]);
  });

  it("samenvoegen zonder wachtwoord: het overgenomen wachtwoord staat niet ook in de geschiedenis", () => {
    const withPw = login("Oud", "jonas", "het-wachtwoord", ["https://example.net"]);
    const empty = login("Nieuw", "jonas", "", ["https://example.net"]);
    const plan = planMerge([withPw, empty]);
    expect(plan.merged.id).toBe(empty.id);
    expect(plan.merged.login.password).toBe("het-wachtwoord");
    expect(plan.merged.passwordHistory).toEqual([]);
  });

  it("een item met bijlagen blijft staan", () => {
    const file = { id: "f", fileName: "x.txt", size: "1", sizeName: "1 B", url: null, key: null } as unknown as ItemView["attachments"][number];
    const withFile = login("Met bijlage", "jonas", "a", ["https://example.org"], { attachments: [file] });
    const newer = login("Nieuwer", "jonas", "b", ["https://example.org"]);
    const plan = planMerge([withFile, newer]);
    expect(plan.merged.id).toBe(withFile.id);
    expect(plan.trash).toEqual([newer.id]);
    const two = planMerge([withFile, { ...newer, attachments: [file] }]);
    expect(two.trash).toEqual([]);
    expect(two.kept).toHaveLength(1);
  });

  it("een item met een passkey die niet te ontsleutelen is, gaat niet naar de prullenbak", () => {
    const broken = { credentialId: "x", raw: { credentialId: "2.abc" } } as unknown as ItemView["login"]["passkeys"][number];
    const old = login("Oud", "jonas", "a", ["https://passkey.example"]);
    const withKey = { ...old, login: { ...old.login, passkeys: [broken] } };
    const newer = login("Nieuw", "jonas", "b", ["https://passkey.example"]);
    const plan = planMerge([withKey, newer]);
    expect(plan.merged.id).toBe(newer.id);
    expect(plan.trash).toEqual([]);
    expect(plan.kept).toEqual([withKey.id]);
    expect(plan.merged.login.passkeys).toEqual([]);
  });
});
