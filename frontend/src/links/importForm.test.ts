import { describe, expect, it } from "vitest";
import type { LinkImportResult } from "../api/types";
import { addResults } from "./importForm";

const res = (links: number, warnings: string[] = []): LinkImportResult => ({
  collections_created: links ? 1 : 0,
  links_created: links,
  links_updated: 0,
  tags_created: 2,
  archives_added: 0,
  skipped: 1,
  warnings,
});

describe("importeren uit meerdere bestanden (backlog 280)", () => {
  it("telt de delen van een Pocket-export op", () => {
    expect(addResults(null, res(3))).toEqual(res(3));
    const sum = addResults(res(3, ["a"]), { ...res(0, ["b"]), highlights_added: 4 });
    expect(sum).toMatchObject({ collections_created: 1, links_created: 3, tags_created: 4, skipped: 2 });
    expect(sum.highlights_added).toBe(4);
    expect(sum.warnings).toEqual(["a", "b"]);
  });
});
