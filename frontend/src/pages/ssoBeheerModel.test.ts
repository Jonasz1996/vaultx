import { describe, expect, it } from "vitest";
import { emptyItem } from "../vault/items";
import { originKey } from "../vault/appCoverage";
import { translate } from "../i18n";
import {
  autofillOptions,
  checkText,
  lines,
  methodName,
  methodText,
  worstStatus,
  type CheckResult,
} from "./ssoBeheerModel";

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
      login("npm", "https://npm.example.com/login"),
      login("ip", "https://192.168.1.5:81"),
      login("gedeeld", "https://npm.example.com", { organizationId: "org" }),
      login("weg", "https://npm.example.com", { deletedDate: "2026-12-01" }),
      { ...emptyItem(2), id: "notitie" },
    ];
    const { personal, suggested } = autofillOptions(items, ["npm.example.com"].map(originKey));
    expect(personal.map((i) => i.id)).toEqual(["npm", "ip"]);
    expect([...suggested]).toEqual(["npm"]);
  });

  it("host met poort", () => {
    const items = [login("pve", "https://pve.example.com:8006"), login("pve443", "https://pve.example.com")];
    const { suggested } = autofillOptions(items, [originKey("pve.example.com:8006")]);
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

describe("teksten in de taal van de gebruiker (webcheck 13/12)", () => {
  const en = (key: string, vars?: Record<string, string | number>) => translate("en", key, vars);
  const nl = (key: string, vars?: Record<string, string | number>) => translate("nl", key, vars);
  type Check = CheckResult["checks"][number];
  const check = (code: string | undefined, message: string, vars?: Check["vars"]): Check => ({
    level: "let_op",
    code,
    message,
    vars,
  });

  it("een controle met code in het Engels, in het Nederlands dezelfde tekst als de server", () => {
    const ok = check("app_ok", "App bereikbaar (app.example.com, HTTP 200)", { host: "app.example.com", status: 200 });
    expect(checkText(en, ok)).toBe("App reachable (app.example.com, HTTP 200)");
    expect(checkText(nl, ok)).toBe(ok.message);
    const bad = check("app_down", "App niet bereikbaar vanaf VaultX (ongeldig adres)", { why: "ongeldig adres" });
    expect(checkText(en, bad)).toBe("App not reachable from VaultX (invalid address)");
    expect(checkText(nl, bad)).toBe(bad.message);
  });

  it("zonder code of met een onbekende code de tekst van de server", () => {
    expect(checkText(en, check(undefined, "Oude server"))).toBe("Oude server");
    expect(checkText(en, check("nieuw_van_later", "Nieuwe controle"))).toBe("Nieuwe controle");
  });

  it("methodes, ook samengesteld; OIDC en forward-auth blijven gelijk", () => {
    expect(methodText(en, "OIDC + lokaal")).toBe("OIDC + local");
    expect(methodText(en, "geen provider")).toBe("no provider");
    expect(methodText(nl, "lokaal laten")).toBe("lokaal laten");
    expect(methodText(en, "forward-auth")).toBe("forward-auth");
    expect(methodName(en, "keep_local")).toBe("keep local");
    expect(methodName(nl, "forward_auth")).toBe("forward-auth");
    expect(methodName(en, "iets_anders")).toBe("iets_anders");
  });
});
