import { describe, expect, it } from "vitest";
import { cardExpiry, expiryMarks, parseExpiry } from "./expiry";
import { emptyItem, type ItemView } from "./items";

function item(id: string, extra: Partial<ItemView> = {}, type: 1 | 3 = 1): ItemView {
  return { ...emptyItem(type), id, ...extra };
}

const field = (name: string, value: string) => ({ name, value, type: 0, linkedId: null });

describe("verloopoverzicht in de kluis", () => {
  it("leest een datum uit vx:verloopt", () => {
    expect(parseExpiry("2027-03-31")).toBe("2027-03-31");
    expect(parseExpiry(" 31/03/2027 ")).toBe("2027-03-31");
    expect(parseExpiry("1-4-2027")).toBe("2027-04-01");
    expect(parseExpiry("31.03.27")).toBe("2027-03-31");
    expect(parseExpiry("02/2028")).toBe("2028-02-29"); // einde van de maand, schrikkeljaar
    expect(parseExpiry("2027-02")).toBe("2027-02-28");
    for (const bad of ["", "morgen", "31/02/2027", "2027-13-01", "13/2027", "12345"]) expect(parseExpiry(bad)).toBeNull();
  });

  it("neemt het einde van de vervalmaand van een kaart", () => {
    expect(cardExpiry("4", "2027")).toBe("2027-04-30");
    expect(cardExpiry("12", "28")).toBe("2028-12-31");
    expect(cardExpiry("", "2027")).toBeNull();
    expect(cardExpiry("13", "2027")).toBeNull();
    expect(cardExpiry("5", "")).toBeNull();
  });

  it("geeft per item enkel id, datum en bron, de vroegste, niet uit de prullenbak", () => {
    const card = item("c", {}, 3);
    card.card = { ...card.card, expMonth: "6", expYear: "2027" };
    card.fields = [field("vx:verloopt", "2027-01-15")];
    const marks = expiryMarks([
      item("b", { fields: [field("VX:Verloopt", "31/12/2026"), field("notitie", "2020-01-01")] }),
      card,
      item("d", { fields: [field("vx:verloopt", "2026-01-01")], deletedDate: "2026-11-01" }),
      item("e", { fields: [field("vx:verloopt", "ooit")] }),
      item("a"),
    ]);
    expect(marks).toEqual([
      { cipher_id: "b", expires_on: "2026-12-31", source: "veld" },
      { cipher_id: "c", expires_on: "2027-01-15", source: "veld" },
    ]);
    expect(JSON.stringify(marks)).not.toContain("notitie");
  });
});
