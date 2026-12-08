import { describe, expect, it } from "vitest";
import { closure, lazyIn } from "./bundle-budget.mjs";

// Een kleine build: index (React), Notities met marked statisch en Mermaid via import().
const chunks = [
  { file: "index.js", imports: ["react.js"], dynamicImports: ["Notes.js"], packages: ["@tanstack/react-query"] },
  { file: "react.js", imports: [], dynamicImports: [], packages: ["react", "react-dom"] },
  { file: "Notes.js", imports: ["index.js", "marked.js"], dynamicImports: ["mermaid.js"], packages: [] },
  { file: "marked.js", imports: [], dynamicImports: [], packages: ["marked"] },
  { file: "mermaid.js", imports: ["fcose.js"], dynamicImports: [], packages: ["mermaid", "@mermaid-js/parser"] },
  { file: "fcose.js", imports: [], dynamicImports: [], packages: ["cytoscape-fcose", "cytoscape"] },
  { file: "katex.js", imports: [], dynamicImports: [], packages: ["katex"] },
];
const byFile = () => new Map(chunks.map((c) => [c.file, structuredClone(c)]));

describe("bundelgrens (backlog 172)", () => {
  it("volgt enkel statische imports", () => {
    const map = byFile();
    expect([...closure(map, "index.js")].sort()).toEqual(["index.js", "react.js"]);
    expect([...closure(map, "Notes.js")].sort()).toEqual(["Notes.js", "index.js", "marked.js", "react.js"]);
    expect(lazyIn(map, closure(map, "Notes.js"))).toEqual([]);
  });

  it("ziet Mermaid, Cytoscape en KaTeX die statisch meekomen", () => {
    const map = byFile();
    map.get("Notes.js").imports.push("mermaid.js", "katex.js");
    expect(lazyIn(map, closure(map, "Notes.js"))).toEqual([
      ["Mermaid", ["mermaid", "@mermaid-js/parser"]],
      ["KaTeX", ["katex"]],
      ["Cytoscape", ["cytoscape-fcose", "cytoscape"]],
    ]);
    // Ook in de eerste download zelf (bv. gebundeld in index).
    map.get("index.js").packages.push("highlight.js");
    expect(lazyIn(map, closure(map, "index.js"))).toEqual([["highlight.js", ["highlight.js"]]]);
  });
});
