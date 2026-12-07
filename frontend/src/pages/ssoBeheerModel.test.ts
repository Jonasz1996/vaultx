import { describe, expect, it } from "vitest";
import { emptyItem } from "../vault/items";
import { originKey } from "../vault/appCoverage";
import { autofillOptions, lines, worstStatus, type CheckResult } from "./ssoBeheerModel";

function login(id: string, uri: string, extra: Partial<ReturnType<typeof emptyItem>> = {}) {
  const i = emptyItem(1);
  i.id = id;
  i.name = id;
  i.login = { ...i.login, uris: [{ uri, match: null }] };
  return { ...i, ...extra };
}

describe("autofillOptions", () => {
  it("enkel persoonlijke login-items, passende eerst gemarkeerd", () => {
    const items = [
      login("npm", "https://npm.jbogaert.be/login"),
      login("ip", "https://192.168.10.5:81"),
      login("gedeeld", "https://npm.jbogaert.be", { organizationId: "org" }),
      login("weg", "https://npm.jbogaert.be", { deletedDate: "2026-12-01" }),
      { ...emptyItem(2), id: "notitie" },
    ];
    const { personal, suggested } = autofillOptions(items, ["npm.jbogaert.be"].map(originKey));
    expect(personal.map((i) => i.id)).toEqual(["npm", "ip"]);
    expect([...suggested]).toEqual(["npm"]);
  });

  it("host met poort", () => {
    const items = [login("pve", "https://pve.jbogaert.be:8006"), login("pve443", "https://pve.jbogaert.be")];
    const { suggested } = autofillOptions(items, [originKey("pve.jbogaert.be:8006")]);
    expect([...suggested]).toEqual(["pve"]);
  });
});

describe("worstStatus en lines", () => {
  it("slechtste uitkomst over de Authentik-apps van een rij", () => {
    const r = (slug: string, status: CheckResult["status"]): [string, CheckResult] => [
      slug,
      { slug, status, checks: [] },
    ];
    const results = new Map([r("a", "ok"), r("b", "let_op"), r("c", "fout")]);
    expect(worstStatus(["a"], results)).toBe("ok");
    expect(worstStatus(["a", "b"], results)).toBe("let_op");
    expect(worstStatus(["b", "c"], results)).toBe("fout");
    expect(worstStatus(["x"], results)).toBeNull();
  });
  it("regels en komma's", () => {
    expect(lines(" https://a \n\nhttps://b, groep ")).toEqual(["https://a", "https://b", "groep"]);
  });
});
