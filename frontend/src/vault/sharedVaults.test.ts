import { describe, expect, it } from "vitest";
import { accessFor, levelOf, type Level } from "./sharedVaults";

describe("rechten per collectie", () => {
  it("een keuze wordt een toegangsregel en terug", () => {
    for (const level of ["read", "hidden", "edit", "manage"] as Level[]) {
      const row = accessFor(level, { team_id: "t1" });
      expect(row?.team_id).toBe("t1");
      expect(row?.user_id).toBeNull();
      expect(levelOf(row!)).toBe(level);
    }
  });

  it("geen toegang geeft geen regel", () => {
    expect(accessFor("none", { user_id: "u1" })).toBeNull();
    expect(levelOf(undefined)).toBe("none");
  });

  it("verborgen wachtwoorden betekent ook alleen lezen", () => {
    expect(accessFor("hidden", { user_id: "u1" })).toMatchObject({ read_only: true, hide_passwords: true });
    expect(accessFor("edit", { user_id: "u1" })).toMatchObject({ read_only: false, hide_passwords: false });
  });
});
