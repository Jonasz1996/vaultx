// Links > Importeren: een Linkwarden- of VaultX-export (.json), de bladwijzers van je browser (.html) of de
// CSV-export van Raindrop.io of Pocket (backlog 280), met de uitleg voor de import uit de Linkwarden-database.
// Apart geladen (backlog 255).

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { LinkImportResult } from "../api/types";
import { ErrorBox } from "../components/ui";
import { useT } from "../i18n";

export type ImportFormat = "linkwarden" | "bookmarks" | "raindrop" | "pocket";

// Pocket mailde een zip met part_000000.csv, part_000001.csv, ...: die kies je allemaal tegelijk.
const FORMATS: { key: ImportFormat; accept: string; multiple: boolean }[] = [
  { key: "linkwarden", accept: ".json,application/json", multiple: false },
  { key: "bookmarks", accept: ".html,.htm,text/html", multiple: false },
  { key: "raindrop", accept: ".csv,text/csv", multiple: true },
  { key: "pocket", accept: ".csv,text/csv", multiple: true },
];

/** Meerdere bestanden na elkaar: de aantallen opgeteld, de meldingen achter elkaar. */
export function addResults(a: LinkImportResult | null, b: LinkImportResult): LinkImportResult {
  if (!a) return b;
  return {
    collections_created: a.collections_created + b.collections_created,
    links_created: a.links_created + b.links_created,
    links_updated: a.links_updated + b.links_updated,
    tags_created: a.tags_created + b.tags_created,
    archives_added: a.archives_added + b.archives_added,
    highlights_added: (a.highlights_added ?? 0) + (b.highlights_added ?? 0),
    skipped: a.skipped + b.skipped,
    warnings: [...a.warnings, ...b.warnings],
  };
}

export default function ImportForm({ onImported }: { onImported: () => void }) {
  const t = useT();
  const [format, setFormat] = useState<ImportFormat>("linkwarden");
  const [files, setFiles] = useState<File[]>([]);
  const [busy, setBusy] = useState<{ name: string; n: number; total: number } | null>(null);
  const [result, setResult] = useState<LinkImportResult | null>(null);
  const spec = FORMATS.find((f) => f.key === format) ?? FORMATS[0];
  const run = useMutation({
    mutationFn: async () => {
      let sum: LinkImportResult | null = null;
      setResult(null);
      try {
        for (const [i, file] of files.entries()) {
          setBusy({ name: file.name, n: i + 1, total: files.length });
          const data = await file.text();
          try {
            sum = addResults(sum, await api.post<LinkImportResult>("/api/v1/links/import", { format, data }));
          } catch (e) {
            // Wat al binnen is, blijft staan; zeg welk bestand niet lukte.
            if (files.length > 1) throw new Error(`${file.name}: ${e instanceof Error ? e.message : String(e)}`);
            throw e;
          } finally {
            setResult(sum);
          }
        }
      } finally {
        setBusy(null);
      }
      return sum;
    },
    onSettled: onImported,
  });
  const choose = (next: ImportFormat) => {
    setFormat(next);
    setFiles([]);
  };
  return (
    <div className="stack">
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault();
          if (files.length) run.mutate();
        }}
      >
        <div className="seg">
          {FORMATS.map((f) => (
            <label className="check" key={f.key}>
              <input type="radio" checked={format === f.key} onChange={() => choose(f.key)} />{" "}
              {t(`links.import.formats.${f.key}`)}
            </label>
          ))}
        </div>
        <p className="muted small">{t(`links.import.help.${format}`)}</p>
        <label className="field">
          <span>{t(spec.multiple ? "links.import.files" : "links.import.file")}</span>
          <input
            key={format}
            type="file"
            accept={spec.accept}
            multiple={spec.multiple}
            disabled={run.isPending}
            onChange={(e) => setFiles(Array.from(e.target.files ?? []))}
          />
        </label>
        <ErrorBox error={run.error} />
        <div className="form-actions">
          <button className="btn btn-primary" disabled={!files.length || run.isPending}>
            {busy && busy.total > 1
              ? t("links.import.busyFile", { name: busy.name, n: busy.n, total: busy.total })
              : run.isPending
                ? t("links.import.busy")
                : t("links.import.submit")}
          </button>
        </div>
      </form>
      {result && <ImportSummary res={result} />}
      <details>
        <summary>{t("links.import.db.summary")}</summary>
        <p className="small">{t("links.import.db.intro")}</p>
        <pre className="wide-pre">{`set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend
export PGPASSWORD='${t("links.import.db.password")}'
/opt/vaultx/venv/bin/python -m app.cli import-linkwarden \\
  --dsn postgresql://linkwarden@HOST:5432/linkwarden \\
  --to ${t("links.import.db.login")} --files ${t("links.import.db.folder")}`}</pre>
        <p className="small muted">
          <code>--list-users</code> {t("links.import.db.listUsers")} <code>--dry-run</code> {t("links.import.db.dryRun")}{" "}
          {t("links.import.db.again")}
        </p>
      </details>
    </div>
  );
}

function ImportSummary({ res }: { res: LinkImportResult }) {
  const t = useT();
  const parts = [
    t("links.import.created", {
      collections: t("links.import.collections", { count: res.collections_created }),
      links: t("links.import.links", { count: res.links_created }),
    }),
  ];
  if (res.links_updated) parts.push(t("links.import.updated", { count: res.links_updated }));
  parts.push(t("links.import.tags", { count: res.tags_created }));
  if (res.highlights_added) parts.push(t("links.import.highlights", { count: res.highlights_added }));
  if (res.skipped) parts.push(t("links.import.skipped", { count: res.skipped }));
  return (
    <div className="good-box">
      {parts.join(", ")}. {t("links.import.again")}
      {res.warnings.length > 0 && (
        <ul className="small">
          {res.warnings.map((w, i) => (
            <li key={i}>{w}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
