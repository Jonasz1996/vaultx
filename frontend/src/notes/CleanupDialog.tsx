// Bijlagen > Opruimen…: de bijlagen die geen enkele notitie noemt (notes/unused.ts), aanvinken en in
// één keer verwijderen. Alles gebeurt in de browser: de server ziet geen namen, enkel welke bijlagen
// weg moeten (één DELETE per bijlage, zoals Verwijderen in de lijst, met een regel in de auditlog).

import { useMemo, useState } from "react";
import { useT } from "../i18n";
import { formatSize, type NoteFile } from "./files";
import type { Note } from "./model";
import { cleanupKind, isMedia, unusedFiles } from "./unused";

type Phase = "pick" | "confirm" | "busy" | "done";

/** Laadt apart (lazy in panels.tsx): enkel wie Opruimen… opent, haalt dit en notes/unused.ts op. */
export default function CleanupBody({
  files,
  notes,
  unreadable,
  onRemove,
  onClose,
}: {
  files: NoteFile[];
  notes: Note[];
  unreadable: number;
  onRemove: (f: NoteFile) => Promise<void>;
  onClose: () => void;
}) {
  const t = useT();
  const found = useMemo(
    () => (unreadable ? [] : unusedFiles(files, notes).sort((a, b) => a.name.localeCompare(b.name, "nl"))),
    [files, notes, unreadable],
  );
  // Afbeeldingen, geluid en video staan aangevinkt; een pdf of document bewaar je soms los.
  const [checked, setChecked] = useState(() => new Set(found.filter((f) => isMedia(cleanupKind(f.name))).map((f) => f.id)));
  const [phase, setPhase] = useState<Phase>("pick");
  const [progress, setProgress] = useState({ done: 0, total: 0, bytes: 0 });
  const [error, setError] = useState("");

  const chosen = found.filter((f) => checked.has(f.id));
  const chosenSize = formatSize(chosen.reduce((sum, f) => sum + f.size, 0));
  const toggle = (id: string) =>
    setChecked((prev) => {
      const next = new Set(prev);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const remove = async () => {
    const list = chosen;
    setPhase("busy");
    let done = 0;
    let bytes = 0;
    setProgress({ done, total: list.length, bytes });
    for (const f of list) {
      try {
        await onRemove(f);
      } catch (e) {
        setError(t("notes.cleanup.error", { done, total: list.length, error: e instanceof Error ? e.message : String(e) }));
        break;
      }
      done += 1;
      bytes += f.size;
      setProgress({ done, total: list.length, bytes });
    }
    setPhase("done");
  };

  const close = (
    <button type="button" className="btn" onClick={onClose}>
      {t("common.close")}
    </button>
  );

  if (unreadable > 0) {
    return (
      <>
        <p className="warn-box">{t("notes.cleanup.unreadable", { count: unreadable })}</p>
        <div className="row end">{close}</div>
      </>
    );
  }
  if (phase === "done") {
    return (
      <>
        {progress.done > 0 && (
          <p role="status">{t("notes.cleanup.done", { count: progress.done, size: formatSize(progress.bytes) })}</p>
        )}
        {error && <p className="error-box">{error}</p>}
        <div className="row end">{close}</div>
      </>
    );
  }
  if (!found.length) {
    return (
      <>
        <p>{t("notes.cleanup.none")}</p>
        <div className="row end">{close}</div>
      </>
    );
  }

  const picking = phase === "pick";
  return (
    <>
      <p className="muted small">{t("notes.cleanup.intro")}</p>
      <div className="row wrap">
        <button type="button" className="btn btn-ghost small" disabled={!picking} onClick={() => setChecked(new Set(found.map((f) => f.id)))}>
          {t("notes.cleanup.all")}
        </button>
        <button type="button" className="btn btn-ghost small" disabled={!picking} onClick={() => setChecked(new Set())}>
          {t("notes.cleanup.nothing")}
        </button>
      </div>
      <ul className="cleanup-list">
        {found.map((f) => {
          const kind = cleanupKind(f.name);
          return (
            <li key={f.id}>
              <label className="check">
                <input type="checkbox" checked={checked.has(f.id)} disabled={!picking} onChange={() => toggle(f.id)} />
                <span className="cleanup-name" title={f.name}>
                  {f.name}
                </span>
                <span className="muted small">
                  {kind ? t(`notes.cleanup.kinds.${kind}`) : ""} · {formatSize(f.size)}
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      {phase === "confirm" ? (
        <div className="cleanup-foot">
          <p className="warn-box" role="alert">
            {t("notes.cleanup.confirm", { count: chosen.length, size: chosenSize })}
          </p>
          <div className="row end">
            <button type="button" className="btn" onClick={() => setPhase("pick")}>
              {t("common.cancel")}
            </button>
            <button type="button" className="btn btn-danger" onClick={() => void remove()}>
              {t("notes.cleanup.confirmYes", { count: chosen.length })}
            </button>
          </div>
        </div>
      ) : phase === "busy" ? (
        <p className="cleanup-foot" role="status">
          {t("notes.cleanup.progress", { done: progress.done, total: progress.total })}
        </p>
      ) : (
        <div className="cleanup-foot row end">
          <span className="muted small">{t("notes.cleanup.selected", { count: chosen.length, size: chosenSize })}</span>
          <button type="button" className="btn" onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button type="button" className="btn btn-danger" disabled={!chosen.length} onClick={() => setPhase("confirm")}>
            {t("notes.cleanup.delete")}
          </button>
        </div>
      )}
    </>
  );
}
