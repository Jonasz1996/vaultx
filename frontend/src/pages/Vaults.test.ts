import { describe, expect, it } from "vitest";
import { twoFactorLabel } from "./Vaults";

describe("twoFactorLabel", () => {
  it("beschrijft de methodes", () => {
    expect(twoFactorLabel({ totp: false, security_keys: 0 })).toBeNull();
    expect(twoFactorLabel({ totp: true, security_keys: 0 })).toBe("authenticator-app");
    expect(twoFactorLabel({ totp: true, security_keys: 2 })).toBe("authenticator-app + 2 sleutels");
    expect(twoFactorLabel({ totp: false, security_keys: 1 })).toBe("1 sleutel");
  });
});
