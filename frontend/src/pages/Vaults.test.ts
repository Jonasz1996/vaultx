import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { setLocale } from "../i18n";
import { twoFactorLabel, unlockLabel } from "./Vaults";

describe("twoFactorLabel", () => {
  it("describes the methods", () => {
    expect(twoFactorLabel({ totp: false, security_keys: 0 })).toBeNull();
    expect(twoFactorLabel({ totp: true, security_keys: 0 })).toBe("authenticator app");
    expect(twoFactorLabel({ totp: true, security_keys: 2 })).toBe("authenticator app + 2 keys");
    expect(twoFactorLabel({ totp: false, security_keys: 1 })).toBe("1 key");
  });
});

describe("unlockLabel", () => {
  it("counts passkeys to unlock, without names", () => {
    expect(unlockLabel(0)).toBeNull();
    expect(unlockLabel(1)).toBe("1 passkey to unlock");
    expect(unlockLabel(3)).toBe("3 passkeys to unlock");
  });
});

describe("in het Nederlands", () => {
  beforeAll(() => setLocale("nl"));
  afterAll(() => setLocale("en"));

  it("beschrijft de methodes en telt passkeys", () => {
    expect(twoFactorLabel({ totp: true, security_keys: 0 })).toBe("authenticator-app");
    expect(twoFactorLabel({ totp: true, security_keys: 2 })).toBe("authenticator-app + 2 sleutels");
    expect(twoFactorLabel({ totp: false, security_keys: 1 })).toBe("1 sleutel");
    expect(unlockLabel(1)).toBe("1 passkey om te ontgrendelen");
    expect(unlockLabel(3)).toBe("3 passkeys om te ontgrendelen");
  });
});
