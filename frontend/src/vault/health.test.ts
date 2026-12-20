import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/client";
import { setLocale } from "../i18n";
import type { ItemView } from "./items";
import {
  analyze,
  changePasswordUrl,
  checkPwned,
  fetchRange,
  leakcheckDown,
  httpsVersion,
  isLocalHost,
  knownLeaks,
  leakLabel,
  leakReport,
  problemsOf,
  pwnedCount,
  sha1Hex,
  strength,
  unsecuredSites,
} from "./health";

const item = (id: string, password: string, extra: Partial<ItemView> = {}) =>
  ({ id, type: 1, deletedDate: null, login: { password }, ...extra }) as unknown as ItemView;

describe("wachtwoordgezondheid", () => {
  it("schat sterkte", () => {
    for (const weak of ["password", "Welkom2024!", "qwerty123", "123456", "azertyuiop"]) expect(strength(weak)).toBe("zwak");
    expect(strength("correct horse battery staple")).toBe("sterk");
    expect(strength("k8#Vq2!mZp9@Lw4$Rt")).toBe("sterk");
  });

  it("vindt zwakke en dubbele wachtwoorden, niet in de prullenbak", () => {
    const r = analyze([
      item("a", "zelfde-lang-wachtwoord-1"),
      item("b", "zelfde-lang-wachtwoord-1"),
      item("c", "1234"),
      item("d", "1234", { deletedDate: "2026-01-01" }),
    ]);
    expect([...r.weak]).toEqual(["c"]);
    expect(Object.fromEntries(r.reused)).toEqual({ a: 2, b: 2 });
    expect(r.checked).toBe(3);
  });

  it("stuurt enkel de eerste 5 tekens van de SHA-1 (k-anonimiteit)", async () => {
    expect(await sha1Hex("password")).toBe("5BAA61E4C9B93F3F0682250B6CF8331B7EE68FD8");
    const asked: string[] = [];
    const range = async (p: string) => {
      asked.push(p);
      return "1E4C9B93F3F0682250B6CF8331B7EE68FD8:3861493\r\n0000000000000000000000000000000000A:1";
    };
    expect(await pwnedCount("password", range)).toBe(3861493);
    expect(asked).toEqual(["5BAA6"]);
    const out = await checkPwned([item("a", "password"), item("b", "password"), item("c", "iets-anders")], range);
    expect(Object.fromEntries(out)).toEqual({ a: 3861493, b: 3861493 });
    expect(asked.length).toBe(3); // "password" maar één keer opgezocht
  });

  it("geeft de server enkel ids door en toont wat hij onthield", () => {
    const found = new Map([
      ["a", 12],
      ["b", 3],
    ]);
    expect(leakReport(found, 7)).toEqual({ items: ["a", "b"], passwords: 7 });
    const fresh = { at: "2026-12-08T03:00:00.000Z", found };
    expect(knownLeaks(fresh, undefined)).toBe(found);
    expect(knownLeaks(null, undefined)).toBeNull();
    expect(knownLeaks(null, { checked_at: null, passwords: 0, enabled: true, due: true, items: [] })).toBeNull();
    const saved = knownLeaks(null, {
      checked_at: "2026-12-08T03:00:00Z",
      passwords: 7,
      enabled: true,
      due: false,
      items: [{ cipher_id: "a", since: "2026-12-08T03:00:00Z" }],
    });
    expect(Object.fromEntries(saved!)).toEqual({ a: 0 });
    // Wachtwoord na de controle gewijzigd of in de prullenbak: niet meer als gelekt tonen.
    const a = item("a", "oud");
    const b = (at: string | null) => item("b", "nieuw", { login: { password: "nieuw", passwordRevisionDate: at } } as Partial<ItemView>);
    expect(Object.fromEntries(knownLeaks(fresh, undefined, [a, b("2026-12-08T03:05:00.000Z")])!)).toEqual({ a: 12 });
    expect(knownLeaks(fresh, undefined, [a, b("2026-12-08T02:55:00.000Z")])).toBe(found);
    expect(knownLeaks(fresh, undefined, [a, b(null)])).toBe(found);
    const trashed = item("a", "oud", { deletedDate: "2026-12-08T03:01:00.000Z" } as Partial<ItemView>);
    expect(Object.fromEntries(knownLeaks(fresh, undefined, [trashed, b(null)])!)).toEqual({ b: 3 });
    setLocale("nl");
    try {
      expect(leakLabel(0)).toBe("gelekt");
      expect(leakLabel(3861493)).toMatch(/^3.861.493× gelekt$/);
    } finally {
      setLocale("en");
    }
    expect(leakLabel(undefined)).toBe("leaked");
    expect(leakLabel(1)).toBe("leaked once");
    expect(leakLabel(3861493)).toBe("leaked 3,861,493 times");
  });

  it("per item wat er mis is, voor het overzicht per app", () => {
    const r = analyze([item("a", "kort"), item("b", "Lang-en-uniek-2026!x"), item("c", "Lang-en-uniek-2026!x")]);
    expect(problemsOf("a", r, new Map([["a", 5]]))).toEqual(["gelekt", "zwak"]);
    expect(problemsOf("b", r, null)).toEqual(["hergebruikt"]);
    expect(problemsOf("x", r, null)).toEqual([]);
    // Kluis dicht: enkel wat de server onthield (gelekt).
    expect(problemsOf("a", null, new Map([["a", 0]]))).toEqual(["gelekt"]);
    expect(problemsOf("b", null, null)).toEqual([]);
  });
});

describe("onveilige websites (backlog 238)", () => {
  const login = (id: string, uris: string[], extra: Partial<ItemView> = {}) =>
    ({
      id,
      type: 1,
      deletedDate: null,
      login: { password: "x", uris: uris.map((uri) => ({ uri, match: null })) },
      ...extra,
    }) as unknown as ItemView;

  it("vindt logins met een adres op http://, het eerste per item", () => {
    const found = unsecuredSites([
      login("router", ["https://router.example.com", "http://192.168.1.1/login"]),
      login("forum", ["HTTP://forum.example.org:8080/aanmelden", "http://forum.example.org/"]),
      login("veilig", ["https://bank.example.com", "androidapp://com.example"]),
      login("weg", ["http://oud.example.com"], { deletedDate: "2026-01-01" }),
      login("kaart", ["http://kaart.example.com"], { type: 3 } as Partial<ItemView>),
      login("leeg", ["http://", "   "]),
    ]);
    expect([...found.keys()]).toEqual(["router", "forum"]);
    expect(found.get("router")).toEqual({
      uri: "http://192.168.1.1/login",
      host: "192.168.1.1",
      local: true,
      https: "https://192.168.1.1/login",
    });
    expect(found.get("forum")).toMatchObject({ host: "forum.example.org:8080", local: false });
    expect(found.get("forum")!.https).toBe("https://forum.example.org:8080/aanmelden");
  });

  it("maakt een https-adres zonder :80", () => {
    expect(httpsVersion("http://nas.example.com:80/x?y=1")).toBe("https://nas.example.com/x?y=1");
    expect(httpsVersion("https://al.example.com")).toBeNull();
    expect(httpsVersion("ftp://example.com")).toBeNull();
    expect(httpsVersion("javascript:alert(1)")).toBeNull();
  });

  it("herkent adressen op je eigen netwerk", () => {
    for (const h of ["192.168.1.1", "10.0.0.5", "172.16.0.4", "172.17.0.1", "127.0.0.1", "169.254.1.1", "100.64.0.1",
      "localhost", "nas", "router.lan", "printer.local", "pve.home.arpa", "db.internal", "[::1]", "fd12:3456::1", "fe80::1"])
      expect(isLocalHost(h), h).toBe(true);
    for (const h of ["example.com", "8.8.8.8", "172.32.0.1", "192.169.0.1", "100.128.0.1", "2001:db8::1", "lan.example.com"])
      expect(isLocalHost(h), h).toBe(false);
  });
});

describe("lekcheck niet bereikbaar (webcheck 13/12)", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("de fout van de server behoudt haar code; niet bereikbaar is geen gewone fout", async () => {
    const body = { error: "leakcheck_unreachable", detail: "Lekcheck niet bereikbaar: … (ConnectError)." };
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify(body), { status: 503 })));
    const err = await fetchRange("ABCDE").catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe("leakcheck_unreachable");
    expect(leakcheckDown(err)).toBe(true);
  });

  it("ook een proxy die 502/504 geeft; een gewone fout of iets anders niet", () => {
    expect(leakcheckDown(new ApiError(502, "error", "Bad Gateway"))).toBe(true);
    expect(leakcheckDown(new ApiError(504, "error", "Gateway Timeout"))).toBe(true);
    expect(leakcheckDown(new ApiError(422, "invalid", "5 tekens"))).toBe(false);
    expect(leakcheckDown(new Error("kapot"))).toBe(false);
    expect(leakcheckDown(null)).toBe(false);
  });
});

describe("changePasswordUrl", () => {
  it("geeft de well-known wijzigpagina van de site", () => {
    expect(changePasswordUrl("https://github.com/login")).toBe("https://github.com/.well-known/change-password");
    expect(changePasswordUrl("nas.lan:5001")).toBe("https://nas.lan:5001/.well-known/change-password");
    expect(changePasswordUrl("androidapp://com.example")).toBeNull();
    expect(changePasswordUrl("")).toBeNull();
  });
});
