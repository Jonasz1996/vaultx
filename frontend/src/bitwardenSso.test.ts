import { afterEach, describe, expect, it, vi } from "vitest";
import { authorizeUrl, isSsoHash, parseSsoHash, startBitwardenSso } from "./bitwardenSso";

// Zoals SsoUrlService.buildSsoUrl van Bitwarden (state en codeChallenge niet gecodeerd).
const CLI_HASH =
  "#/sso?clientId=cli&redirectUri=http%3A%2F%2Flocalhost%3A8065&state=AbC123xyz&codeChallenge=Q2hhbGxlbmdlLXZhbi1kZS1hcHAtNDMtdGVrZW5zLWxhbmc";
const BROWSER_HASH =
  "#/sso?clientId=browser&redirectUri=https%3A%2F%2Fvaultx.example%2Fsso-connector.html&state=s7ate:clientId=browser&codeChallenge=Q2hhbGxlbmdlLXZhbi1kZS1hcHAtNDMtdGVrZW5zLWxhbmc&email=jonas%40example.com&identifier=Mijn%20Org!";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("parseSsoHash", () => {
  it("leest de vraag van de CLI en de extensie", () => {
    expect(isSsoHash(CLI_HASH)).toBe(true);
    expect(isSsoHash("#/vault")).toBe(false);
    expect(parseSsoHash(CLI_HASH)).toEqual({
      clientId: "cli",
      redirectUri: "http://localhost:8065",
      state: "AbC123xyz",
      codeChallenge: "Q2hhbGxlbmdlLXZhbi1kZS1hcHAtNDMtdGVrZW5zLWxhbmc",
      identifier: "vaultx",
    });
    const browser = parseSsoHash(BROWSER_HASH);
    expect(browser?.state).toBe("s7ate:clientId=browser");
    expect(browser?.identifier).toBe("MijnOrg");
  });

  it("geeft null als er iets ontbreekt", () => {
    expect(parseSsoHash("#/sso")).toBeNull();
    expect(parseSsoHash("#/sso?clientId=cli&state=x")).toBeNull();
  });
});

describe("authorizeUrl", () => {
  it("zet de identificatie achter de state, zoals de webkluis van Bitwarden", () => {
    const start = parseSsoHash(BROWSER_HASH)!;
    const url = new URL(authorizeUrl(start, "tok"), "https://vaultx.example");
    expect(url.pathname).toBe("/identity/connect/authorize");
    const q = url.searchParams;
    expect(q.get("client_id")).toBe("browser");
    expect(q.get("redirect_uri")).toBe("https://vaultx.example/sso-connector.html");
    expect(q.get("state")).toBe("s7ate:clientId=browser_identifier=MijnOrg");
    expect(q.get("code_challenge_method")).toBe("S256");
    expect(q.get("response_type")).toBe("code");
    expect(q.get("ssoToken")).toBe("tok");
    // Al een identificatie in de state: niet nog eens.
    expect(new URL(authorizeUrl({ ...start, state: "a_identifier=b" }, "t"), "https://x").searchParams.get("state")).toBe(
      "a_identifier=b",
    );
  });
});

describe("startBitwardenSso", () => {
  it("vraagt prevalidate en stuurt door naar authorize", async () => {
    const fetchMock = vi.fn(async () => new Response(JSON.stringify({ token: "tok" }), { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const root = document.createElement("div");
    const go = vi.fn();
    await startBitwardenSso(CLI_HASH, root, go);
    expect(fetchMock).toHaveBeenCalledWith("/identity/sso/prevalidate?domainHint=vaultx", expect.anything());
    expect(go).toHaveBeenCalledTimes(1);
    const url = new URL(go.mock.calls[0][0] as string, "https://vaultx.example");
    expect(url.searchParams.get("redirect_uri")).toBe("http://localhost:8065");
    expect(url.searchParams.get("state")).toBe("AbC123xyz_identifier=vaultx");
  });

  it("toont waarom het niet kan (plugin uit)", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => new Response(JSON.stringify({ message: "Inloggen ... staat uit in VaultX." }), { status: 400 })),
    );
    const root = document.createElement("div");
    const go = vi.fn();
    await startBitwardenSso(CLI_HASH, root, go);
    expect(go).not.toHaveBeenCalled();
    expect(root.querySelector("[role=alert]")?.textContent).toBe("Inloggen ... staat uit in VaultX.");
  });

  it("onvolledige vraag: uitleg, geen aanvraag", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const root = document.createElement("div");
    await startBitwardenSso("#/sso", root, vi.fn());
    expect(fetchMock).not.toHaveBeenCalled();
    expect(root.textContent).toContain("onvolledig");
  });
});
