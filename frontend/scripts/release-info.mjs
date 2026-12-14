// versie.json naast elke losse download (client-apps 14/12, punt 3): de versie en per bestand de
// sha256 en de grootte. De webinterface toont ze bij de downloadknop (nakijken met sha256sum), en
// de commando's vaultx-notes en vaultx-ssh-agent lezen ze om een nieuwere versie te melden
// (obsidian-plugin/src/updatecheck.ts). De Invuller heeft zijn eigen versie.json (extension/build.mjs).
import { createHash } from "node:crypto";
import { readFile, writeFile } from "node:fs/promises";
import { join } from "node:path";

/** De inhoud van versie.json voor de bestanden in dir. */
export async function releaseInfo(dir, name, version, files) {
  const out = { name, version, files: {} };
  for (const file of files) {
    const data = await readFile(join(dir, file));
    out.files[file] = { sha256: createHash("sha256").update(data).digest("hex"), size: data.length };
  }
  return out;
}

/** versie.json schrijven in dir; geeft de inhoud terug. */
export async function writeReleaseInfo(dir, name, version, files) {
  const info = await releaseInfo(dir, name, version, files);
  await writeFile(join(dir, "versie.json"), `${JSON.stringify(info, null, 2)}\n`);
  return info;
}
