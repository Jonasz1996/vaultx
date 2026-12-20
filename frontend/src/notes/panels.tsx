// Onderdelen van de notitiepagina: bestandsboom, tags, zoekresultaten, zijpaneel met
// backlinks en inhoud, snelkiezer, versiegeschiedenis en prullenbak.

import { lazy, Suspense, useCallback, useEffect, useMemo, useState, type DragEvent, type ReactNode } from "react";
import { QuickPicker, type PickerOption } from "../components/QuickPicker";
import { Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { DiffView } from "../components/DiffView";
import { formatDate, relative } from "../format";
import { GraphView } from "./Graph";
import { renderNote, type RenderContext } from "./markdown";
import {
  extractHeadings,
  isAppLink,
  notePath,
  search,
  textOf,
  unlinkedMentions,
  wordCount,
  type Backlink,
  type Heading,
  type Note,
  type NoteDoc,
  type NoteIndex,
  type Properties,
} from "./model";
import { loadRecent, switcherItems } from "./recent";
import type { NoteVersion } from "./store";
import { ordered, otherEntry, sameContent, titleChange, versionEntries, versionText, type VersionEntry } from "./versions";
import { baseName, formatSize, isImage, type NoteFile } from "./files";
import { locale, t as tx, useT } from "../i18n";

// Opruimen… (ongebruikte bijlagen) laadt pas als je het opent.
const CleanupBody = lazy(() => import("./CleanupDialog"));

// ---------------------------------------------------------------- bestandsboom

interface TreeFolder {
  name: string;
  path: string;
  folders: TreeFolder[];
  notes: Note[];
}

function buildTree(index: NoteIndex): TreeFolder {
  const root: TreeFolder = { name: "", path: "", folders: [], notes: [] };
  const byPath = new Map<string, TreeFolder>([["", root]]);
  const folderFor = (path: string): TreeFolder => {
    const existing = byPath.get(path);
    if (existing) return existing;
    const cut = path.lastIndexOf("/");
    const parent = folderFor(cut < 0 ? "" : path.slice(0, cut));
    const f: TreeFolder = { name: path.slice(cut + 1), path, folders: [], notes: [] };
    parent.folders.push(f);
    byPath.set(path, f);
    return f;
  };
  for (const p of index.folders) folderFor(p);
  for (const n of index.notes) folderFor(n.folder).notes.push(n);
  const sort = (f: TreeFolder) => {
    f.folders.sort((a, b) => a.name.localeCompare(b.name, "nl"));
    f.folders.forEach(sort);
  };
  sort(root);
  return root;
}

export function FileTree({
  index,
  currentId,
  onOpen,
  onMove,
}: {
  index: NoteIndex;
  currentId: string | null;
  onOpen: (id: string) => void;
  onMove: (id: string, folder: string) => void;
}) {
  const tree = useMemo(() => buildTree(index), [index]);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [over, setOver] = useState<string | null>(null);
  const toggle = (p: string) =>
    setCollapsed((c) => {
      const n = new Set(c);
      if (n.has(p)) n.delete(p);
      else n.add(p);
      return n;
    });
  const dropProps = (path: string) => ({
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes("application/x-vaultx-note")) return;
      e.preventDefault();
      setOver(path);
    },
    onDragLeave: () => setOver((o) => (o === path ? null : o)),
    onDrop: (e: DragEvent) => {
      e.preventDefault();
      setOver(null);
      const id = e.dataTransfer.getData("application/x-vaultx-note");
      if (id) onMove(id, path);
    },
  });

  const renderFolder = (f: TreeFolder, depth: number): ReactNode => (
    <>
      {f.folders.map((sub) => (
        <li key={`d:${sub.path}`}>
          <button
            className={`tree-item tree-folder${over === sub.path ? " drop" : ""}`}
            style={{ paddingLeft: 8 + depth * 14 }}
            onClick={() => toggle(sub.path)}
            {...dropProps(sub.path)}
          >
            <span className="tree-caret">{collapsed.has(sub.path) ? "▸" : "▾"}</span>
            {sub.name}
          </button>
          {!collapsed.has(sub.path) && <ul>{renderFolder(sub, depth + 1)}</ul>}
        </li>
      ))}
      {f.notes.map((n) => (
        <li key={n.id}>
          <button
            className={`tree-item${n.id === currentId ? " active" : ""}`}
            style={{ paddingLeft: 22 + depth * 14 }}
            draggable
            onDragStart={(e) => e.dataTransfer.setData("application/x-vaultx-note", n.id)}
            onClick={() => onOpen(n.id)}
            title={notePath(n)}
          >
            <span>
              {n.kind === "canvas" && <span className="canvas-icon" title="Canvas">▦ </span>}
              {n.title}
            </span>
          </button>
        </li>
      ))}
    </>
  );

  return (
    <div className={`tree${over === "" ? " drop" : ""}`} {...dropProps("")}>
      <ul>{renderFolder(tree, 0)}</ul>
    </div>
  );
}

export function TagList({ index, onTag }: { index: NoteIndex; onTag: (t: string) => void }) {
  const tags = [...index.tags.entries()].sort((a, b) => a[0].localeCompare(b[0], "nl"));
  if (!tags.length) return <p className="muted small pad">{tx("notesUi.panels.noTagsYetTypeTag")}</p>;
  return (
    <ul className="tag-list">
      {tags.map(([tag, notes]) => (
        <li key={tag} style={{ paddingLeft: tag.split("/").length * 10 - 10 }}>
          <button className="tree-item" onClick={() => onTag(tag)}>
            <span>#{tag.split("/").pop()}</span>
            <span className="count">{notes.length}</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

// ---------------------------------------------------------------- bijlagen

/** Notities die naar een bijlage verwijzen (op naam of bestandsnaam, zoals Obsidian). */
export function notesUsing(index: NoteIndex, f: NoteFile): Note[] {
  const names = [f.name.toLowerCase(), baseName(f.name).toLowerCase()];
  return index.notes.filter((n) => {
    const body = textOf(n).toLowerCase();
    return names.some((x) => body.includes(`[[${x}`) || body.includes(`](${x}`) || body.includes(`](${encodeURI(x)}`));
  });
}

export function AttachmentList({
  files,
  usage,
  index,
  allNotes,
  unreadable,
  onInsert,
  onDownload,
  onDelete,
  onRemove,
  onOpen,
}: {
  files: NoteFile[] | null;
  usage: { used: number; quota: number };
  index: NoteIndex;
  /** Alle notities, ook die in de prullenbak (Opruimen…: een notitie terugzetten mag niets breken). */
  allNotes: Note[];
  /** Notities die niet te ontsleutelen waren: dan kan Opruimen… niet weten wat ongebruikt is. */
  unreadable: number;
  onInsert?: (f: NoteFile) => void;
  onDownload: (f: NoteFile) => void;
  onDelete: (f: NoteFile, usedIn: Note[]) => void;
  /** Zonder te vragen (Opruimen… vraagt het één keer voor alles). */
  onRemove: (f: NoteFile) => Promise<void>;
  onOpen: (id: string) => void;
}) {
  const t = useT();
  const [open, setOpen] = useState<string | null>(null);
  const [cleanup, setCleanup] = useState(0);
  if (!files) return <Loading />;
  // Instellingen en plugindata van Obsidian (VaultX Sync) horen niet in de lijst met bijlagen.
  const sorted = files.filter((f) => !f.name.startsWith(".obsidian/")).sort((a, b) => a.name.localeCompare(b.name, "nl"));
  return (
    <div className="attachments">
      <p className="muted small pad">{t("notes.attachments.usage", { used: formatSize(usage.used), quota: formatSize(usage.quota) })}</p>
      {!sorted.length && <p className="muted small pad">{t("notes.attachments.none")}</p>}
      {sorted.length > 0 && (
        <div className="pad">
          <button type="button" className="btn btn-ghost small" title={t("notes.attachments.cleanupHint")} onClick={() => setCleanup((n) => n + 1)}>
            {t("notes.attachments.cleanup")}
          </button>
        </div>
      )}
      <Modal title={t("notes.cleanup.title")} open={cleanup > 0} onClose={() => setCleanup(0)} wide>
        {cleanup > 0 && (
          <Suspense fallback={<Loading />}>
            <CleanupBody key={cleanup} files={files} notes={allNotes} unreadable={unreadable} onRemove={onRemove} onClose={() => setCleanup(0)} />
          </Suspense>
        )}
      </Modal>
      <ul className="tree">
        {sorted.map((f) => {
          const used = notesUsing(index, f);
          return (
            <li key={f.id} className="attachment">
              <button className="tree-item" onClick={() => setOpen(open === f.id ? null : f.id)} title={f.name}>
                <span className="attachment-name">
                  {isImage(f.name) ? "🖼" : "📎"} {f.name}
                </span>
                <span className="count" title={t("notes.attachments.usedIn")}>
                  {used.length}
                </span>
              </button>
              {open === f.id && (
                <div className="attachment-detail small">
                  <div className="muted">{formatSize(f.size)}</div>
                  {used.length > 0 && (
                    <ul>
                      {used.map((n) => (
                        <li key={n.id}>
                          <a className="wikilink" onClick={() => onOpen(n.id)}>
                            {n.title}
                          </a>
                        </li>
                      ))}
                    </ul>
                  )}
                  <div className="row wrap">
                    {onInsert && (
                      <button className="btn btn-ghost small" onClick={() => onInsert(f)}>
                        {t("notes.attachments.insert")}
                      </button>
                    )}
                    <button className="btn btn-ghost small" onClick={() => onDownload(f)}>
                      {t("notes.attachments.download")}
                    </button>
                    <button className="btn btn-ghost small btn-danger-text" onClick={() => onDelete(f, used)}>
                      {t("notes.attachments.delete")}
                    </button>
                  </div>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

export function SearchResults({
  index,
  query,
  currentId,
  onOpen,
}: {
  index: NoteIndex;
  query: string;
  currentId: string | null;
  onOpen: (id: string) => void;
}) {
  const hits = useMemo(() => search(index, query), [index, query]);
  if (!hits.length) return <p className="muted small pad">{tx("notesUi.panels.nothingFound")}</p>;
  return (
    <ul className="results">
      <li className="muted small pad">
        {hits.length} {hits.length === 1 ? tx("notesUi.panels.note") : tx("notesUi.panels.notes")}
      </li>
      {hits.map((h) => (
        <li key={h.note.id}>
          <button className={`result${h.note.id === currentId ? " active" : ""}`} onClick={() => onOpen(h.note.id)}>
            <span className="result-title">{h.note.title}</span>
            {h.note.folder && <span className="muted small">{h.note.folder}</span>}
            {h.snippet && <span className="result-snippet small">{h.snippet}</span>}
          </button>
        </li>
      ))}
    </ul>
  );
}

// ---------------------------------------------------------------- zijpaneel rechts

function Section({ title, count, children, initiallyOpen = true }: { title: string; count?: number; children: ReactNode; initiallyOpen?: boolean }) {
  const [open, setOpen] = useState(initiallyOpen);
  return (
    <section className="meta-section">
      <button className="meta-head" onClick={() => setOpen(!open)}>
        <span>{open ? "▾" : "▸"} {title}</span>
        {count !== undefined && <span className="count">{count}</span>}
      </button>
      {open && <div className="meta-body">{children}</div>}
    </section>
  );
}

function LinkList({ items, onOpen, action }: { items: Backlink[]; onOpen: (id: string) => void; action?: (b: Backlink) => ReactNode }) {
  return (
    <ul className="backlinks">
      {items.map((b, i) => (
        <li key={`${b.from.id}-${i}`}>
          <button className="link-btn" onClick={() => onOpen(b.from.id)}>
            {b.from.title}
          </button>
          <div className="context small">{b.line.trim().slice(0, 160)}</div>
          {action?.(b)}
        </li>
      ))}
    </ul>
  );
}

export function PropertiesTable({ props }: { props: Properties }) {
  const entries = Object.entries(props);
  if (!entries.length) return null;
  return (
    <dl className="props">
      {entries.map(([k, v]) => (
        <div key={k} className="prop">
          <dt>{k}</dt>
          <dd>{Array.isArray(v) ? v.map((x) => <span key={x} className="chip">{x}</span>) : v}</dd>
        </div>
      ))}
    </dl>
  );
}

export function MetaPanel({
  index,
  note,
  draft,
  drawing = false,
  onOpen,
  onHeading,
  onLinkMention,
  onTag,
}: {
  index: NoteIndex;
  note: Note;
  draft: NoteDoc;
  /** Een Excalidraw-tekening die als tekening getoond wordt: de koppen van haar data horen niet in Inhoud. */
  drawing?: boolean;
  onOpen: (id: string) => void;
  onHeading: (h: Heading) => void;
  onLinkMention: (b: Backlink) => void;
  onTag: (t: string) => void;
}) {
  const backlinks = index.backlinks.get(note.id) ?? [];
  const mentions = useMemo(() => unlinkedMentions(index, note), [index, note]);
  const headings = useMemo(() => {
    const all = extractHeadings(textOf(draft));
    const data = drawing ? all.findIndex((h) => /^(?:Excalidraw Data|Text Elements|Drawing)$/.test(h.text.trim())) : -1;
    return data >= 0 ? all.slice(0, data) : all;
  }, [draft, drawing]);
  const outgoing = (index.outgoing.get(note.id) ?? []).filter((l) => l.target && !isAppLink(l.target));
  const tags = index.tagsOf.get(note.id) ?? [];
  const uniqueOut = [...new Map(outgoing.map((l) => [l.target.toLowerCase(), l])).values()];

  return (
    <aside className="notes-meta">
      <Section title={tx("notesUi.panels.localGraph")}>
        <GraphView index={index} currentId={note.id} onOpen={onOpen} onTag={onTag} compact />
      </Section>
      <Section title="Backlinks" count={backlinks.length}>
        {backlinks.length ? <LinkList items={backlinks} onOpen={onOpen} /> : <p className="muted small">{tx("notesUi.panels.noNotesLinkHere")}</p>}
      </Section>
      <Section title={tx("notesUi.panels.unlinkedMentions")} count={mentions.length} initiallyOpen={mentions.length > 0}>
        {mentions.length ? (
          <LinkList
            items={mentions}
            onOpen={onOpen}
            action={(b) => (
              <button className="btn btn-ghost small" onClick={() => onLinkMention(b)}>
                {tx("notesUi.panels.createLink")}
              </button>
            )}
          />
        ) : (
          <p className="muted small">{tx("notesUi.panels.none")}</p>
        )}
      </Section>
      <Section title={tx("notesUi.panels.outgoingLinks")} count={uniqueOut.length}>
        {uniqueOut.length ? (
          <ul className="plain-links">
            {uniqueOut.map((l) => {
              const t = index.resolve(l.target);
              return (
                <li key={l.target}>
                  {t ? (
                    <button className="link-btn" onClick={() => onOpen(t.id)}>
                      {t.title}
                    </button>
                  ) : (
                    <span className="muted" title={tx("notesUi.panels.doesnTExistYet")}>
                      {l.target}
                    </span>
                  )}
                </li>
              );
            })}
          </ul>
        ) : (
          <p className="muted small">{tx("notesUi.panels.none")}</p>
        )}
      </Section>
      {headings.length > 0 && (
        <Section title={tx("notesUi.panels.contents")}>
          <ul className="outline">
            {headings.map((h, i) => (
              <li key={i} style={{ paddingLeft: (h.level - 1) * 12 }}>
                <button className="link-btn" onClick={() => onHeading(h)}>
                  {h.text}
                </button>
              </li>
            ))}
          </ul>
        </Section>
      )}
      <Section title="Info">
        <dl className="kv kv-small">
          <dt>{tx("notesUi.panels.words")}</dt>
          <dd>{wordCount(textOf(draft)).toLocaleString((locale() === "nl" ? "nl-BE" : locale()))}</dd>
          <dt>Tags</dt>
          <dd>
            {tags.length
              ? tags.map((t) => (
                  <button key={t} className="tag" onClick={() => onTag(t)}>
                    #{t}
                  </button>
                ))
              : "—"}
          </dd>
          <dt>{tx("notesUi.panels.created")}</dt>
          <dd>{formatDate(note.created_at)}</dd>
          <dt>{tx("notesUi.panels.modified")}</dt>
          <dd>{relative(note.updated_at)}</dd>
          <dt>{tx("notesUi.panels.version")}</dt>
          <dd>{note.revision}</dd>
        </dl>
      </Section>
    </aside>
  );
}

// ---------------------------------------------------------------- snelkiezer

/** Sleutel van de optie "Nieuwe notitie …" (geen geldig notitie-id). */
const NEW_NOTE = "\u0000nieuw";

export function QuickSwitcher({
  open,
  index,
  onClose,
  onOpen,
  onCreate,
  currentId = null,
}: {
  open: boolean;
  index: NoteIndex;
  onClose: () => void;
  onOpen: (id: string) => void;
  onCreate: (title: string) => void;
  /** De notitie die nu open is: zonder zoekterm staat ze niet in de lijst. */
  currentId?: string | null;
}) {
  const [recent, setRecent] = useState<string[]>([]);
  useEffect(() => {
    if (open) setRecent(loadRecent());
  }, [open]);
  const options = useCallback(
    (q: string): PickerOption[] => {
      const list = switcherItems(index.notes, q, recent, currentId);
      const out: PickerOption[] = list.map(({ note: n, recent: r }) => ({
        key: n.id,
        label: n.title,
        hint: [n.folder, r ? tx("notesUi.panels.recentlyOpened") : ""].filter(Boolean).join(" · ") || undefined,
      }));
      const title = q.trim();
      if (title && !list.some(({ note }) => note.title.toLowerCase() === title.toLowerCase())) {
        out.push({
          key: NEW_NOTE,
          label: (
            <>
              {tx("notesUi.panels.newNote")} <b>{title}</b>
            </>
          ),
        });
      }
      return out;
    },
    [index, recent, currentId],
  );
  return (
    <QuickPicker
      title={tx("notesUi.panels.openNote")}
      open={open}
      inputLabel={tx("notesUi.panels.searchANoteOrCreate")}
      listLabel={tx("notesUi.panels.notes2")}
      placeholder={tx("notesUi.panels.typeATitleEnterOpens")}
      options={options}
      empty={() => tx("notesUi.panels.noNotesYet")}
      footer={tx("notesUi.panels.shortcutCtrlOOrCtrl")}
      onPick={(o, q) => (o.key === NEW_NOTE ? onCreate(q.trim()) : onOpen(o.key))}
      onClose={onClose}
    />
  );
}

// ---------------------------------------------------------------- versiegeschiedenis

type Compare = "changes" | "now" | "other" | "text";

/**
 * Versiegeschiedenis (backlog 158), zoals in de Configs-kluis: *Wijzigingen in deze versie* (ten
 * opzichte van de vorige), *Verschil met nu*, *Vergelijk met…* (twee willekeurige versies, altijd
 * van oud naar nieuw) en *Volledige tekst* (opgemaakt).
 */
export function HistoryModal({
  open,
  note,
  load,
  ctx,
  onClose,
  onRestore,
}: {
  open: boolean;
  note: Note;
  load: (id: string) => Promise<NoteVersion[]>;
  ctx: RenderContext;
  onClose: () => void;
  onRestore: (v: NoteVersion) => void;
}) {
  const [versions, setVersions] = useState<NoteVersion[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [selected, setSelected] = useState(0);
  const [compare, setCompare] = useState<Compare>("changes");
  // Vergelijk met…: de andere kant, als revisie. Blijft staan als je in de lijst een andere versie
  // kiest, zodat je meerdere versies met eenzelfde versie kunt vergelijken.
  const [other, setOther] = useState<number | null>(null);
  useEffect(() => {
    if (!open) return;
    setVersions(null);
    setSelected(0);
    setCompare("changes");
    setOther(null);
    load(note.id).then(setVersions, setError);
  }, [open, note.id, load]);
  const entries = useMemo(() => (versions ? versionEntries(note, versions) : []), [note, versions]);
  const cur = entries[selected];
  const prev = entries[selected + 1];
  const html = useMemo(() => (cur && compare === "text" ? renderNote(versionText(cur), ctx).html : ""), [cur, compare, ctx]);
  const name = (e: VersionEntry) => (e === entries[0] ? tx("notesUi.panels.theCurrentVersion") : tx("notesUi.panels.versionN", { n: e.revision }));
  const pick = otherEntry(entries, selected, other);
  const [older, newer] = cur && pick ? ordered(cur, pick) : [undefined, undefined];
  return (
    <Modal title={tx("notesUi.panels.versionHistory", { title: note.title })} open={open} onClose={onClose} wide>
      <ErrorBox error={error} />
      {!versions ? (
        <Loading />
      ) : !versions.length ? (
        <Empty>{tx("notesUi.panels.noEarlierVersionsYetVaultx")}</Empty>
      ) : (
        <div className="history">
          <ul className="history-list" aria-label={tx("notesUi.panels.versions")}>
            {entries.map((x, i) => (
              <li key={x.revision}>
                <button className={i === selected ? "active" : undefined} onClick={() => setSelected(i)} aria-current={i === selected ? "true" : undefined}>
                  <span>{i === 0 ? tx("notesUi.panels.currentVersion") : formatDate(x.saved_at)}</span>
                  <span className="muted small">
                    {tx("notesUi.panels.versionN", { n: x.revision })} · {wordCount(versionText(x))} {tx("notesUi.panels.words2")}
                    {i === 0 ? ` · ${relative(x.saved_at)}` : x.doc.title !== note.title ? ` · "${x.doc.title}"` : ""}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          {cur && (
            <div className="history-preview">
              <div className="seg" role="group" aria-label={tx("notesUi.panels.view")}>
                <button className={compare === "changes" ? "active" : undefined} aria-pressed={compare === "changes"} onClick={() => setCompare("changes")}>
                  {tx("notesUi.panels.changesInThisVersion")}
                </button>
                {selected > 0 && (
                  <button className={compare === "now" ? "active" : undefined} aria-pressed={compare === "now"} onClick={() => setCompare("now")}>
                    {tx("notesUi.panels.differenceWithNow")}
                  </button>
                )}
                {entries.length > 2 && (
                  <button className={compare === "other" ? "active" : undefined} aria-pressed={compare === "other"} onClick={() => setCompare("other")}>
                    {tx("notesUi.panels.compareWith")}
                  </button>
                )}
                <button className={compare === "text" ? "active" : undefined} aria-pressed={compare === "text"} onClick={() => setCompare("text")}>
                  {tx("notesUi.panels.fullText")}
                </button>
              </div>
              {compare === "text" ? (
                versionText(cur).trim() ? (
                  <div className="md" dangerouslySetInnerHTML={{ __html: html }} />
                ) : (
                  <p className="muted small">{cur === entries[0] ? tx("notesUi.panels.theNoteIsEmpty") : tx("notesUi.panels.thisVersionWasEmpty")}</p>
                )
              ) : compare === "other" && entries.length > 2 && older && newer && pick ? (
                <>
                  <label className="configs-lang">
                    <span className="muted small">{tx("notesUi.panels.compareVersion")} {cur.revision} {tx("notesUi.panels.with")}</span>
                    <select value={pick.revision} onChange={(e) => setOther(Number(e.target.value))}>
                      {entries.map((x, i) =>
                        x === cur ? null : (
                          <option key={x.revision} value={x.revision}>
                            {i === 0 ? tx("notesUi.panels.theCurrentVersionVersionRevision", { revision: x.revision }) : `${tx("notesUi.panels.versionN", { n: x.revision })} · ${formatDate(x.saved_at)}`}
                          </option>
                        ),
                      )}
                    </select>
                  </label>
                  <p className="muted small">
                    {tx("notesUi.panels.redIsOnlyInVersion")} {older.revision}{tx("notesUi.panels.greenOnlyIn")} {name(newer)}.{titleChange(older, newer)}
                  </p>
                  <DiffView
                    wrap
                    before={versionText(older)}
                    after={versionText(newer)}
                    label={tx("notesUi.panels.differenceBetweenVersionRevisionAnd", { revision: older.revision, v: newer === entries[0] ? tx("notesUi.panels.now") : tx("notesUi.panels.versionN", { n: newer.revision }) })}
                  />
                </>
              ) : compare === "now" && selected > 0 ? (
                <>
                  <p className="muted small">
                    {tx("notesUi.panels.redIsOnlyInVersion")} {cur.revision}{tx("notesUi.panels.greenOnlyInTheCurrent")}{titleChange(cur, entries[0])}
                  </p>
                  <DiffView wrap before={versionText(cur)} after={versionText(entries[0])} label={tx("notesUi.panels.differenceBetweenVersionRevisionAnd2", { revision: cur.revision })} />
                </>
              ) : prev ? (
                <>
                  <p className="muted small">
                    {tx("notesUi.panels.whatChangedComparedToVersion")} {prev.revision}.{titleChange(prev, cur)}
                  </p>
                  <DiffView wrap before={versionText(prev)} after={versionText(cur)} label={tx("notesUi.panels.changesInVersionRevision", { revision: cur.revision })} />
                </>
              ) : (
                <p className="muted small">{tx("notesUi.panels.thisIsTheOldestSaved")}</p>
              )}
              {cur.version && (
                <div className="form-actions">
                  <button
                    className="btn btn-primary"
                    disabled={sameContent(cur, entries[0])}
                    title={sameContent(cur, entries[0]) ? tx("notesUi.panels.thisVersionIsTheSame") : undefined}
                    onClick={() => cur.version && onRestore(cur.version)}
                  >
                    {tx("notesUi.panels.restoreThisVersion")}
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}

// ---------------------------------------------------------------- prullenbak

export function TrashView({
  notes,
  onRestore,
  onDelete,
}: {
  notes: Note[];
  onRestore: (id: string) => void;
  onDelete: (ids: string[]) => void;
}) {
  const trashed = notes.filter((n) => n.deleted_at).sort((a, b) => (b.deleted_at ?? "").localeCompare(a.deleted_at ?? ""));
  return (
    <div className="trash">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <h2>{tx("notesUi.panels.trash")}</h2>
        {trashed.length > 0 && (
          <button
            className="btn btn-danger"
            onClick={() => {
              if (confirm(tx("notesUi.panels.permanentlyDeleteTrashedcountNotesThis", { trashedCount: trashed.length })))
                onDelete(trashed.map((n) => n.id));
            }}
          >
            {tx("notesUi.panels.emptyTrash")}
          </button>
        )}
      </div>
      {!trashed.length ? (
        <Empty>{tx("notesUi.panels.theTrashIsEmpty")}</Empty>
      ) : (
        <table>
          <thead>
            <tr>
              <th>{tx("notesUi.panels.note2")}</th>
              <th>{tx("notesUi.panels.deleted")}</th>
              <th><span className="sr-only">{tx("notesUi.panels.actions")}</span></th>
            </tr>
          </thead>
          <tbody>
            {trashed.map((n) => (
              <tr key={n.id}>
                <td>
                  {n.title}
                  {n.folder && <div className="muted small">{n.folder}</div>}
                </td>
                <td>{relative(n.deleted_at!)}</td>
                <td className="right nowrap">
                  <button className="btn btn-ghost" onClick={() => onRestore(n.id)}>
                    Terugzetten
                  </button>
                  <button
                    className="btn btn-ghost btn-danger-text"
                    onClick={() => confirm(tx("notesUi.panels.permanentlyDeleteTitle", { title: n.title })) && onDelete([n.id])}
                  >
                    {tx("notesUi.panels.deletePermanently")}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
