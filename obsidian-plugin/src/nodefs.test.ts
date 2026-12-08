/// <reference types="node" />
import { mkdtemp, mkdir, readFile, readdir, stat, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { emptyState } from "./engine";
import { NodeFs, configPath, forgetConfig, loadConfig, lockFolder, newConfig, saveConfig } from "./nodefs";

const temp = () => mkdtemp(join(tmpdir(), "vaultx-notes-"));

describe("NodeFs (vaultx-notes)", () => {
  it("lijst bestanden met / als scheiding, zonder verborgen mappen of links naar buiten", async () => {
    const root = await temp();
    await mkdir(join(root, "Map/Sub"), { recursive: true });
    await mkdir(join(root, ".git"));
    await mkdir(join(root, ".obsidian"));
    await writeFile(join(root, "A.md"), "a");
    await writeFile(join(root, "Map/Sub/B.md"), "b");
    await writeFile(join(root, ".git/HEAD"), "ref");
    await writeFile(join(root, ".obsidian/app.json"), "{}");
    const outside = await temp();
    await writeFile(join(outside, "geheim.md"), "niet van deze kluis");
    await symlink(outside, join(root, "link"));
    expect((await new NodeFs(root).list()).sort()).toEqual(["A.md", "Map/Sub/B.md"]);
    expect((await new NodeFs(root, true).list()).sort()).toEqual([".obsidian/app.json", "A.md", "Map/Sub/B.md"]);
  });

  it("weigert paden buiten de map", async () => {
    const fs = new NodeFs(await temp());
    for (const bad of ["../x.md", "a/../../x.md", "/etc/passwd", "a//b.md", "", "./a.md", "a\0b.md"]) {
      await expect(fs.writeText(bad, "x"), bad).rejects.toThrow(/pad/i);
    }
  });

  it("schrijft via een tijdelijk bestand en verwijdert naar .trash", async () => {
    const root = await temp();
    const fs = new NodeFs(root);
    await fs.writeText("Map/Nieuw.md", "hallo");
    expect(await readFile(join(root, "Map/Nieuw.md"), "utf8")).toBe("hallo");
    expect((await readdir(join(root, "Map"))).filter((n) => n.includes("vaultx-tmp"))).toEqual([]);
    await fs.remove("Map/Nieuw.md");
    await fs.writeText("Map/Nieuw.md", "tweede");
    await fs.remove("Map/Nieuw.md");
    expect(await readFile(join(root, ".trash/Map/Nieuw.md"), "utf8")).toBe("hallo");
    expect(await readFile(join(root, ".trash/Map/Nieuw 2.md"), "utf8")).toBe("tweede");
    expect(await fs.list()).toEqual([]);
    await fs.writeBytes("a.bin", new Uint8Array([1, 2, 3]));
    await fs.rename("a.bin", "Diep/b.bin");
    expect([...(await fs.readBytes("Diep/b.bin"))]).toEqual([1, 2, 3]);
  });
});

describe("wat vaultx-notes per map onthoudt", () => {
  it("enkel voor jou leesbaar, zonder wachtwoord of tokens buiten het onthoud-token", async () => {
    const home = await temp();
    const cfg = {
      ...newConfig("/kluis"),
      server: "https://vaultx.example",
      email: "jij@example.com",
      rememberToken: "onthoud",
      state: emptyState(),
      // Wat er per ongeluk bij zou komen, mag niet op schijf.
      ...({ password: "geheim", accessToken: "a", refreshToken: "r" } as object),
    };
    await saveConfig(cfg, home);
    const file = configPath("/kluis", home);
    expect((await stat(file)).mode & 0o777).toBe(0o600);
    const raw = JSON.parse(await readFile(file, "utf8")) as Record<string, unknown>;
    expect(Object.keys(raw).sort()).toEqual(["deviceId", "email", "folder", "rememberToken", "server", "state", "syncConfig"]);
    expect((await loadConfig("/kluis", home))?.server).toBe("https://vaultx.example");
    expect(await loadConfig("/andere", home)).toBeNull();
    expect(await forgetConfig("/kluis", home)).toBe(true);
    expect(await loadConfig("/kluis", home)).toBeNull();
  });

  it("één sync tegelijk per map", async () => {
    const home = await temp();
    const release = await lockFolder("/kluis", home);
    await expect(lockFolder("/kluis", home)).rejects.toThrow(/loopt al/);
    await release();
    // Achtergebleven lock van een proces dat niet meer bestaat: overnemen.
    await writeFile(`${configPath("/kluis", home)}.lock`, "999999999");
    const again = await lockFolder("/kluis", home);
    await again();
  });
});
