// Links > Importeren: een Linkwarden- of VaultX-export (.json) of de bladwijzers van je browser (.html),
// met de uitleg voor de import uit de Linkwarden-database. Apart geladen (backlog 255).

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { LinkImportResult } from "../api/types";
import { ErrorBox } from "../components/ui";

export default function ImportForm({ onImported }: { onImported: () => void }) {
  const [format, setFormat] = useState<"linkwarden" | "bookmarks">("linkwarden");
  const [file, setFile] = useState<File | null>(null);
  const run = useMutation({
    mutationFn: async () => {
      const data = await file!.text();
      return api.post<LinkImportResult>("/api/v1/links/import", { format, data });
    },
    onSuccess: onImported,
  });
  const res = run.data;
  return (
    <div className="stack">
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault();
          if (file) run.mutate();
        }}
      >
        <div className="seg">
          <label className="check">
            <input type="radio" checked={format === "linkwarden"} onChange={() => setFormat("linkwarden")} />{" "}
            Linkwarden-export (.json)
          </label>
          <label className="check">
            <input type="radio" checked={format === "bookmarks"} onChange={() => setFormat("bookmarks")} />{" "}
            Browserbladwijzers (.html)
          </label>
        </div>
        <p className="muted small">
          {format === "linkwarden"
            ? "In Linkwarden: Instellingen > Data > Export Data. Collecties (met nesting), links, tags en vastgepinde links komen mee; gearchiveerde bestanden zitten niet in die export. Ook een VaultX-export werkt hier, met de markeringen erbij."
            : "In Edge: Favorieten > ... > Favorieten exporteren. Chrome en Firefox hebben dezelfde export. Mappen worden subcollecties van \"Geïmporteerde bladwijzers\"."}
        </p>
        <input
          type="file"
          accept={format === "linkwarden" ? ".json,application/json" : ".html,.htm,text/html"}
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
        <ErrorBox error={run.error} />
        <div className="form-actions">
          <button className="btn btn-primary" disabled={!file || run.isPending}>
            {run.isPending ? "Bezig met importeren…" : "Importeren"}
          </button>
        </div>
      </form>
      {res && (
        <div className="good-box">
          {res.collections_created} collecties en {res.links_created} links aangemaakt
          {res.links_updated ? `, ${res.links_updated} bestaande links aangevuld` : ""}, {res.tags_created} nieuwe
          tags{res.highlights_added ? `, ${res.highlights_added} markeringen` : ""}
          {res.skipped ? `, ${res.skipped} overgeslagen` : ""}. Opnieuw importeren maakt geen dubbels.
          {res.warnings.length > 0 && (
            <ul className="small">
              {res.warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      <details>
        <summary>Draait Linkwarden niet meer? Importeer rechtstreeks uit de database</summary>
        <p className="small">
          Op de VaultX-server, als root. Dit neemt ook je markeringen mee, en de screenshots, pdf's en leesbare versies
          als je de map met Linkwarden-bestanden (STORAGE_FOLDER, standaard <code>data</code>) meegeeft. De
          Linkwarden-database wordt enkel gelezen.
        </p>
        <pre className="wide-pre">{`set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend
export PGPASSWORD='wachtwoord-van-linkwarden-db'
/opt/vaultx/venv/bin/python -m app.cli import-linkwarden \\
  --dsn postgresql://linkwarden@HOST:5432/linkwarden \\
  --to jouw-vaultx-login --files /pad/naar/linkwarden/data`}</pre>
        <p className="small muted">
          Met <code>--list-users</code> zie je de Linkwarden-gebruikers, met <code>--dry-run</code> enkel wat er gelezen
          wordt. Opnieuw uitvoeren vult aan zonder dubbels. Zie docs/links.md.
        </p>
      </details>
    </div>
  );
}
