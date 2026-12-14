import { createHash } from "node:crypto";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, describe, expect, it } from "vitest";
import { writeReleaseInfo } from "./release-info.mjs";

describe("versie.json bij de downloads (client-apps 14/12, punt 3)", () => {
  let dir;
  afterEach(async () => {
    if (dir) await rm(dir, { recursive: true, force: true });
  });

  it("zet per bestand de sha256 en de grootte, zoals sha256sum ze geeft", async () => {
    dir = await mkdtemp(join(tmpdir(), "vx-release-"));
    await writeFile(join(dir, "vaultx-ssh-agent.mjs"), "#!/usr/bin/env node\nconsole.log(1);\n");
    await writeFile(join(dir, "leeg.txt"), "");
    const info = await writeReleaseInfo(dir, "vaultx-ssh-agent", "0.2.0", ["vaultx-ssh-agent.mjs", "leeg.txt"]);
    const written = JSON.parse(await readFile(join(dir, "versie.json"), "utf8"));
    expect(written).toEqual(info);
    expect(info.name).toBe("vaultx-ssh-agent");
    expect(info.version).toBe("0.2.0");
    const agent = await readFile(join(dir, "vaultx-ssh-agent.mjs"));
    expect(info.files["vaultx-ssh-agent.mjs"]).toEqual({
      sha256: createHash("sha256").update(agent).digest("hex"),
      size: agent.length,
    });
    // sha256 van een leeg bestand (bekende waarde).
    expect(info.files["leeg.txt"].sha256).toBe("e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855");
  });

  it("faalt als een bestand ontbreekt (dan klopt de build niet)", async () => {
    dir = await mkdtemp(join(tmpdir(), "vx-release-"));
    await expect(writeReleaseInfo(dir, "x", "1.0.0", ["weg.mjs"])).rejects.toThrow(/ENOENT/);
  });
});
