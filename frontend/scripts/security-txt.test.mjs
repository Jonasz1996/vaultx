import { describe, expect, it } from "vitest";
import { securityTxt } from "./security-txt.mjs";

// RFC 9116: Contact en Expires zijn verplicht (elk één keer voor Expires), Expires in de toekomst
// en liefst minder dan een jaar verder; velden "Naam: waarde", commentaar met #.
describe("security.txt (security-bundel 13/12)", () => {
  const now = new Date("2026-12-13T16:30:00Z");
  const text = securityTxt(now);
  const fields = text
    .split("\n")
    .filter((l) => l && !l.startsWith("#"))
    .map((l) => /^([A-Za-z-]+): (.+)$/.exec(l));

  it("heeft enkel geldige velden, met Contact, Policy en één Expires", () => {
    expect(fields.every(Boolean)).toBe(true);
    const names = fields.map((m) => m[1]);
    expect(names.filter((n) => n === "Expires")).toHaveLength(1);
    expect(names).toContain("Contact");
    expect(names).toContain("Policy");
    for (const m of fields.filter((f) => ["Contact", "Policy"].includes(f[1]))) expect(m[2]).toMatch(/^https:\/\//);
  });

  it("verloopt net binnen het jaar, om middernacht UTC", () => {
    const expires = new Date(fields.find((m) => m[1] === "Expires")[2]);
    expect(expires.toISOString()).toBe("2027-12-12T00:00:00.000Z");
    const days = (expires.getTime() - now.getTime()) / 86_400_000;
    expect(days).toBeGreaterThan(300);
    expect(days).toBeLessThan(365);
  });

  it("eindigt op een nieuwe regel", () => {
    expect(text.endsWith("\n")).toBe(true);
  });
});
