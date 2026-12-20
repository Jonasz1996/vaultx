import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { SyncResult } from "../api/types";
import { syncSummary, zeroHostsHint } from "./NpmConnections";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const base = {
  connection_id: "c",
  npm_version: "2.12.3",
  hosts_new: 0,
  hosts_updated: 0,
  hosts_removed: 0,
  applications_created: 0,
  applications_updated: 0,
} as unknown as SyncResult;

describe("syncSummary", () => {
  it("vat het uitlezen samen", () => {
    const text = syncSummary({ ...base, hosts_total: 3, hosts_new: 1 });
    expect(text).toContain("3 hosts gelezen (1 nieuw");
    expect(text).not.toContain(zeroHostsHint());
  });
  it("wijst bij 0 hosts op de rechten van het NPM-account", () => {
    expect(syncSummary({ ...base, hosts_total: 0 })).toContain("Proxy Hosts: Alle items, Bekijken");
  });
});
