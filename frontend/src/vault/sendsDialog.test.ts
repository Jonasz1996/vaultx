import { describe, expect, it } from "vitest";
import { isOpen, sendStatus } from "./sendsDialog";

const now = new Date("2026-12-08T12:00:00Z");
const base = {
  accessCount: 0,
  maxAccessCount: null as number | null,
  disabled: false,
  expirationDate: null as string | null,
  deletionDate: "2026-12-09T12:00:00Z",
};

describe("overzicht van links", () => {
  it("open of niet meer open, zoals de server beslist", () => {
    expect(isOpen(base, now)).toBe(true);
    expect(isOpen({ ...base, maxAccessCount: 1, accessCount: 1 }, now)).toBe(false);
    expect(isOpen({ ...base, disabled: true }, now)).toBe(false);
    expect(isOpen({ ...base, expirationDate: "2026-12-08T11:00:00Z" }, now)).toBe(false);
    expect(isOpen({ ...base, deletionDate: "2026-12-08T11:59:00Z" }, now)).toBe(false);
    expect(isOpen({ ...base, maxAccessCount: 1, once: true, contentGone: true }, now)).toBe(false);
  });

  it("status in woorden", () => {
    expect(sendStatus(base, now)).toBe("0 keer geopend");
    expect(sendStatus({ ...base, maxAccessCount: 3, accessCount: 1 }, now)).toBe("1 van 3 keer geopend");
    expect(sendStatus({ ...base, maxAccessCount: 1, once: true }, now)).toBe("nog niet geopend");
    expect(sendStatus({ ...base, maxAccessCount: 1, accessCount: 1, once: true, contentGone: true }, now)).toBe(
      "geopend, inhoud gewist",
    );
    expect(sendStatus({ ...base, maxAccessCount: 2, accessCount: 2 }, now)).toBe("opgebruikt");
    expect(sendStatus({ ...base, expirationDate: "2026-12-08T11:00:00Z" }, now)).toBe("verlopen");
    expect(sendStatus({ ...base, disabled: true }, now)).toBe("uitgezet");
  });
});
