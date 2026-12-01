import { describe, expect, it } from "vitest";
import { coverage, itemForApp, originKey, type VaultApp } from "./appCoverage";
import { emptyItem } from "./items";

const app = (key: string, url: string, extra: Partial<VaultApp> = {}): VaultApp => ({
  key,
  name: key,
  url,
  source: "clusterforge",
  group: null,
  login: "app",
  no_login: false,
  marked: false,
  ...extra,
});

function login(uri: string, extra: { deleted?: boolean } = {}) {
  const i = emptyItem(1);
  i.id = uri;
  i.login.uris = [{ uri, match: null }];
  if (extra.deleted) i.deletedDate = "2026-11-30";
  return i;
}

describe("originKey", () => {
  it("vergelijkt host en poort, zoals de Invuller", () => {
    expect(originKey("https://Grafana.lan/login")).toBe("grafana.lan:443");
    expect(originKey("grafana.lan")).toBe("grafana.lan:443");
    expect(originKey("http://10.0.0.1:3001")).toBe("10.0.0.1:3001");
    expect(originKey("http://kuma.lan")).toBe("kuma.lan:80");
    expect(originKey("androidapp://com.x")).toBeNull();
    expect(originKey("")).toBeNull();
  });
});

describe("coverage", () => {
  it("vindt items op adres, negeert de prullenbak en respecteert 'geen login'", () => {
    const apps = [
      app("grafana", "https://grafana.lan"),
      app("kuma", "http://kuma.lan:3001"),
      app("home", "https://home.lan", { no_login: true }),
      app("wiki", "https://wiki.lan"),
    ];
    const items = [login("https://grafana.lan/login"), login("kuma.lan:3001"), login("https://wiki.lan", { deleted: true })];
    const out = Object.fromEntries(coverage(apps, items).map((c) => [c.app.key, c]));
    expect(out.grafana.status).toBe("covered");
    expect(out.grafana.items).toHaveLength(1);
    // Enkel host en poort tellen: een item met "kuma.lan:3001" past bij http://kuma.lan:3001.
    expect(out.kuma.status).toBe("covered");
    expect(out.home.status).toBe("no_login");
    expect(out.wiki.status).toBe("missing");
  });

  it("maakt een item met naam en adres van de app", () => {
    const i = itemForApp(app("Grafana", "https://grafana.lan"));
    expect(i.type).toBe(1);
    expect(i.name).toBe("Grafana");
    expect(i.login.uris).toEqual([{ uri: "https://grafana.lan", match: null }]);
    expect(i.id).toBe("");
  });
});
