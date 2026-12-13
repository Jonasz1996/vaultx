import { describe, expect, it } from "vitest";
import type { CollabCollection } from "../api/types";
import { SHARED_PREFIX, sharedIdOf, sharedTree } from "./sharedSide";

const col = (id: string, name: string, parent_id: string | null = null): CollabCollection => ({
  id,
  parent_id,
  name,
  description: "",
  color: "#0ea5e9",
  role: "view",
  owner: "Alex",
  owner_id: "u1",
  link_count: 0,
  member_id: null,
});

describe("gedeelde collecties (backlog 260)", () => {
  it("herkent ?c=gedeeld:<id>", () => {
    expect(sharedIdOf(`${SHARED_PREFIX}abc`)).toBe("abc");
    expect(sharedIdOf("abc")).toBeNull();
    expect(sharedIdOf("leeslijst")).toBeNull();
  });

  it("zet een collectie onder haar gedeelde ouder, de rest bovenaan op naam", () => {
    const tree = sharedTree([col("d", "Docs", "h"), col("h", "Homelab"), col("w", "Werk", "niet-gedeeld"), col("a", "Archief", "h")]);
    expect(tree.map(({ col, depth }) => `${depth}:${col.name}`)).toEqual(["0:Homelab", "1:Archief", "1:Docs", "0:Werk"]);
  });
});
