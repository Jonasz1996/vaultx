// Licentiekop bovenaan de losse downloads (Jonas 14/12: GNU AGPL-3.0, ook voor de extensies en de
// clients): VaultX Sync (main.js), vaultx-notes.mjs en vaultx-ssh-agent.mjs zeggen zelf onder welke
// licentie ze vallen en waar de bron en de volledige tekst staan, en welke npm-pakketten mee in het
// bestand zitten, met hun licentie en copyrightregel (MIT vraagt dat die meegaat). De minifier van
// Vite haalt /*! … */-commentaar weg, ook dat van de pakketten zelf; daarom zet vite.config.ts deze
// kop er pas na het minifiëren bij (postBanner). De Invuller krijgt het LICENSE-bestand zelf mee
// (extension/build.mjs).
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { REPO } from "./security-txt.mjs";

// Het laatste node_modules/<pakket>/ in een module-id (ook @scope/naam en geneste node_modules).
const PACKAGE = /^(.*[\\/]node_modules[\\/])((?:@[^\\/]+[\\/])?[^\\/]+)[\\/]/;
const LICENSE_FILES = ["LICENSE", "LICENSE.md", "LICENSE.txt", "LICENCE", "license", "license.md"];

/** De npm-pakketten in een bundel: [{ name, version, license, copyright[] }], gesorteerd op naam. */
export function bundledPackages(moduleIds) {
  const found = new Map();
  for (const id of moduleIds) {
    const m = PACKAGE.exec(id.replace(/^\0/, ""));
    if (!m) continue;
    const name = m[2].replaceAll("\\", "/");
    if (found.has(name)) continue;
    const dir = join(m[1], m[2]);
    const pkg = JSON.parse(readFileSync(join(dir, "package.json"), "utf8"));
    const file = LICENSE_FILES.map((f) => join(dir, f)).find((f) => existsSync(f));
    const copyright = file
      ? readFileSync(file, "utf8")
          .split(/\r?\n/)
          .map((line) => line.trim())
          .filter((line) => /^copyright\b/i.test(line))
      : [];
    found.set(name, { name, version: pkg.version, license: pkg.license ?? "see its package", copyright });
  }
  return [...found.values()].sort((a, b) => a.name.localeCompare(b.name));
}

/** De kop als /*! … *\/-commentaar, zonder regeleinde op het einde (de bundler zet er een). */
export function licenseHeader(title, moduleIds = []) {
  const lines = [
    `${title}: part of VaultX.`,
    "SPDX-License-Identifier: AGPL-3.0-only",
    `Source code and full license text: ${REPO}`,
  ];
  const packages = bundledPackages(moduleIds);
  if (packages.length) {
    lines.push("Includes:");
    for (const p of packages) {
      const copyright = p.copyright.length ? `, ${p.copyright.join("; ")}` : "";
      lines.push(`  ${p.name} ${p.version} (${p.license})${copyright}`);
    }
  }
  return `/*!\n${lines.map((line) => ` * ${line.replaceAll("*/", "* /")}`).join("\n")}\n */`;
}
