import { beforeEach, describe, expect, it } from "vitest";
import { recentStore } from "./recent";

describe("recentStore (backlog 144)", () => {
  beforeEach(() => localStorage.clear());

  it("houdt per sleutel de nieuwste eerst bij, zonder dubbels en met een maximum", () => {
    const configs = recentStore("vaultx.configs.recent", 3);
    const notes = recentStore("vaultx.notes.recent", 3);
    configs.push("a");
    configs.push("b");
    configs.push("a");
    expect(configs.load()).toEqual(["a", "b"]);
    for (const id of ["c", "d", "e"]) configs.push(id);
    expect(configs.load()).toEqual(["e", "d", "c"]);
    expect(notes.load()).toEqual([]);
  });

  it("negeert rommel in localStorage", () => {
    localStorage.setItem("vaultx.configs.recent", '{"geen":"lijst"}');
    expect(recentStore("vaultx.configs.recent").load()).toEqual([]);
    localStorage.setItem("vaultx.configs.recent", '["a", 3, null, "b"]');
    expect(recentStore("vaultx.configs.recent").load()).toEqual(["a", "b"]);
  });
});
