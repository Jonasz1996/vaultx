import { describe, expect, it } from "vitest";
import { splitGroup } from "./domainRules";

describe("splitGroup", () => {
  it("splitst op komma's, spaties en puntkomma's", () => {
    expect(splitGroup("example.com, 192.168.1.10")).toEqual(["example.com", "192.168.1.10"]);
    expect(splitGroup("a.example;b.example  c.example")).toEqual(["a.example", "b.example", "c.example"]);
  });

  it("laat lege stukken weg", () => {
    expect(splitGroup(" , ,")).toEqual([]);
    expect(splitGroup("example.com,,")).toEqual(["example.com"]);
  });
});
