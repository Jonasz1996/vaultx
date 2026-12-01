import { describe, expect, it } from "vitest";
import { statusLabel, type EmergencyRow } from "./emergency";

const row: EmergencyRow = {
  id: "1",
  user_id: "2",
  name: "Bob",
  email: "bob@example.com",
  wait_days: 7,
  status: "confirmed",
  requested_at: null,
  auto_approve_at: null,
  approved_at: null,
  last_viewed_at: null,
  key_valid: true,
  created_at: "2026-12-01T00:00:00Z",
};

describe("noodtoegang: status", () => {
  it("toont wachttijd, aanvraag en toegang", () => {
    expect(statusLabel(row, "granted").text).toBe("klaar, wachttijd 7 dagen");
    expect(statusLabel({ ...row, wait_days: 1 }, "granted").text).toBe("klaar, wachttijd 1 dag");
    expect(statusLabel({ ...row, status: "requested", auto_approve_at: "2026-12-08T00:00:00Z" }, "granted").tone).toBe("warn");
    expect(statusLabel({ ...row, status: "approved" }, "granted")).toEqual({ text: "heeft toegang", tone: "bad" });
  });

  it("vraagt opnieuw bevestigen na een nieuw sleutelpaar", () => {
    expect(statusLabel({ ...row, key_valid: false }, "granted").text).toBe("opnieuw bevestigen");
    expect(statusLabel({ ...row, key_valid: false }, "trusted").text).toBe("wacht op nieuwe bevestiging");
  });
});
