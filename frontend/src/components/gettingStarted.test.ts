import { describe, expect, it } from "vitest";
import type { VaultStatus } from "../api/types";
import { gettingStartedSteps } from "./gettingStarted";

const base = {
  enrolled: true,
  server_url: "https://vaultx.example",
  two_factor_enabled: false,
  devices: [],
} as unknown as VaultStatus;

const device = (name: string, revoked = false) => ({
  id: name,
  name,
  type: 2,
  type_name: "Chrome-extensie",
  created_at: "",
  last_seen_at: "",
  revoked_at: revoked ? "2026-12-01" : null,
});

describe("Aan de slag", () => {
  it("telt enkel echte apps, niet de webkluis of afgemelde apparaten", () => {
    // De webkluis heet naar de taal waarin ze werd geopend.
    const s = { ...base, devices: [device("VaultX-webkluis (Chrome)"), device("VaultX web vault (Firefox)"), device("oud", true)] };
    const done = Object.fromEntries(gettingStartedSteps(s, 0).map((x) => [x.id, x.done]));
    expect(done).toEqual({ vault: true, app: false, "2fa": false, emergency: false });
  });

  it("is klaar met een app, 2FA en een vertrouwd persoon", () => {
    const s = { ...base, two_factor_enabled: true, devices: [device("Edge")] };
    expect(gettingStartedSteps(s, 1).every((x) => x.done)).toBe(true);
  });
});
