import { describe, expect, it } from "vitest";
import { compareVersions, isCli } from "./ObsidianDialog";

describe("compareVersions", () => {
  it("vergelijkt versies van VaultX Sync", () => {
    expect(compareVersions("0.1.0", "0.2.0")).toBe(-1);
    expect(compareVersions("0.10.0", "0.9.1")).toBe(1);
    expect(compareVersions("1.0.0", "1.0.0")).toBe(0);
    expect(compareVersions("1.0.0-beta", "1.0.0")).toBe(-1);
    expect(compareVersions("1.0.0", "1.0.0-beta")).toBe(1);
    expect(compareVersions("0.0.0-obsidian-a", "0.0.0-obsidian-b")).toBe(-1);
  });

  it("herkent het commando vaultx-notes aan -cli", () => {
    expect(isCli("0.2.1-cli")).toBe(true);
    expect(isCli("0.2.1")).toBe(false);
  });
});
