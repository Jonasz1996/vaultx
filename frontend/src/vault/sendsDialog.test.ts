import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { isOpen, sendStatus } from "./sendsDialog";
import { loadAll, setLocale } from "../i18n";

const now = new Date("2026-12-08T12:00:00Z");
const base = {
  accessCount: 0,
  maxAccessCount: null as number | null,
  disabled: false,
  expirationDate: null as string | null,
  deletionDate: "2026-12-09T12:00:00Z",
};

// Deze tests controleren de Nederlandse teksten; vitest draait standaard in het Engels.
beforeAll(async () => {
  await loadAll();
  setLocale("nl");
});
afterAll(() => setLocale("en"));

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

  it("status in de taal van de gebruiker", () => {
    setLocale("en");
    try {
      expect(sendStatus({ ...base, accessCount: 1 }, now)).toBe("opened once");
      expect(sendStatus({ ...base, accessCount: 2 }, now)).toBe("opened 2 times");
      expect(sendStatus({ ...base, maxAccessCount: 3, accessCount: 1 }, now)).toBe("opened 1 of 3 times");
      expect(sendStatus({ ...base, disabled: true }, now)).toBe("disabled");
    } finally {
      setLocale("nl");
    }
  });
});
