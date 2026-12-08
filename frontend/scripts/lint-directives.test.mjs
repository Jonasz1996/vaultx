// @vitest-environment node
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

// Backlog 186: `npm run lint` faalt op elke waarschuwing (--max-warnings 0). Een bewuste uitzondering
// mag, maar enkel voor één regel code, met de naam van de lintregel en een reden na ` -- `.
const SRC = fileURLToPath(new URL("../src", import.meta.url));
const DIRECTIVE = /(?:eslint|oxlint)-(?:disable|enable)[\w-]*[^\n]*/g;

function* sources(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) yield* sources(path);
    else if (/\.(ts|tsx|js|jsx)$/.test(entry.name)) yield path;
  }
}

/** Wat er mis is met één uitzondering, of null. */
export function problem(directive) {
  const [head, ...rest] = directive.split(" -- ");
  const [kind, ...rules] = head.trim().split(/\s+/);
  if (!/-disable-(next-)?line$/.test(kind)) return "geldt voor meer dan één regel";
  if (rules.length === 0) return "noemt geen lintregel";
  if (rest.join(" -- ").replace(/\*\/\s*$/, "").trim().length < 10) return "zegt niet waarom (` -- reden`)";
  return null;
}

describe("lint-uitzonderingen (backlog 186)", () => {
  it("herkent wat niet mag", () => {
    expect(problem("eslint-disable-next-line react-hooks/exhaustive-deps -- eenmalig bij het laden")).toBeNull();
    expect(problem("eslint-disable-line react-hooks/exhaustive-deps -- enkel bij het sluiten */")).toBeNull();
    expect(problem("eslint-disable-next-line react-hooks/exhaustive-deps")).toMatch(/waarom/);
    expect(problem("eslint-disable-next-line react-hooks/exhaustive-deps -- ok")).toMatch(/waarom/);
    expect(problem("eslint-disable-next-line -- een reden zonder regel")).toMatch(/lintregel/);
    expect(problem("eslint-disable react-hooks/exhaustive-deps -- het hele bestand")).toMatch(/meer dan één/);
    expect(problem("oxlint-disable -- alles uit")).toMatch(/meer dan één/);
  });

  it("elke uitzondering in src geldt voor één regel, noemt de lintregel en zegt waarom", () => {
    const found = [];
    const bad = [];
    for (const path of sources(SRC)) {
      readFileSync(path, "utf8")
        .split("\n")
        .forEach((line, i) => {
          for (const [directive] of line.matchAll(DIRECTIVE)) {
            found.push(directive);
            const why = problem(directive);
            if (why) bad.push(`${relative(SRC, path)}:${i + 1}: ${why}`);
          }
        });
    }
    expect(bad).toEqual([]);
    expect(found.length).toBeGreaterThan(0);
  });
});
