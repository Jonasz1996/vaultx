import { describe, expect, it } from "vitest";
import { weakKdf } from "./kdfStrength";

describe("weakKdf", () => {
  it("PBKDF2 onder 600.000 iteraties is zwak", () => {
    expect(weakKdf({ kdf: 0, kdf_iterations: 100_000, kdf_memory: null })).toBe("pbkdf2");
    expect(weakKdf({ kdf: 0, kdf_iterations: 600_000, kdf_memory: null })).toBeNull();
    expect(weakKdf({ kdf: 0, kdf_iterations: 2_000_000, kdf_memory: null })).toBeNull();
  });

  it("Argon2id onder 64 MiB is zwak", () => {
    expect(weakKdf({ kdf: 1, kdf_iterations: 2, kdf_memory: 16 })).toBe("argon2");
    expect(weakKdf({ kdf: 1, kdf_iterations: 3, kdf_memory: 64 })).toBeNull();
    expect(weakKdf({ kdf: 1, kdf_iterations: 3, kdf_memory: null })).toBe("argon2");
  });

  it("zonder kluis: niets", () => {
    expect(weakKdf({ kdf: null, kdf_iterations: null, kdf_memory: null })).toBeNull();
  });
});
