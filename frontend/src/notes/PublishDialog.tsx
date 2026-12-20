// Notities > Publiceren (backlog 263, plugin notities-publiceren): een notitie als alleen-lezen pagina via
// een geheime link, zoals Obsidian Publish. De browser maakt de leesbare versie (publish.ts) en zet ze op
// de server; de notitie zelf blijft versleuteld. De link zie je één keer: VaultX bewaart enkel een hash.
// Apart geladen: Notities zelf wordt er niet groter van.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { NotePublication, NotePublicationCreated } from "../api/types";
import { ErrorBox, Loading, Modal } from "../components/ui";
import { formatDate, formatSize } from "../format";
import { t as tx, useT } from "../i18n";
import { MAX_BYTES, preparePublish, PUBLISH_DAYS, type Prepared } from "./publish";

const PUBS = "/api/v1/me/notes/publications";
const KEY = ["notes", "publications"];

type Translate = ReturnType<typeof useT>;

function usePublications() {
  // Telkens vers: hoe vaak een pagina geopend werd, verandert buiten VaultX.
  return useQuery({ queryKey: KEY, queryFn: () => api.get<NotePublication[]>(PUBS), staleTime: 0 });
}

function stateLine(p: NotePublication, t: Translate): string {
  const opens = t("notes.publish.opens", { count: p.open_count });
  const base = t("notes.publish.state", { created: formatDate(p.created_at), updated: formatDate(p.updated_at), opens });
  return `${base} · ${p.expired ? t("notes.publish.expired", { date: formatDate(p.expires_at) }) : t("notes.publish.expires", { date: formatDate(p.expires_at) })}`;
}

function SecretLink({ url, t }: { url: string; t: Translate }) {
  const field = useRef<HTMLInputElement>(null);
  const [copied, setCopied] = useState<"ja" | "zelf" | null>(null);
  useEffect(() => {
    field.current?.focus();
    field.current?.select();
  }, [url]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(url);
      setCopied("ja");
    } catch {
      // Geen klembord (bv. http op het LAN): de link selecteren, dan kopieert Ctrl+C hem.
      field.current?.select();
      setCopied("zelf");
    }
  };
  return (
    <div className="info-box stack">
      <strong>{t("notes.publish.link")}</strong>
      <div className="share-url">
        <input ref={field} readOnly aria-label={t("notes.publish.link")} value={url} onFocus={(e) => e.currentTarget.select()} />
        <button className="btn" type="button" onClick={() => void copy()}>
          {copied === "ja" ? t("notes.publish.copied") : t("notes.publish.copy")}
        </button>
        <a className="btn" href={url} target="_blank" rel="noopener noreferrer">
          {t("notes.publish.open")}
        </a>
      </div>
      <span className="small" role="status">
        {copied === "zelf" ? t("notes.publish.copySelf") : t("notes.publish.once")}
      </span>
    </div>
  );
}

function Notes({ prepared, t }: { prepared: Prepared; t: Translate }) {
  const lines = (
    [
      ["loading", prepared.loading],
      ["embeds", prepared.embeds],
      ["secrets", prepared.secrets],
      ["files", prepared.files],
      ["dropped", prepared.dropped],
    ] as const
  ).filter(([, n]) => n > 0);
  return (
    <ul className="small publish-notes">
      {lines.map(([key, n]) => (
        <li key={key} className={key === "loading" ? "warn" : undefined}>
          {t(`notes.publish.${key}`, { count: n })}
        </li>
      ))}
      <li className="muted">{t("notes.publish.always")}</li>
      <li className={prepared.bytes > MAX_BYTES ? "warn" : "muted"}>
        {prepared.bytes > MAX_BYTES
          ? t("notes.publish.tooLarge")
          : t("notes.publish.size", { size: formatSize(prepared.bytes), max: formatSize(MAX_BYTES) })}
      </li>
    </ul>
  );
}

/** Publiceren, bijwerken, nieuwe link of offline halen voor de open notitie. */
export default function PublishDialog({
  noteId,
  noteTitle,
  html,
  onClose,
}: {
  noteId: string;
  noteTitle: string;
  /** De weergave van de notitie (zoals in Lezen); null zolang er niets te tonen is. */
  html: string | null;
  onClose: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const pubs = usePublications();
  const existing = pubs.data?.find((p) => p.note_id === noteId) ?? null;
  const [title, setTitle] = useState(noteTitle);
  const [days, setDays] = useState(90);
  const [prepared, setPrepared] = useState<Prepared | null>(null);
  const [url, setUrl] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const labels = { secret: t("notes.publish.secretOmitted"), tooBig: t("notes.publish.imageOmitted") };
  const labelKey = `${labels.secret}|${labels.tooBig}`;

  useEffect(() => {
    if (html === null) return;
    let current = true;
    void preparePublish(html, { secret: labelKey.split("|")[0], tooBig: labelKey.split("|")[1] }).then(
      (p) => current && setPrepared(p),
    );
    return () => {
      current = false;
    };
  }, [html, labelKey]);

  const refresh = () => void qc.invalidateQueries({ queryKey: KEY });
  const body = () => ({ title: title.trim() || noteTitle || tx("notesUi.publishDialog.note"), html: prepared?.html ?? "", days });
  const done = (message: string) => {
    setNotice(message);
    refresh();
  };
  const publish = useMutation({
    mutationFn: () => api.post<NotePublicationCreated>(PUBS, { note_id: noteId, ...body() }),
    onSuccess: (r) => {
      setUrl(r.url);
      done("");
    },
  });
  const update = useMutation({
    mutationFn: (p: NotePublication) => api.put<NotePublication>(`${PUBS}/${p.id}`, body()),
    onSuccess: () => done(t("notes.publish.updated")),
  });
  const relink = useMutation({
    mutationFn: (p: NotePublication) => api.post<NotePublicationCreated>(`${PUBS}/${p.id}/link`),
    onSuccess: (r) => {
      setUrl(r.url);
      done("");
    },
  });
  const unpublish = useMutation({
    mutationFn: (p: NotePublication) => api.delete(`${PUBS}/${p.id}`),
    onSuccess: (_, p) => {
      setUrl(null);
      done(t("notes.publish.unpublished", { title: p.title }));
    },
  });
  const busy = publish.isPending || update.isPending || relink.isPending || unpublish.isPending;
  const ready = !!prepared && prepared.loading === 0 && prepared.bytes <= MAX_BYTES && !!prepared.html.trim();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setNotice("");
    if (existing) update.mutate(existing);
    else publish.mutate();
  };

  return (
    <Modal title={t("notes.publish.title")} open onClose={onClose} wide>
      <div className="stack publish-dialog">
        <p className="small muted">{t("notes.publish.intro")}</p>
        {pubs.isLoading ? (
          <Loading />
        ) : (
          <>
            {existing && <p className="small">{stateLine(existing, t)}</p>}
            <form className="share-form" onSubmit={submit}>
              <label className="field">
                {t("notes.publish.pageTitle")}
                <input value={title} maxLength={300} required onChange={(e) => setTitle(e.target.value)} />
              </label>
              <label className="field">
                {t("notes.publish.valid")}
                <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
                  {PUBLISH_DAYS.map((d) => (
                    <option key={d} value={d}>
                      {d === 365 ? t("notes.publish.year") : t("notes.publish.days", { count: d })}
                    </option>
                  ))}
                </select>
              </label>
              {prepared ? <Notes prepared={prepared} t={t} /> : <p className="small muted">{t("notes.publish.preparing")}</p>}
              <div className="form-actions" style={{ gap: 8 }}>
                <button className="btn btn-primary" disabled={busy || !ready}>
                  {existing
                    ? update.isPending
                      ? t("notes.publish.updating")
                      : t("notes.publish.update")
                    : publish.isPending
                      ? t("notes.publish.publishing")
                      : t("notes.publish.publish")}
                </button>
                {existing && (
                  <>
                    <button
                      type="button"
                      className="btn"
                      disabled={busy}
                      onClick={() => {
                        if (!confirm(t("notes.publish.newLinkAsk"))) return;
                        setNotice("");
                        relink.mutate(existing);
                      }}
                    >
                      {t("notes.publish.newLink")}
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost btn-danger-text"
                      disabled={busy}
                      onClick={() => {
                        if (!confirm(t("notes.publish.unpublishAsk", { title: existing.title }))) return;
                        setNotice("");
                        unpublish.mutate(existing);
                      }}
                    >
                      {t("notes.publish.unpublish")}
                    </button>
                  </>
                )}
              </div>
            </form>
            {url && <SecretLink url={url} t={t} />}
            <ErrorBox error={publish.error ?? update.error ?? relink.error ?? unpublish.error ?? pubs.error} />
            <p className="small" role="status">
              {notice}
            </p>
            {prepared && prepared.html.trim() && (
              <details className="publish-preview">
                <summary>{t("notes.publish.preview")}</summary>
                {/* Al door DOMPurify (weergave van Notities) en daarna enkel ingekort: dezelfde HTML als op de pagina. */}
                <div className="md" dangerouslySetInnerHTML={{ __html: prepared.html }} />
              </details>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}

/** ⋯ > Gepubliceerde notities: alles wat je publiceerde, met offline halen. */
export function PublishedList({ onClose, onOpen }: { onClose: () => void; onOpen: (noteId: string) => void }) {
  const t = useT();
  const qc = useQueryClient();
  const pubs = usePublications();
  const [notice, setNotice] = useState("");
  const unpublish = useMutation({
    mutationFn: (p: NotePublication) => api.delete(`${PUBS}/${p.id}`),
    onSuccess: (_, p) => {
      setNotice(t("notes.publish.unpublished", { title: p.title }));
      void qc.invalidateQueries({ queryKey: KEY });
    },
  });
  return (
    <Modal title={t("notes.publish.listTitle")} open onClose={onClose} wide>
      <div className="stack">
        <ErrorBox error={pubs.error ?? unpublish.error} />
        <p className="small" role="status">
          {notice}
        </p>
        {pubs.isLoading ? (
          <Loading />
        ) : !pubs.data?.length ? (
          <p className="muted small">{t("notes.publish.listEmpty")}</p>
        ) : (
          <ul className="share-list" aria-label={t("notes.publish.listTitle")}>
            {pubs.data.map((p) => (
              <li key={p.id} className={p.expired ? "share-expired" : undefined}>
                <div className="feed-main">
                  <strong>{p.title}</strong>
                  <span className="small muted">{stateLine(p, t)}</span>
                </div>
                <button className="btn btn-ghost" onClick={() => onOpen(p.note_id)}>
                  {t("notes.publish.openNote")}
                </button>
                <button
                  className="btn btn-ghost btn-danger-text"
                  disabled={unpublish.isPending}
                  aria-label={`${t("notes.publish.unpublish")}: ${p.title}`}
                  onClick={() => {
                    if (!confirm(t("notes.publish.unpublishAsk", { title: p.title }))) return;
                    setNotice("");
                    unpublish.mutate(p);
                  }}
                >
                  {t("notes.publish.unpublish")}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Modal>
  );
}
