import { describe, expect, it } from "vitest";
import { twoFactorLabel, unlockLabel } from "./Vaults";

describe("twoFactorLabel", () => {
  it("beschrijft de methodes", () => {
    expect(twoFactorLabel({ totp: false, security_keys: 0 })).toBeNull();
    expect(twoFactorLabel({ totp: true, security_keys: 0 })).toBe("authenticator-app");
    expect(twoFactorLabel({ totp: true, security_keys: 2 })).toBe("authenticator-app + 2 sleutels");
    expect(twoFactorLabel({ totp: false, security_keys: 1 })).toBe("1 sleutel");
  });
});

describe("unlockLabel", () => {
  it("telt passkeys om te ontgrendelen, zonder namen", () => {
    expect(unlockLabel(0)).toBeNull();
    expect(unlockLabel(1)).toBe("1 passkey om te ontgrendelen");
    expect(unlockLabel(3)).toBe("3 passkeys om te ontgrendelen");
  });
});
