import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { loadNamespaces, setLocale } from "./index";
import { serverText } from "./server";

describe("zinnen van de server vertalen (serverText)", () => {
  beforeAll(async () => {
    await loadNamespaces("systemStatus");
  });
  afterAll(() => setLocale("en"));

  it("vertaalt een vaste fout en laat een onbekende zin staan", () => {
    setLocale("en");
    expect(serverText("De Authentik-API is niet ingesteld (Integraties > Authentik-API).")).toBe(
      "The Authentik API is not set up (Integrations > Authentik API).",
    );
    expect(serverText("Plugin 'Links' staat uit (Instellingen > Plugins)")).toBe("Plugin 'Links' is off (Settings > Plugins)");
    expect(serverText("Iets wat de server nog niet vertaalt")).toBe("Iets wat de server nog niet vertaalt");
    expect(serverText("")).toBe("");
  });

  it("vult de waarden in, ook als die zelf een zin van de server zijn", () => {
    setLocale("en");
    const checks = "systemStatus.checks";
    expect(serverText("Schema op de nieuwste migratie (0081)", checks)).toBe("Schema at the newest migration (0081)");
    expect(serverText("Niet nagekeken: geen API-token (Integraties > Authentik-API)", checks)).toBe(
      "Not checked: no API token (Integrations > Authentik API)",
    );
    expect(serverText("Niet nagekeken: De Authentik-API is niet ingesteld op de VaultX-server", checks)).toBe(
      "Not checked: The Authentik API is not set up on the VaultX server",
    );
    // Het meest specifieke sjabloon wint van een algemener.
    expect(serverText("12 taken liepen op tijd, 3 nog niet aan de beurt na het starten", checks)).toBe(
      "12 jobs ran on time, 3 not due yet after the start",
    );
    expect(serverText("Alle 45 plugins staan aan (standaard uit: push, updates)", checks)).toBe(
      "All 45 plugins are on (off by default: push, updates)",
    );
  });

  it("laat het Nederlands van de server staan in het Nederlands", () => {
    setLocale("nl");
    expect(serverText("De Authentik-API is niet ingesteld (Integraties > Authentik-API).")).toBe(
      "De Authentik-API is niet ingesteld (Integraties > Authentik-API).",
    );
  });
});
