// De Obsidian-plugin, vaultx-notes en de SSH-agent (../obsidian-plugin) importeren bestanden uit de
// webinterface (vault/crypto.ts, vault/items.ts, vault/sshkeys.ts) en worden ook met esbuild gebouwd:
// zonder Vite en zonder React. Wat ze (rechtstreeks of verder) importeren, mag dus enkel i18n/core.ts
// gebruiken, niet i18n/index.ts (import.meta.glob en React), en niets uit React. Anders faalt de bouw
// van de plugin en komen alle taalbestanden in de SSH-agent terecht.
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { dirname, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const src = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const plugin = resolve(src, "../../obsidian-plugin/src");

const specifiers = (file: string) =>
  [...readFileSync(file, "utf8").matchAll(/\b(?:from|import)\s+"([^"]+)"/g)].map((m) => m[1]);

function resolveImport(from: string, spec: string): string | null {
  if (!spec.startsWith(".")) return null;
  const base = resolve(dirname(from), spec);
  return [base, `${base}.ts`, `${base}.tsx`, `${base}/index.ts`].find((f) => existsSync(f) && !f.endsWith("/")) ?? null;
}

/** De bestanden uit de webinterface die de plugin bundelt, met alles wat die op hun beurt importeren. */
function sharedFiles(): Set<string> {
  const todo = readdirSync(plugin)
    .filter((f) => f.endsWith(".ts") && !f.endsWith(".test.ts"))
    .flatMap((f) => specifiers(resolve(plugin, f)).map((s) => resolveImport(resolve(plugin, f), s)))
    .filter((f): f is string => f !== null && f.startsWith(src));
  const seen = new Set<string>();
  while (todo.length) {
    const file = todo.pop() as string;
    if (seen.has(file)) continue;
    seen.add(file);
    if (!/\.tsx?$/.test(file)) continue;
    for (const s of specifiers(file)) {
      const next = resolveImport(file, s);
      if (next) todo.push(next);
    }
  }
  return seen;
}

describe("bestanden die de Obsidian-plugin en de SSH-agent delen", () => {
  const files = sharedFiles();

  it("vindt de gedeelde bestanden", () => {
    const names = [...files].map((f) => relative(src, f));
    expect(names).toEqual(expect.arrayContaining(["vault/crypto.ts", "vault/items.ts", "i18n/core.ts"]));
  });

  it("gebruiken geen React, geen i18n/index.ts en geen import.meta.glob", () => {
    const wrong = [...files].flatMap((file) => {
      const name = relative(src, file);
      const text = readFileSync(file, "utf8");
      return [
        ...specifiers(file)
          .filter((s) => /^react(-dom)?(\/|$)/.test(s) || resolveImport(file, s) === resolve(src, "i18n/index.ts"))
          .map((s) => `${name} importeert ${s}`),
        ...(/import\.meta\.glob\s*[<(]/.test(text) ? [`${name} gebruikt import.meta.glob`] : []),
      ];
    });
    expect(wrong).toEqual([]);
  });
});
