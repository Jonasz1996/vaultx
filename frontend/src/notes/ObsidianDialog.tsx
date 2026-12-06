// Notities > ⋯ > Obsidian: de plugin VaultX Sync downloaden uit VaultX zelf (gebouwd samen met de
// webinterface, zie vite.config.ts) en de stappen om hem in een Obsidian-kluis te zetten.

import { useQuery } from "@tanstack/react-query";
import { Modal } from "../components/ui";

const BASE = "/obsidian/vaultx-sync";

interface Manifest {
  version: string;
  minAppVersion?: string;
}

export function ObsidianDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const manifest = useQuery({
    queryKey: ["obsidian-manifest"],
    queryFn: async () => {
      const r = await fetch(`${BASE}/manifest.json`, { cache: "no-cache" });
      const type = r.headers.get("content-type") ?? "";
      // Zonder gebouwde plugin geeft de server de webinterface (index.html) terug.
      if (!r.ok || !type.includes("json")) throw new Error("niet gebouwd");
      return (await r.json()) as Manifest;
    },
    enabled: open,
    retry: false,
    staleTime: 300_000,
  });
  return (
    <Modal title="Obsidian: VaultX Sync" open={open} onClose={onClose}>
      <p>
        Gebruik Obsidian als editor met al zijn plugins; VaultX Sync houdt een Obsidian-kluis end-to-end versleuteld
        gelijk met deze notities.
      </p>
      {manifest.isError ? (
        <p className="small">
          Deze server heeft de plugin niet mee gebouwd. Bouw hem zelf met{" "}
          <code>cd obsidian-plugin &amp;&amp; npm ci &amp;&amp; npm run build</code>.
        </p>
      ) : (
        <p className="row">
          <span>Downloaden:</span>
          <a className="btn btn-primary" href={`${BASE}/main.js`} download="main.js">
            main.js
          </a>
          <a className="btn" href={`${BASE}/manifest.json`} download="manifest.json">
            manifest.json
          </a>
          {manifest.data && <span className="muted small">versie {manifest.data.version}</span>}
        </p>
      )}
      <ol className="small">
        <li>
          Zet beide bestanden in <code>&lt;je kluis&gt;/.obsidian/plugins/vaultx-sync/</code>.
        </li>
        <li>Obsidian &gt; Instellingen &gt; Community-plugins &gt; VaultX Sync aanzetten.</li>
        <li>
          Instellingen van VaultX Sync: server <code>{window.location.origin}</code> en je e-mailadres.
        </li>
        <li>Ontgrendelen met je master password (en je authenticator-code als je kluis die vraagt).</li>
      </ol>
      <p className="muted small">
        Meer uitleg: <code>docs/obsidian.md</code>. Een nieuwe versie installeer je door de twee bestanden te vervangen.
      </p>
    </Modal>
  );
}
