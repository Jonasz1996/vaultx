// Elke vaste sleutel in een aanroep t("…") moet in het Engels én in het Nederlands bestaan. Anders toont
// de webinterface de ruwe sleutel (bv. "systemStatus.checks.fix" als knoptekst) en merkt geen enkele
// andere test het op: translate() geeft bij een ontbrekende sleutel de sleutel zelf terug.
// Opzoeken zoals core.ts: eerst de naamruimte (eerste deel van de sleutel), dan het hoofdbestand, en per
// niveau eerst een vlakke sleutel met punten (actions."vault.item.create").
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

type Messages = { [key: string]: string | Messages };

const src = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const locales = resolve(src, "i18n/locales");

function load(code: string): { core: Messages; namespaces: Record<string, Messages> } {
  const core = JSON.parse(readFileSync(join(locales, `${code}.json`), "utf8")) as Messages;
  const namespaces: Record<string, Messages> = {};
  for (const file of readdirSync(join(locales, code))) {
    if (file.endsWith(".json")) {
      namespaces[file.slice(0, -5)] = JSON.parse(readFileSync(join(locales, code, file), "utf8")) as Messages;
    }
  }
  return { core, namespaces };
}

function walk(messages: Messages | undefined, key: string): string | Messages | undefined {
  let node: string | Messages | undefined = messages;
  let rest = key;
  while (node !== undefined && typeof node !== "string") {
    if (Object.hasOwn(node, rest)) return node[rest];
    const dot = rest.indexOf(".");
    if (dot < 0) return undefined;
    node = node[rest.slice(0, dot)];
    rest = rest.slice(dot + 1);
  }
  return undefined;
}

/** Een tekst, of een meervoudsvorm met minstens `other`. */
function usable(value: string | Messages | undefined): boolean {
  return typeof value === "string" || (value !== undefined && typeof value.other === "string");
}

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return path === locales ? [] : sourceFiles(path);
    return /\.tsx?$/.test(name) && !/\.test\.tsx?$/.test(name) ? [path] : [];
  });
}

/** Vaste sleutels uit t("…") en tx("…"), zonder regels die enkel commentaar zijn. */
function usedKeys(): Map<string, string> {
  const keys = new Map<string, string>();
  for (const file of sourceFiles(src)) {
    for (const line of readFileSync(file, "utf8").split("\n")) {
      if (/^\s*(\/\/|\/\*|\*)/.test(line)) continue;
      for (const m of line.matchAll(/\b(?:t|tx)\(\s*["']([A-Za-z][\w-]*(?:\.[\w-]+)+)["']/g)) {
        if (!keys.has(m[1])) keys.set(m[1], relative(src, file));
      }
    }
  }
  return keys;
}

describe("sleutels in t(…)", () => {
  const keys = usedKeys();

  it("vindt de sleutels in de bronbestanden", () => {
    expect(keys.size).toBeGreaterThan(1000);
    expect(keys.get("systemStatus.checksCard.fix")).toBe("pages/Systeem.tsx");
  });

  for (const code of ["en", "nl"]) {
    it(`bestaan allemaal in ${code}`, () => {
      const { core, namespaces } = load(code);
      const missing = [...keys]
        .filter(([key]) => {
          const dot = key.indexOf(".");
          const ns = namespaces[key.slice(0, dot)];
          const found = ns ? walk(ns, key.slice(dot + 1)) : undefined;
          return !usable(found !== undefined ? found : walk(core, key));
        })
        .map(([key, file]) => `${key} (${file})`);
      expect(missing).toEqual([]);
    });
  }
});
