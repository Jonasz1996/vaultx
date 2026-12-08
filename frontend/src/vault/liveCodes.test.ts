import { describe, expect, it } from "vitest";
import { parseTotp, totpCode } from "./generate";
import { codeWindow, prettyCode } from "./liveCodes";

describe("verificatiecodes (backlog 188)", () => {
  it("rekent het tijdvak en de resterende seconden uit", () => {
    expect(codeWindow({ period: 30 }, 59_000)).toEqual({ counter: 1, left: 1 });
    expect(codeWindow({ period: 30 }, 60_000)).toEqual({ counter: 2, left: 30 });
    expect(codeWindow({ period: 60 }, 61_500)).toEqual({ counter: 1, left: 59 });
  });

  it("toont codes in twee helften", () => {
    expect(prettyCode("123456")).toBe("123 456");
    expect(prettyCode("12345678")).toBe("1234 5678");
    expect(prettyCode("5CJ2K")).toBe("5CJ2K");
  });

  it("geeft binnen één tijdvak dezelfde code (RFC 6238)", async () => {
    // RFC 6238, bijlage B: SHA-1, 8 cijfers, T = 59 s.
    const p = parseTotp("otpauth://totp/x?secret=GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ&digits=8")!;
    expect(await totpCode(p, 59_000)).toBe("94287082");
    expect(codeWindow(p, 59_000).counter).toBe(codeWindow(p, 31_000).counter);
    expect(await totpCode(p, 31_000)).toBe("94287082");
  });
});
