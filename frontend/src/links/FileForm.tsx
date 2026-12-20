// Link toevoegen > Bestand (backlog 253, plugin links-bestanden): een pdf of afbeelding opladen en bewaren
// als link zonder adres. Apart geladen (import()), zodat Links er niet groter van wordt.
import { useEffect, useState, type FormEvent } from "react";
import type { LinkCollection, LinkItem } from "../api/types";
import { ErrorBox } from "../components/ui";
import { formatSize } from "../format";
import { t as tx, useT } from "../i18n";
import { ACCEPT, MAX_FILE_BYTES, acceptedType, titleFrom, uploadFile } from "./fileUpload";

export default function FileForm({
  tree,
  defaultCollection,
  initialFile,
  onDone,
}: {
  tree: { col: LinkCollection; depth: number }[];
  defaultCollection: string | null;
  /** Een bestand dat op Links gesleept werd. */
  initialFile?: File | null;
  onDone: (link: LinkItem) => void;
}) {
  const t = useT();
  const [file, setFile] = useState<File | null>(initialFile ?? null);
  const [name, setName] = useState(initialFile ? titleFrom(initialFile.name) : "");
  const [description, setDescription] = useState("");
  const [collection, setCollection] = useState(defaultCollection ?? "");
  const [tagText, setTagText] = useState("");
  const [pinned, setPinned] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<unknown>(null);
  // De upload die loopt; afbreken of de dialoog sluiten stopt hem (en haalt de stukken weg).
  const [running, setRunning] = useState<AbortController | null>(null);
  useEffect(() => {
    if (!running) return;
    return () => running.abort();
  }, [running]);

  const max = `${MAX_FILE_BYTES / 1024 / 1024} MB`;
  const problem = !file
    ? null
    : file.size > MAX_FILE_BYTES
      ? t("links.file.tooBig", { max })
      : !acceptedType(file.type)
        ? t("links.file.wrongType")
        : null;

  const choose = (next: File | null) => {
    setError(null);
    // Een titel die je zelf typte, blijft; anders volgt ze de naam van het bestand.
    if (!name || (file && name === titleFrom(file.name))) setName(next ? titleFrom(next.name) : "");
    setFile(next);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!file || problem || running) return;
    const controller = new AbortController();
    setRunning(controller);
    setError(null);
    setProgress(0);
    try {
      const link = await uploadFile(
        file,
        file.name,
        {
          name,
          description,
          collection_id: collection || null,
          tags: tagText
            .split(",")
            .map((x) => x.trim())
            .filter(Boolean),
          pinned,
        },
        { progress: setProgress, signal: controller.signal },
      );
      onDone(link);
    } catch (err) {
      if (!controller.signal.aborted) {
        const tooLarge = err instanceof Error && "code" in err && err.code === "proxy_too_large";
        setError(tooLarge ? new Error(t("links.file.proxyTooLarge")) : err);
      }
      setProgress(null);
    } finally {
      setRunning((current) => (current === controller ? null : current));
    }
  };

  const percent = progress === null ? 0 : Math.round(progress * 100);
  return (
    <form className="form" onSubmit={(e) => void submit(e)}>
      <label className="field">
        <span>{t("links.file.choose", { max })}</span>
        <input
          type="file"
          accept={ACCEPT}
          disabled={!!running}
          onChange={(e) => choose(e.target.files?.[0] ?? null)}
          required={!file}
        />
      </label>
      {file && (
        <p className="muted small">
          {file.name} · {formatSize(file.size)}
        </p>
      )}
      {problem && (
        <div className="error-box" role="alert">
          {problem}
        </div>
      )}
      <label className="field">
        <span>{t("links.file.title")}</span>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder={t("links.file.titleHint")} />
      </label>
      <label className="field">
        <span>{t("links.file.description")}</span>
        <textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} />
      </label>
      <label className="field">
        <span>{t("links.file.collection")}</span>
        <select value={collection} onChange={(e) => setCollection(e.target.value)}>
          <option value="">{t("links.file.noCollection")}</option>
          {tree.map(({ col, depth }) => (
            <option key={col.id} value={col.id}>
              {"  ".repeat(depth) + col.name}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>{t("links.file.tags")}</span>
        <input value={tagText} onChange={(e) => setTagText(e.target.value)} placeholder={tx("ui.fileForm.tagsExample")} />
      </label>
      <label className="check">
        <input type="checkbox" checked={pinned} onChange={(e) => setPinned(e.target.checked)} />{" "}
        {t("links.file.pin")}
      </label>
      {progress !== null && (
        <div className="stack">
          <progress className="file-progress" max={100} value={percent} aria-label={t("links.file.progressLabel")} />
          <p className="muted small" role="status">
            {progress < 1 ? t("links.file.progress", { percent }) : t("links.file.saving")}
          </p>
        </div>
      )}
      <ErrorBox error={error} />
      <div className="form-actions">
        {running && (
          <button type="button" className="btn" onClick={() => setRunning(null)}>
            {t("links.file.cancel")}
          </button>
        )}
        <button className="btn btn-primary" disabled={!file || !!problem || !!running}>
          {t("links.file.save")}
        </button>
      </div>
    </form>
  );
}
