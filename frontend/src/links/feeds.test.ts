import { describe, expect, it } from "vitest";
import type { LinkFeed } from "../api/types";
import { feedStatus } from "./feeds";

const base: LinkFeed = {
  id: "f1",
  collection_id: "c1",
  url: "https://example.com/feed.xml",
  name: "Voorbeeld",
  last_checked_at: null,
  last_ok_at: null,
  last_error: null,
  fail_count: 0,
  last_added: 0,
  added_total: 0,
  created_at: "2026-12-08T10:00:00Z",
  next_check_at: null,
};

describe("feedStatus", () => {
  it("zegt wat de laatste keer opleverde", () => {
    const now = new Date().toISOString();
    expect(feedStatus({ ...base, last_checked_at: now, last_ok_at: now, last_added: 1, added_total: 6 })).toMatch(
      /^Opgehaald .*: 1 nieuwe link, 6 in totaal\.$/,
    );
    expect(feedStatus({ ...base, last_ok_at: now, last_added: 3, added_total: 3 })).toContain("3 nieuwe links");
  });

  it("zegt waarom het mislukte en wanneer het opnieuw probeert", () => {
    const status = feedStatus({
      ...base,
      last_checked_at: new Date().toISOString(),
      last_error: "de server antwoordde HTTP 500",
      next_check_at: "2026-12-08T12:00:00Z",
    });
    expect(status).toMatch(/^Mislukt .*: de server antwoordde HTTP 500\. Volgende poging: .+\.$/);
  });

  it("nog niet opgehaald", () => {
    expect(feedStatus(base)).toBe("Nog niet opgehaald.");
  });
});
