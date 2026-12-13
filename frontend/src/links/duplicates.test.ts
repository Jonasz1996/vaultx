import { describe, expect, it } from "vitest";
import type { LinkDuplicateGroup, LinkItem, LinkMergeResult } from "../api/types";
import { t } from "../i18n";
import { matchingGroups, mergeSummary } from "./duplicates";

const link = (id: string, url: string, name = ""): LinkItem => ({ id, url, name }) as LinkItem;

const groups: LinkDuplicateGroup[] = [
  { key: "example.com/artikel", keep: "a", links: [link("a", "https://example.com/artikel"), link("b", "http://example.com/artikel/", "Proxmox bouwen")] },
  { key: "example.org/x", keep: "c", links: [link("c", "https://example.org/x"), link("d", "https://www.example.org/x")] },
];

describe("Links > Dubbels (backlog 248)", () => {
  it("filtert groepen op adres, titel en opgeschoond adres; elk woord moet ergens staan", () => {
    expect(matchingGroups(groups, "")).toHaveLength(2);
    expect(matchingGroups(groups, "proxmox").map((g) => g.key)).toEqual(["example.com/artikel"]);
    expect(matchingGroups(groups, "EXAMPLE.ORG").map((g) => g.key)).toEqual(["example.org/x"]);
    expect(matchingGroups(groups, "proxmox example.org")).toEqual([]);
  });

  it("vat samenvoegen samen in één zin, met wat er nog over is", () => {
    const r = { kept: null, groups: 1, removed: 2, tags_added: 1, highlights_moved: 0, archives_moved: 3, remaining: 0 };
    expect(mergeSummary(r as LinkMergeResult, t)).toBe("Merged: 2 links deleted, 1 tag added, 3 copies moved.");
    expect(mergeSummary({ ...r, removed: 1, tags_added: 0, archives_moved: 0, remaining: 4 }, t)).toBe(
      "Merged: 1 link deleted. 4 groups left.",
    );
  });
});
