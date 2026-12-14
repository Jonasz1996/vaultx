import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { bundledPackages, licenseHeader } from "./license-header.mjs";

describe("licentiekop van de losse downloads (AGPL-3.0, ook voor de clients)", () => {
  let dir;
  afterEach(async () => {
    if (dir) await rm(dir, { recursive: true, force: true });
  });

  async function fakePackage(root, name, pkg, license) {
    const pkgDir = join(root, "node_modules", name);
    await mkdir(join(pkgDir, "dist"), { recursive: true });
    await writeFile(join(pkgDir, "package.json"), JSON.stringify({ name, ...pkg }));
    if (license) await writeFile(join(pkgDir, "LICENSE"), license);
    return join(pkgDir, "dist", "index.js");
  }

  it("zegt de licentie en waar de bron staat, zonder pakketten", () => {
    const header = licenseHeader("vaultx-notes");
    expect(header.startsWith("/*!\n")).toBe(true);
    expect(header.endsWith("\n */")).toBe(true);
    expect(header).toContain(" * vaultx-notes: part of VaultX.");
    expect(header).toContain(" * SPDX-License-Identifier: AGPL-3.0-only");
    expect(header).toContain(" * Source code and full license text: https://github.com/jbogaert-labs/vaultx");
    expect(header).not.toContain("Includes:");
  });

  it("noemt elk meegebundeld npm-pakket één keer, met licentie en copyrightregel", async () => {
    dir = await mkdtemp(join(tmpdir(), "vx-license-"));
    const hash = await fakePackage(dir, "hash-wasm", { version: "4.13.0", license: "MIT" }, "MIT License\n\nCopyright (c) 2020 Dani Biró\n\nPermission is hereby granted…\n");
    const scoped = await fakePackage(dir, "@scope/tool", { version: "1.2.3", license: "ISC" }, "ISC License\n\n  Copyright (c) 2024 Iemand */ anders\n");
    const bare = await fakePackage(dir, "zonder-licentie", { version: "0.1.0" });
    const ids = ["\0rolldown/runtime.js", "/repo/frontend/src/vault/crypto.ts", hash, hash.replace("index.js", "other.js"), bare, scoped];
    expect(bundledPackages(ids).map((p) => p.name)).toEqual(["@scope/tool", "hash-wasm", "zonder-licentie"]);
    const header = licenseHeader("VaultX Sync for Obsidian", ids);
    expect(header).toContain(" * Includes:\n");
    expect(header).toContain(" *   hash-wasm 4.13.0 (MIT), Copyright (c) 2020 Dani Biró\n");
    // Een */ in een copyrightregel sluit het commentaar niet af.
    expect(header).toContain(" *   @scope/tool 1.2.3 (ISC), Copyright (c) 2024 Iemand * / anders\n");
    expect(header).toContain(" *   zonder-licentie 0.1.0 (see its package)\n");
    expect(header.indexOf("*/")).toBe(header.length - 2);
  });
});
