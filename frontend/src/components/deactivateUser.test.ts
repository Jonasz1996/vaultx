import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { setLocale } from "../i18n";
import { describeLogout } from "./deactivateUser";

describe("deactiveren en afmelden in Authentik (backlog 269)", () => {
  beforeAll(() => setLocale("nl"));
  afterAll(() => setLocale("en"));

  it("in het Engels voor wie Engels koos (webcheck 13/12)", () => {
    setLocale("en");
    expect(describeLogout("bob", { ended: 1, accounts: ["bob"], skipped: [], not_found: 2 }).text).toBe(
      "bob is deactivated and signed out in Authentik: 1 session ended (bob). 2 identities no longer exist in Authentik.",
    );
    setLocale("nl");
  });

  it("zegt hoeveel sessies van wie, en wie overgeslagen is", () => {
    expect(describeLogout("bob", { ended: 2, accounts: ["bob"], skipped: [], not_found: 0 })).toEqual({
      tone: "info",
      text: "bob is gedeactiveerd en afgemeld in Authentik: 2 sessies beëindigd (bob).",
      retry: false,
    });
    expect(describeLogout("bob", { ended: 1, accounts: ["bob", "bob2"], skipped: ["akadmin"], not_found: 1 }).text).toBe(
      "bob is gedeactiveerd en afgemeld in Authentik: 1 sessie beëindigd (bob, bob2). De authentik Default Admin " +
        "(akadmin) is overgeslagen: die meldt VaultX nooit af. 1 identiteit bestaat niet (meer) in Authentik.",
    );
    expect(describeLogout("bob", { ended: 0, accounts: [], skipped: ["akadmin"], not_found: 2 }).text).toBe(
      "bob is gedeactiveerd. In Authentik was er niemand om af te melden. De authentik Default Admin (akadmin) is " +
        "overgeslagen: die meldt VaultX nooit af. 2 identiteiten bestaan niet (meer) in Authentik.",
    );
  });

  it("blijft gedeactiveerd als Authentik faalt, met opnieuw proberen", () => {
    expect(describeLogout("bob", { error: "Authentik: niet bereikbaar" })).toEqual({
      tone: "warn",
      text: "bob is gedeactiveerd, maar afmelden in Authentik lukte niet: Authentik: niet bereikbaar",
      retry: true,
    });
  });
});
