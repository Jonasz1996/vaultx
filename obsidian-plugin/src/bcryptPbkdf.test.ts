import { describe, expect, it } from "vitest";
import { bcryptPbkdf } from "./bcryptPbkdf";

const hex = (b: Uint8Array) => Buffer.from(b).toString("hex");
const bytes = (h: string) => new Uint8Array(Buffer.from(h, "hex"));
const text = (s: string) => new TextEncoder().encode(s);

describe("bcrypt_pbkdf", () => {
  it("geeft de testvector van OpenBSD", () => {
    expect(hex(bcryptPbkdf(text("password"), text("salt"), 32, 4))).toBe(
      "5bbf0cc293587f1c3635555c27796598d47e579071bf427e9d8fbe842aba34d9",
    );
  });

  it("geeft hetzelfde als Python bcrypt.kdf (ook meer dan 32 bytes, zoals sleutel + IV)", () => {
    expect(hex(bcryptPbkdf(text("password"), bytes("00"), 16, 4))).toBe("c12b566235eee04c212598970a579a67");
    expect(hex(bcryptPbkdf(bytes("00"), text("salt"), 16, 4))).toBe("6051be18c2f4f82cbf0efee5471b4bb9");
    expect(hex(bcryptPbkdf(text("correct horse battery staple"), bytes("000102030405060708090a0b0c0d0e0f"), 48, 16))).toBe(
      "800e37c007983f658e60a0bb3d6d9da43b1adf37371d89ce9a5506d6ed3efcf91f79d8b9d7617ea8f98bf45c362a3153",
    );
    expect(hex(bcryptPbkdf(text("wachtzin"), text("0123456789abcdef"), 88, 2))).toBe(
      "c7b27206bb48f636ed00b3bae646257e8f0d050633b42a973b715e2cd0f44c9064c8656390ee04b81c9a4e9de42ba8e1" +
        "52b4701ce660f5c882519a04a2149a61b3595d50b2060950bc961deaf6ccac884d4278e52cf75de0",
    );
  });

  it("weigert onzin", () => {
    expect(() => bcryptPbkdf(text(""), text("salt"), 32, 4)).toThrow(RangeError);
    expect(() => bcryptPbkdf(text("a"), text("salt"), 32, 0)).toThrow(RangeError);
    expect(() => bcryptPbkdf(text("a"), text("salt"), 1025, 1)).toThrow(RangeError);
  });
});
