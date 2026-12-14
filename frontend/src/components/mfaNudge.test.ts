import { describe, expect, it } from "vitest";
import { needsMfaNudge } from "./mfaNudge";

describe("vraag om MFA voor beheerders (Jonas 14/12)", () => {
  const admin = { is_admin: true, has_password: true, login_second_factor: false };

  it("een beheerder met een wachtwoord en zonder tweede stap krijgt de vraag", () => {
    expect(needsMfaNudge(admin)).toBe(true);
  });

  it("niet met een tweede stap, zonder wachtwoord (enkel Authentik) of als gewone gebruiker", () => {
    expect(needsMfaNudge({ ...admin, login_second_factor: true })).toBe(false);
    expect(needsMfaNudge({ ...admin, has_password: false })).toBe(false);
    expect(needsMfaNudge({ ...admin, is_admin: false })).toBe(false);
    expect(needsMfaNudge(undefined)).toBe(false);
  });

  it("een oudere server zonder het veld: geen vraag", () => {
    expect(needsMfaNudge({ is_admin: true, has_password: true })).toBe(false);
  });
});
