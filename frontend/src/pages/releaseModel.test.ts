import { describe, expect, it } from "vitest";
import { setLocale } from "../i18n";
import { countsText, inlineMarkdown, releaseHeadline, type ReleaseOverview } from "./releaseModel";

const overview = (counts: ReleaseOverview["counts"]): ReleaseOverview => ({
  since: "2026-12-08T10:00:00Z",
  unseen: true,
  latest_id: 2,
  releases: [],
  counts,
});

describe("nieuw in deze versie (backlog 183)", () => {
  it("vat samen wat er nieuw is", () => {
    expect(releaseHeadline(overview({ prs: 3, doen: 1, weten: 1, migrations: 1 }))).toBe(
      "VaultX was updated: 3 PRs new, of which 1 needs something on update, 1 migration (runs automatically).",
    );
    expect(releaseHeadline(overview({ prs: 1, doen: 0, weten: 0, migrations: 0 }))).toBe(
      "VaultX was updated: 1 PR new.",
    );
    expect(releaseHeadline(overview({ prs: 4, doen: 2, weten: 0, migrations: 2 }))).toBe(
      "VaultX was updated: 4 PRs new, of which 2 need something on update, 2 migrations (run automatically).",
    );
    expect(releaseHeadline(overview({ prs: 0, doen: 0, weten: 0, migrations: 0 }))).toBe(
      "Nothing new since the previous version.",
    );
    // Ook voor de plugin updates (backlog 184): "Erbij: …".
    expect(countsText({ prs: 2, doen: 0, weten: 2, migrations: 0 })).toBe("2 PRs new");
    setLocale("nl");
    expect(releaseHeadline(overview({ prs: 4, doen: 2, weten: 0, migrations: 2 }))).toBe(
      "VaultX is bijgewerkt: 4 PR's nieuw, waarvan 2 iets vragen bij de update, 2 migraties (draaien vanzelf).",
    );
    setLocale("en");
  });

  it("kent net genoeg markdown, nooit HTML", () => {
    expect(inlineMarkdown("Zet in *Integraties* de `VAULTX_X` op **2**.")).toEqual([
      { kind: "text", text: "Zet in " },
      { kind: "em", text: "Integraties" },
      { kind: "text", text: " de " },
      { kind: "code", text: "VAULTX_X" },
      { kind: "text", text: " op " },
      { kind: "strong", text: "2" },
      { kind: "text", text: "." },
    ]);
    expect(inlineMarkdown("niets (zie [docs](docs/x.md))")).toEqual([{ kind: "text", text: "niets (zie docs)" }]);
    expect(inlineMarkdown("<img src=x onerror=alert(1)>")).toEqual([
      { kind: "text", text: "<img src=x onerror=alert(1)>" },
    ]);
    expect(inlineMarkdown("2 * 3 * 4")).toEqual([{ kind: "text", text: "2 * 3 * 4" }]);
  });
});
