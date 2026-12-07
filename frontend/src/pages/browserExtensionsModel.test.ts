import { describe, expect, it } from "vitest";
import type { VaultDevice } from "../api/types";
import { compareVersions, detectBrowser, installState, invullerDevices } from "./browserExtensionsModel";

describe("browser herkennen", () => {
  it("Firefox, LibreWolf en Zen zijn Firefox; Edge, Chrome en Brave Chromium", () => {
    const ff = "Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0";
    expect(detectBrowser(ff).family).toBe("firefox");
    const edge =
      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36 Edg/143.0.0.0";
    expect(detectBrowser(edge)).toMatchObject({
      family: "chromium",
      name: "Microsoft Edge",
      extensionsPage: "edge://extensions",
    });
    const chrome =
      "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/143.0.0.0 Safari/537.36";
    expect(detectBrowser(chrome)).toMatchObject({ family: "chromium", extensionsPage: "chrome://extensions" });
    const safari =
      "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Safari/605.1.15";
    expect(detectBrowser(safari).family).toBe("anders");
  });
});

describe("versies", () => {
  it("vergelijkt per getal", () => {
    expect(compareVersions("0.4.1", "0.5.0")).toBe(-1);
    expect(compareVersions("0.10.0", "0.9.9")).toBe(1);
    expect(compareVersions("0.5.0", "0.5.0")).toBe(0);
    expect(compareVersions(null, "0.0.1")).toBe(-1);
  });
  it("stand van de extensie in deze browser", () => {
    expect(installState(null, "0.5.0", false)).toBe("onbekend");
    expect(installState(null, "0.5.0", true)).toBe("niet-gevonden");
    expect(installState("0.4.1", "0.5.0", true)).toBe("update");
    expect(installState("0.5.0", "0.5.0", true)).toBe("actueel");
    expect(installState("0.6.0", "0.5.0", true)).toBe("nieuwer");
  });
});

describe("apparaten met VaultX Invuller", () => {
  const base = { type: 2, type_name: "Chrome-extensie", created_at: "2026-12-01T00:00:00Z", revoked_at: null };
  const devices: VaultDevice[] = [
    {
      ...base,
      id: "a",
      name: "Edge thuis",
      last_seen_at: "2026-12-06T10:00:00Z",
      client_name: "vaultx-invuller",
      client_version: "0.4.9",
    },
    {
      ...base,
      id: "b",
      name: "Zen",
      last_seen_at: "2026-12-07T10:00:00Z",
      client_name: "vaultx-invuller",
      client_version: "0.5.0",
    },
    {
      ...base,
      id: "c",
      name: "Bitwarden",
      last_seen_at: "2026-12-07T11:00:00Z",
      client_name: "browser",
      client_version: "2026.9.1",
    },
    {
      ...base,
      id: "d",
      name: "Oud",
      last_seen_at: "2026-12-05T10:00:00Z",
      client_name: "vaultx-invuller",
      client_version: "0.5.0",
      revoked_at: "2026-12-06T00:00:00Z",
    },
  ];
  it("enkel de Invuller, niet ingetrokken, nieuwste eerst, met update-vlag", () => {
    const rows = invullerDevices(devices, "0.5.0");
    expect(rows.map((r) => [r.id, r.update])).toEqual([
      ["b", false],
      ["a", true],
    ]);
  });
});
