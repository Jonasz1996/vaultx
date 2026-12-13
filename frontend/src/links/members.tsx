// Backlog 260 (plugin links-samenwerken): een collectie delen met gebruikers en teams van je organisaties,
// en een collectie die met jou gedeeld werd bekijken of (met Bewerken) aanvullen. Apart geladen: dit komt
// pas mee als je het venster of een gedeelde collectie opent.

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Suspense, lazy, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type {
  CollabCollection,
  CollabLink,
  CollabLinkPage,
  LinkCollection,
  LinkMember,
  LinkMemberCandidate,
} from "../api/types";
import { Badge, Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { formatDate, formatSize } from "../format";
import { useT } from "../i18n";
import { archiveUrl } from "./archiveUrl";
import { fileLabel, fileOf } from "./files";
import { sharedTree } from "./sharedSide";

const Readable = lazy(() => import("./readable"));

/** Adres van een link in een gedeelde collectie (en van zijn kopieën). */
export const SHARED_LINKS = "/api/v1/links/shared/links";
const LIMIT = 50;

type Role = "view" | "edit";

function hostOf(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return url;
  }
}

function RoleSelect({ value, label, onChange }: { value: Role; label: string; onChange: (r: Role) => void }) {
  const t = useT();
  return (
    <select value={value} aria-label={label} onChange={(e) => onChange(e.target.value as Role)}>
      <option value="view">{t("links.members.view")}</option>
      <option value="edit">{t("links.members.edit")}</option>
    </select>
  );
}

/** Collectie bewerken > Delen met mensen: wie de collectie ziet, en met welke rol. Enkel de eigenaar. */
export function MembersDialog({ collection }: { collection: LinkCollection }) {
  const t = useT();
  const qc = useQueryClient();
  const base = `/api/v1/links/collections/${collection.id}/members`;
  const members = useQuery({
    queryKey: ["links", "members", collection.id],
    queryFn: () => api.get<LinkMember[]>(base),
    staleTime: 0,
  });
  const [q, setQ] = useState("");
  const [role, setRole] = useState<Role>("view");
  const [notice, setNotice] = useState("");
  const candidates = useQuery({
    queryKey: ["links", "members", collection.id, "candidates", q.trim()],
    queryFn: () => api.get<LinkMemberCandidate[]>(`${base}/candidates`, { q: q.trim() }),
    staleTime: 10_000,
  });
  const changed = () => {
    void qc.invalidateQueries({ queryKey: ["links", "members", collection.id] });
    void qc.invalidateQueries({ queryKey: ["links", "sharing"] });
  };
  const add = useMutation({
    mutationFn: (c: LinkMemberCandidate) =>
      api.post<LinkMember>(base, c.kind === "user" ? { user_id: c.id, role } : { team_id: c.id, role }),
    onSuccess: (m) => {
      setNotice(t(m.role === "edit" ? "links.members.addedEdit" : "links.members.addedView", { name: m.label }));
      changed();
    },
  });
  const setMemberRole = useMutation({
    mutationFn: ({ m, role }: { m: LinkMember; role: Role }) => api.patch<LinkMember>(`${base}/${m.id}`, { role }),
    onSuccess: changed,
  });
  const remove = useMutation({
    mutationFn: (m: LinkMember) => api.delete(`${base}/${m.id}`),
    onSuccess: (_, m) => {
      setNotice(t("links.members.removed", { name: m.label }));
      changed();
    },
  });
  const kind = (k: "user" | "team") => t(k === "team" ? "links.members.team" : "links.members.user");

  return (
    <div className="stack link-members">
      <p className="small muted">{t("links.members.intro")}</p>
      <ErrorBox error={members.error ?? add.error ?? setMemberRole.error ?? remove.error} />
      {notice && (
        <p className="small" role="status">
          {notice}
        </p>
      )}
      <h3>{t("links.members.current")}</h3>
      {members.isLoading ? (
        <Loading />
      ) : !members.data?.length ? (
        <p className="small muted">{t("links.members.none")}</p>
      ) : (
        <ul className="share-list">
          {members.data.map((m) => (
            <li key={m.id}>
              <span className="grow">
                <strong>{m.label}</strong> <Badge>{kind(m.kind)}</Badge>
                {m.detail && <span className="muted small"> {m.detail}</span>}
              </span>
              <span className="row">
                <RoleSelect
                  value={m.role}
                  label={t("links.members.roleOf", { name: m.label })}
                  onChange={(r) => setMemberRole.mutate({ m, role: r })}
                />
                <button
                  className="btn btn-ghost btn-danger-text"
                  disabled={remove.isPending}
                  onClick={() => {
                    setNotice("");
                    remove.mutate(m);
                  }}
                >
                  {t("links.members.remove")}
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}
      <h3>{t("links.members.add")}</h3>
      <div className="row wrap">
        <input
          className="search grow"
          type="search"
          placeholder={t("links.members.search")}
          aria-label={t("links.members.search")}
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <RoleSelect value={role} label={t("links.members.role")} onChange={setRole} />
      </div>
      {candidates.isLoading ? (
        <Loading />
      ) : candidates.error ? (
        <ErrorBox error={candidates.error} />
      ) : !candidates.data?.length ? (
        <p className="small muted">{t("links.members.noCandidates")}</p>
      ) : (
        <ul className="share-list">
          {candidates.data.map((c) => (
            <li key={`${c.kind}:${c.id}`}>
              <span className="grow">
                <strong>{c.label}</strong> <Badge>{kind(c.kind)}</Badge>
                {c.detail && <span className="muted small"> {c.detail}</span>}
              </span>
              <button
                className="btn"
                disabled={add.isPending}
                aria-label={t("links.members.shareWith", { name: c.label })}
                onClick={() => {
                  setNotice("");
                  add.mutate(c);
                }}
              >
                {t("links.members.share")}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** Links > Gedeeld met mij > een collectie: de links van iemand anders, met Bewerken ook aan te vullen. */
export function SharedView({
  id,
  all,
  loading,
  q,
  onPick,
  onLeft,
}: {
  id: string;
  /** Alle collecties die met jou gedeeld zijn. */
  all: CollabCollection[];
  loading: boolean;
  /** Het zoekveld van Links. */
  q: string;
  onPick: (id: string) => void;
  onLeft: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const collection = all.find((c) => c.id === id);
  const feed = useInfiniteQuery({
    queryKey: ["links", "shared", id, "links", q],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      api.get<CollabLinkPage>(`/api/v1/links/shared/${id}/links`, { q, limit: LIMIT, offset: pageParam }),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + LIMIT : undefined),
    enabled: !!collection,
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["links", "shared"] });
  const role: Role = feed.data?.pages[0]?.role ?? collection?.role ?? "view";
  const canEdit = role === "edit";
  const items = feed.data?.pages.flatMap((p) => p.items) ?? [];
  const total = feed.data?.pages[0]?.total ?? 0;
  const children = all.filter((c) => c.parent_id === id).sort((a, b) => a.name.localeCompare(b.name));
  const [editing, setEditing] = useState<CollabLink | "new" | null>(null);
  const [reading, setReading] = useState<CollabLink | null>(null);
  const [shot, setShot] = useState<CollabLink | null>(null);
  // Verwijderen en weggaan vragen eerst een bevestiging, op de knop zelf.
  const [deleting, setDeleting] = useState<string | null>(null);
  const [leaving, setLeaving] = useState(false);
  const remove = useMutation({
    mutationFn: (l: CollabLink) => api.delete(`${SHARED_LINKS}/${l.id}`),
    onSuccess: () => {
      setDeleting(null);
      refresh();
    },
  });
  const leave = useMutation({
    mutationFn: (memberId: string) => api.delete(`/api/v1/links/collections/${id}/members/${memberId}`),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["links", "shared"] });
      void qc.invalidateQueries({ queryKey: ["links", "sharing"] });
      onLeft();
    },
  });
  // Verplaatsen kan naar een collectie van dezelfde eigenaar die je mag bewerken.
  const targets = sharedTree(all.filter((c) => c.role === "edit" && c.owner_id === collection?.owner_id));

  if (loading) return <Loading />;
  if (!collection) return <Empty>{t("links.members.gone")}</Empty>;

  return (
    <>
      <header className="page-header">
        <div>
          <h1>{collection.name}</h1>
          <p className="muted">
            {t(canEdit ? "links.members.sharedByEdit" : "links.members.sharedByView", { owner: collection.owner })}
            {collection.description && ` · ${collection.description}`}
          </p>
        </div>
        <div className="actions">
          {canEdit && (
            <button className="btn btn-primary" onClick={() => setEditing("new")}>
              {t("links.members.addLink")}
            </button>
          )}
          {collection.member_id &&
            (leaving ? (
              <>
                <button
                  className="btn btn-danger"
                  disabled={leave.isPending}
                  onClick={() => collection.member_id && leave.mutate(collection.member_id)}
                >
                  {t("links.members.leaveConfirm")}
                </button>
                <button className="btn" onClick={() => setLeaving(false)}>
                  {t("links.members.cancel")}
                </button>
              </>
            ) : (
              <button className="btn" title={t("links.members.leaveHint")} onClick={() => setLeaving(true)}>
                {t("links.members.leave")}
              </button>
            ))}
        </div>
      </header>
      {leaving && <p className="small muted">{t("links.members.leaveHint")}</p>}
      {children.length > 0 && (
        <div className="row wrap">
          <span className="muted small">{t("links.members.subcollections")}</span>
          {children.map((c) => (
            <button key={c.id} className="chip" onClick={() => onPick(c.id)}>
              {c.name} <span className="muted">{c.link_count}</span>
            </button>
          ))}
        </div>
      )}
      <ErrorBox error={feed.error ?? remove.error ?? leave.error} />
      {feed.isLoading ? (
        <Loading />
      ) : items.length === 0 ? (
        <Empty>{q ? t("links.members.noMatches") : t("links.members.empty")}</Empty>
      ) : (
        <>
          <p className="muted small">{t("links.members.count", { count: total })}</p>
          <ul className="link-list">
            {items.map((l) => {
              const file = fileOf(l);
              const kinds = l.archives.map((a) => a.kind).filter((k) => k !== "preview" && k !== file?.kind);
              return (
                <li key={l.id} className="link-row">
                  {file ? (
                    <span className="link-file" aria-hidden="true">
                      {file.kind === "pdf" ? "📄" : "🖼️"}
                    </span>
                  ) : (
                    <img
                      className="link-icon"
                      src={`/icons/${hostOf(l.url)}/icon.png`}
                      alt=""
                      loading="lazy"
                      onError={(e) => (e.currentTarget.style.visibility = "hidden")}
                    />
                  )}
                  <div className="link-body">
                    <a
                      className="link-title"
                      href={file ? archiveUrl(l, file.kind, false, SHARED_LINKS) : l.url}
                      target="_blank"
                      rel="noreferrer noopener"
                    >
                      {l.name || l.url}
                    </a>
                    <div className="muted small truncate-line">
                      {file ? `${fileLabel(file)} · ${formatSize(file.size)}` : hostOf(l.url)}
                      {" · "}
                      {formatDate(l.created_at)}
                    </div>
                    {l.description && <div className="link-desc">{l.description}</div>}
                    <div className="row wrap">
                      {l.tags.map((tag) => (
                        <span key={tag} className="chip">
                          #{tag}
                        </span>
                      ))}
                      {kinds.map((k) =>
                        k === "readable" ? (
                          <button key={k} className="chip chip-archive" onClick={() => setReading(l)}>
                            {t("links.members.readable")}
                          </button>
                        ) : k === "screenshot" ? (
                          <button key={k} className="chip chip-archive" onClick={() => setShot(l)}>
                            {t("links.members.screenshot")}
                          </button>
                        ) : (
                          <a
                            key={k}
                            className="chip chip-archive"
                            href={archiveUrl(l, k, false, SHARED_LINKS)}
                            target="_blank"
                            rel="noreferrer noopener"
                          >
                            {k === "pdf" ? "PDF" : t("links.members.page")}
                          </a>
                        ),
                      )}
                      {file && (
                        <a className="chip chip-archive" href={archiveUrl(l, file.kind, true, SHARED_LINKS)}>
                          {t("links.members.download")}
                        </a>
                      )}
                    </div>
                  </div>
                  {canEdit && (
                    <div className="link-actions">
                      {deleting === l.id ? (
                        <>
                          <button
                            className="btn btn-danger"
                            disabled={remove.isPending}
                            onClick={() => remove.mutate(l)}
                          >
                            {t("links.members.deleteConfirm")}
                          </button>
                          <button className="btn btn-ghost" onClick={() => setDeleting(null)}>
                            {t("links.members.cancel")}
                          </button>
                        </>
                      ) : (
                        <>
                          <button className="btn btn-ghost" onClick={() => setEditing(l)}>
                            {t("links.members.edit")}
                          </button>
                          <button className="btn btn-ghost btn-danger-text" onClick={() => setDeleting(l.id)}>
                            {t("links.members.delete")}
                          </button>
                        </>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
          {feed.hasNextPage && (
            <div className="pager">
              <button className="btn" onClick={() => void feed.fetchNextPage()} disabled={feed.isFetchingNextPage}>
                {t("links.members.more")}
              </button>
            </div>
          )}
        </>
      )}

      <Modal
        title={editing === "new" ? t("links.members.addLink") : t("links.members.editLink")}
        open={editing !== null}
        onClose={() => setEditing(null)}
      >
        {editing !== null && (
          <SharedLinkForm
            link={editing === "new" ? null : editing}
            collection={collection}
            targets={targets}
            onDone={() => {
              setEditing(null);
              refresh();
            }}
          />
        )}
      </Modal>
      <Modal
        title={reading?.name || t("links.members.readable")}
        open={reading !== null}
        onClose={() => setReading(null)}
        wide
      >
        {reading && (
          <Suspense fallback={<Loading />}>
            <Readable link={reading} base={SHARED_LINKS} />
          </Suspense>
        )}
      </Modal>
      <Modal
        title={shot?.name || t("links.members.screenshot")}
        open={shot !== null}
        onClose={() => setShot(null)}
        wide
      >
        {shot && (
          <div className="stack">
            <img className="link-shot" src={archiveUrl(shot, "screenshot", false, SHARED_LINKS)} alt="" />
            <a className="btn" href={archiveUrl(shot, "screenshot", true, SHARED_LINKS)}>
              {t("links.members.download")}
            </a>
          </div>
        )}
      </Modal>
    </>
  );
}

function SharedLinkForm({
  link,
  collection,
  targets,
  onDone,
}: {
  link: CollabLink | null;
  collection: CollabCollection;
  targets: { col: CollabCollection; depth: number }[];
  onDone: () => void;
}) {
  const t = useT();
  // Een bewaard bestand heeft geen adres; dat blijft zo.
  const isFile = !!link && !link.url;
  const [url, setUrl] = useState(link?.url ?? "");
  const [name, setName] = useState(link?.name ?? "");
  const [description, setDescription] = useState(link?.description ?? "");
  const [tagText, setTagText] = useState(link?.tags.join(", ") ?? "");
  const [target, setTarget] = useState(link?.collection_id ?? collection.id);
  const save = useMutation({
    mutationFn: (value: string) => {
      const body = {
        ...(isFile ? {} : { url: value }),
        name,
        description,
        tags: tagText
          .split(",")
          .map((x) => x.trim())
          .filter(Boolean),
      };
      if (link) {
        const moved = target !== link.collection_id ? { collection_id: target } : {};
        return api.patch<CollabLink>(`${SHARED_LINKS}/${link.id}`, { ...body, ...moved });
      }
      return api.post<CollabLink>(`/api/v1/links/shared/${collection.id}/links`, body);
    },
    onSuccess: onDone,
  });
  const withScheme = (v: string) => (v && !/^[a-z][a-z0-9+.-]*:/i.test(v) ? `https://${v}` : v);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const value = withScheme(url.trim());
    setUrl(value);
    save.mutate(value);
  };
  return (
    <form className="form" onSubmit={submit}>
      <p className="small muted">{t("links.members.ownerNote", { owner: collection.owner })}</p>
      {!isFile && (
        <label className="field">
          <span>URL</span>
          <input
            value={url}
            onChange={(e) => setUrl(e.target.value)}
            onBlur={() => setUrl(withScheme(url.trim()))}
            placeholder="https://"
            required
            autoFocus
          />
        </label>
      )}
      <label className="field">
        <span>{t("links.members.name")}</span>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder={t("links.members.namePlaceholder")} />
      </label>
      <label className="field">
        <span>{t("links.members.description")}</span>
        <textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} />
      </label>
      {link && targets.length > 1 && (
        <label className="field">
          <span>{t("links.members.collection")}</span>
          <select value={target} onChange={(e) => setTarget(e.target.value)}>
            {targets.map(({ col, depth }) => (
              <option key={col.id} value={col.id}>
                {"\u00a0\u00a0".repeat(depth) + col.name}
              </option>
            ))}
          </select>
        </label>
      )}
      <label className="field">
        <span>{t("links.members.tags")}</span>
        <input value={tagText} onChange={(e) => setTagText(e.target.value)} placeholder="homelab, docs" />
      </label>
      <ErrorBox error={save.error} />
      <div className="form-actions">
        <button className="btn btn-primary" disabled={save.isPending}>
          {link ? t("links.members.save") : t("links.members.addSubmit")}
        </button>
      </div>
    </form>
  );
}
