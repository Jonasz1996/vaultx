// Losse downloads met hun sha256 (client-apps 14/12, punt 3): vaultx-ssh-agent, VaultX Sync en
// vaultx-notes lezen versie.json die de build naast de bestanden zet (scripts/release-info.mjs); de
// Invuller heeft zijn eigen versie.json (extension/build.mjs). Zo kijk je na of wat je downloadde,
// is wat deze VaultX aanbiedt.
import { useQuery } from "@tanstack/react-query";
import { t as tx, useT } from "../i18n";

export interface ReleaseFile {
  sha256: string;
  size: number;
}

/** versie.json naast een download. */
export interface ReleaseInfo {
  name: string;
  version: string;
  files: Record<string, ReleaseFile>;
}

/** versie.json uit een map (bv. /ssh); een fout als de server ze niet heeft (dan geeft hij index.html). */
export function useRelease(dir: string, enabled = true) {
  return useQuery({
    queryKey: ["release", dir],
    queryFn: async () => {
      const r = await fetch(`${dir}/versie.json`, { cache: "no-cache" });
      const type = r.headers.get("content-type") ?? "";
      if (!r.ok || !type.includes("json")) throw new Error(tx("ui.downloads.notBuilt"));
      return (await r.json()) as ReleaseInfo;
    },
    enabled,
    retry: false,
    staleTime: 300_000,
  });
}

/** De bestanden uit versie.json die er zijn, in deze volgorde. */
export function releaseFiles(release: ReleaseInfo | undefined, names: string[]): { file: string; sha256: string }[] {
  return names.flatMap((file) => {
    const sha256 = release?.files?.[file]?.sha256;
    return sha256 ? [{ file, sha256 }] : [];
  });
}

/** De sha256 van elke download, met hoe je ze nakijkt (Linux, macOS, Windows). */
export function Checksums({ entries }: { entries: { file: string; sha256: string }[] }) {
  const t = useT();
  if (!entries.length) return null;
  const first = entries[0].file;
  return (
    <div className="checksums small">
      <ul aria-label={t("common.download.checksums")}>
        {entries.map((e) => (
          <li key={e.file}>
            <span className="muted">SHA-256 {e.file}</span> <code className="mono copyable">{e.sha256}</code>
          </li>
        ))}
      </ul>
      <p className="muted">
        {t("common.download.verify")} <code>sha256sum {first}</code> · macOS <code>shasum -a 256 {first}</code> ·
        Windows <code>Get-FileHash {first}</code>
      </p>
    </div>
  );
}
