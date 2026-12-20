import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { candidates, initialChoice, toggle, updateBody } from "./npmHardeningModel";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const host = (id: number, label: string, missing: string[], extra: Record<string, unknown> = {}) => ({
  id,
  label,
  enabled: true,
  hardening: { missing, skip: false, no_cert: false },
  ...extra,
});

describe("NPM beveiliging (backlog 199)", () => {
  it("toont enkel actieve hosts die iets missen; bewust zo en uitgeschakeld apart", () => {
    const rows = [
      host(1, "a.example.com", ["ssl_forced", "hsts_enabled"]),
      host(2, "b.example.com", []),
      host(3, "c.example.com", ["http2_support"], { hardening: { missing: ["http2_support"], skip: true, no_cert: false } }),
      host(4, "d.example.com", ["block_exploits"], { enabled: false }),
      { id: 5, label: "e.example.com" },
    ];
    const { open, skipped, disabled } = candidates(rows as never);
    expect(open.map((c) => c.id)).toEqual([1]);
    expect(skipped).toEqual(["c.example.com"]);
    expect(disabled).toBe(1);
  });

  it("vinkt alles aan behalve HSTS, en stuurt enkel de gekozen vlaggen", () => {
    const [c] = candidates([host(1, "a", ["ssl_forced", "http2_support", "hsts_enabled", "block_exploits"])] as never).open;
    const choice = initialChoice(c);
    expect(choice).toEqual(["ssl_forced", "http2_support", "block_exploits"]);
    const withHsts = toggle(choice, "hsts_enabled");
    expect(withHsts).toEqual(["ssl_forced", "http2_support", "hsts_enabled", "block_exploits"]);
    expect(toggle(withHsts, "http2_support")).toEqual(["ssl_forced", "hsts_enabled", "block_exploits"]);
    expect(updateBody(1, ["ssl_forced", "hsts_enabled"])).toEqual({
      action: "update",
      npm_id: 1,
      data: { ssl_forced: true, hsts_enabled: true },
      confirm_removals: false,
    });
  });

  it("vinkt Block Common Exploits niet aan op een host met Authentik forward auth over http", () => {
    const risky = { missing: ["block_exploits"], skip: false, no_cert: true, forward_auth: true };
    const safe = { missing: ["ssl_forced", "block_exploits"], skip: false, no_cert: false, forward_auth: true };
    const [a, b] = candidates([
      host(1, "a", [], { hardening: risky }),
      host(2, "b", [], { hardening: safe }),
    ] as never).open;
    expect(a.loginRisk).toBe(true);
    expect(initialChoice(a)).toEqual([]);
    // Met een certificaat gaat TLS afdwingen mee aan, en dan is rd=https://… geen probleem.
    expect(b.loginRisk).toBe(false);
    expect(initialChoice(b)).toEqual(["ssl_forced", "block_exploits"]);
  });
});
