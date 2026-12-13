import { describe, expect, it } from "vitest";
import type { LinkItem } from "../api/types";
import { thumbKind } from "./cards";

const link = (...kinds: string[]) => ({ archives: kinds.map((kind) => ({ kind })) }) as unknown as Pick<LinkItem, "archives">;

describe("thumbKind (backlog 252)", () => {
  it("het voorbeeld, anders de screenshot, anders niets", () => {
    expect(thumbKind(link("readable", "screenshot", "preview"))).toBe("preview");
    expect(thumbKind(link("pdf", "screenshot"))).toBe("screenshot");
    expect(thumbKind(link("readable", "page"))).toBe(null);
    expect(thumbKind(link())).toBe(null);
  });
});
