import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Suspense,
  lazy,
  useEffect,
  useMemo,
  useRef,
  useState,
  type DragEvent as ReactDragEvent,
  type FormEvent,
} from "react";
import { Navigate, useLocation, useNavigate, useSearchParams } from "react-router";
import { api } from "../api/client";
import { usePluginOn } from "../api/hooks";
import type {
  LinkArchiveKind,
  LinkCollection,
  LinkHighlightColor,
  LinkHighlightFound,
  LinkItem,
  LinkPage,
  LinkTag,
  QuickLink,
  QuickLinks,
} from "../api/types";
import { Badge, Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { formatDate, formatSize } from "../format";
import { t as tx, useT } from "../i18n";
import { CopyActions, SaveCopyChip } from "../links/archive";
import { archiveUrl } from "../links/archiveUrl";
import { BrokenChip, summaryText, useCheckSummary } from "../links/check";
import { LinkThumb, useLinkLayout } from "../links/cards";
import { fileLabel, fileOf } from "../links/files";
import { HighlightMatch } from "../links/highlightMatch";
import { HL_COLORS, HL_LABELS, countLabel } from "../links/highlights";
import { sharedLink, type SharedLink } from "../links/shareTarget";
import { LinkSwitcher } from "../links/linkSwitcher";
import { openableUrl, recentLinks } from "../links/quickOpen";
import {
  ReadingButtons,
  ReadingStatus,
  putReading,
  readingViewOf,
  useReadingSummary,
  type ReadingChange,
} from "../links/reading";
import { toggleSelection } from "../links/selection";
import { SHARED_PREFIX, SharedSide, sharedIdOf, useCollabCollections, useSharing } from "../links/sharedSide";
import { LinkSnippet } from "../links/snippet";

const LIMIT = 50;
// Wat je pas nodig hebt als je het opent, laadt apart (backlog 255): de lijst zelf blijft klein.
const FileForm = lazy(() => import("../links/FileForm"));
const Readable = lazy(() => import("../links/readable"));
const ImportForm = lazy(() => import("../links/importForm"));
const ArchiveSettings = lazy(() => import("../links/archiveSettings").then((m) => ({ default: m.ArchiveSettings })));
const DuplicatesView = lazy(() => import("../links/duplicates").then((m) => ({ default: m.DuplicatesView })));
const FeedManager = lazy(() => import("../links/feeds").then((m) => ({ default: m.FeedManager })));
const HighlightSearch = lazy(() => import("../links/highlightSearch").then((m) => ({ default: m.HighlightSearch })));
const LinkBulkBar = lazy(() => import("../links/bulk").then((m) => ({ default: m.LinkBulkBar })));
const ShareManager = lazy(() => import("../links/shareManager").then((m) => ({ default: m.ShareManager })));
const MembersDialog = lazy(() => import("../links/members").then((m) => ({ default: m.MembersDialog })));
const SharedView = lazy(() => import("../links/members").then((m) => ({ default: m.SharedView })));
const LinkwardenKeys = lazy(() => import("../links/linkwarden").then((m) => ({ default: m.LinkwardenKeys })));
const COLORS = ["#0ea5e9", "#22c55e", "#eab308", "#f97316", "#ef4444", "#a855f7", "#64748b"];

const archiveLabels: Record<LinkArchiveKind, string> = {
  screenshot: "Screenshot",
  pdf: "PDF",
  get readable() { return tx("linksUi.links.readable"); },
  get page() { return tx("linksUi.links.page"); },
  get preview() { return tx("linksUi.links.preview"); },
};

type Sort = "newest" | "oldest" | "name" | "name_desc" | "bar";

interface TreeNode {
  col: LinkCollection;
  depth: number;
}

/** Collecties als boom, in volgorde om te tonen (ouder, dan kinderen op naam). */
/** Vaste lege lijst zolang de collecties laden: `[]` in de render zou elke keer een nieuwe zijn. */
const NO_COLLECTIONS: LinkCollection[] = [];
/** Zijbalkfilters die geen collectie zijn (?c=...). */
const SPECIAL_VIEWS = new Set(["unsorted", "pinned", "broken", "markeringen", "leeslijst", "gelezen"]);

function flatten(cols: LinkCollection[]): TreeNode[] {
  const ids = new Set(cols.map((c) => c.id));
  const children = new Map<string | null, LinkCollection[]>();
  for (const c of cols) {
    const parent = c.parent_id && ids.has(c.parent_id) ? c.parent_id : null;
    children.set(parent, [...(children.get(parent) ?? []), c]);
  }
  const out: TreeNode[] = [];
  const walk = (parent: string | null, depth: number) => {
    // Plugin links-bladwijzerbalk: mappen van de balk in de volgorde van de balk, de rest op naam.
    const place = (c: LinkCollection) => c.position ?? Number.MAX_SAFE_INTEGER;
    for (const c of (children.get(parent) ?? []).sort((a, b) => place(a) - place(b) || a.name.localeCompare(b.name))) {
      out.push({ col: c, depth });
      walk(c.id, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

function descendants(cols: LinkCollection[], id: string): Set<string> {
  const out = new Set([id]);
  let grew = true;
  while (grew) {
    grew = false;
    for (const c of cols)
      if (c.parent_id && out.has(c.parent_id) && !out.has(c.id)) {
        out.add(c.id);
        grew = true;
      }
  }
  return out;
}

function hostOf(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return url;
  }
}

/** Delen > VaultX (backlog 249): naar Links, met Link toevoegen ingevuld met wat gedeeld werd. */
export function ShareToLinks() {
  const [params] = useSearchParams();
  return <Navigate to="/links" replace state={{ share: sharedLink(params) }} />;
}

export function LinksPage() {
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  // Iets gedeeld vanaf je telefoon (ShareToLinks): Link toevoegen staat open en ingevuld, maar
  // bewaren doe je zelf. De stand gaat uit de geschiedenis, zodat herladen hem niet opnieuw opent.
  const [shared, setShared] = useState<SharedLink | null>(
    () => (location.state as { share?: SharedLink } | null)?.share ?? null,
  );
  useEffect(() => {
    if (location.state) void navigate({ search: location.search }, { replace: true, state: null });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- enkel bij het openen
  }, []);
  // "" = alles, "unsorted", "pinned", "broken", "markeringen", "dubbels", "leeslijst", "gelezen" of een
  // collectie-id
  const view = params.get("c") ?? "";
  const tag = params.get("tag") ?? "";
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<Sort>("newest");
  const [editing, setEditing] = useState<LinkItem | "new" | null>(shared ? "new" : null);
  const [editingCol, setEditingCol] = useState<LinkCollection | "new" | null>(null);
  const [importing, setImporting] = useState(false);
  const [managingTags, setManagingTags] = useState(false);
  const [managingFeeds, setManagingFeeds] = useState(false);
  const feedsOn = usePluginOn("links-rss");
  const archiveOn = usePluginOn("links-archief");
  const checkOn = usePluginOn("links-controle");
  const shareOn = usePluginOn("links-delen");
  const linkwardenOn = usePluginOn("links-linkwarden");
  const marksOn = usePluginOn("links-markeringen");
  const marking = marksOn && view === "markeringen";
  const dupesOn = usePluginOn("links-dubbels");
  const doubles = dupesOn && view === "dubbels";
  // Backlog 252: Lijst of Kaarten (plugin links-kaarten).
  const cardsOn = usePluginOn("links-kaarten");
  const [layout, setLayout] = useLinkLayout();
  const cards = cardsOn && layout === "kaarten";
  // Backlog 253: een pdf of afbeelding bewaren (Link toevoegen > Bestand, of op Links slepen).
  const filesOn = usePluginOn("links-bestanden");
  const [fileMode, setFileMode] = useState(false);
  const [dropped, setDropped] = useState<File | null>(null);
  // Backlog 258: de leeslijst (plugin links-leeslijst), ?c=leeslijst en ?c=gelezen.
  const readingOn = usePluginOn("links-leeslijst");
  const readView = readingOn ? readingViewOf(view) : undefined;
  const readCounts = useReadingSummary(readingOn);
  // De link die in het leesvenster vanzelf gelezen werd (je las tot het einde).
  const [autoRead, setAutoRead] = useState<string | null>(null);
  // Backlog 260: collecties delen met gebruikers en teams (plugin links-samenwerken), ?c=gedeeld:<id>.
  const collabOn = usePluginOn("links-samenwerken");
  const sharedId = collabOn ? sharedIdOf(view) : null;
  const collab = useCollabCollections(collabOn);
  const people = useSharing(collabOn);
  const [membersOpen, setMembersOpen] = useState(false);
  const t = useT();
  const [markColor, setMarkColor] = useState<LinkHighlightColor | "">("");
  // De markering die getoond moet worden als de kopie opengaat (vanuit Links > Markeringen).
  const [focusMark, setFocusMark] = useState<string | null>(null);
  const [sharing, setSharing] = useState(false);
  const [linkwardenOpen, setLinkwardenOpen] = useState(false);
  const checks = useCheckSummary(checkOn);
  const [managingArchive, setManagingArchive] = useState(false);
  const [reading, setReading] = useState<LinkItem | null>(null);
  const [shot, setShot] = useState<LinkItem | null>(null);
  // Selecteren (backlog 210): aanvinken, met Shift een reeks; een ander filter begint opnieuw.
  const [picking, setPicking] = useState(false);
  const [picked, setPicked] = useState<Set<string>>(() => new Set());
  const anchor = useRef<string | null>(null);
  useEffect(() => {
    setPicked(new Set());
    anchor.current = null;
  }, [view, tag, q, sort]);
  // Snelkiezer (Ctrl+O, backlog 170): de compacte lijst pas ophalen als hij opengaat.
  const [switcherOpen, setSwitcherOpen] = useState(false);
  const [recent, setRecent] = useState<string[]>(() => recentLinks.load());
  const quick = useQuery({
    queryKey: ["links", "quick"],
    queryFn: () => api.get<QuickLinks>("/api/v1/links/quick"),
    enabled: switcherOpen,
    staleTime: 60_000,
  });
  const markOpened = (id: string) => setRecent((r) => recentLinks.push(id, r));
  const openLink = (link: QuickLink) => {
    const url = link.file ? `/api/v1/links/${link.id}/archives/${link.file}` : openableUrl(link.url);
    if (!url) return;
    window.open(url, "_blank", "noopener,noreferrer");
    markOpened(link.id);
  };
  const dialogOpen =
    editing !== null ||
    editingCol !== null ||
    importing ||
    managingTags ||
    managingFeeds ||
    managingArchive ||
    sharing ||
    membersOpen ||
    linkwardenOpen ||
    reading !== null ||
    shot !== null;
  const onKey = useRef<(e: KeyboardEvent) => void>(() => {});
  onKey.current = (e: KeyboardEvent) => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.key.toLowerCase() !== "o") return;
    if (switcherOpen) e.preventDefault(); // niet het bestandsvenster van de browser
    if (switcherOpen || dialogOpen) return;
    e.preventDefault();
    setSwitcherOpen(true);
  };
  useEffect(() => {
    const handler = (e: KeyboardEvent) => onKey.current(e);
    window.addEventListener("keydown", handler);
    return () => window.removeEventListener("keydown", handler);
  }, []);

  const collections = useQuery({
    queryKey: ["links", "collections"],
    queryFn: () => api.get<LinkCollection[]>("/api/v1/links/collections"),
  });
  const tags = useQuery({ queryKey: ["links", "tags"], queryFn: () => api.get<LinkTag[]>("/api/v1/links/tags") });
  const filters = {
    q,
    sort,
    tag,
    collection_id: view && !SPECIAL_VIEWS.has(view) && !view.startsWith(SHARED_PREFIX) ? view : undefined,
    unsorted: view === "unsorted" ? true : undefined,
    pinned: view === "pinned" ? true : undefined,
    broken: view === "broken" ? true : undefined,
    reading: readView,
  };
  const feed = useInfiniteQuery({
    queryKey: ["links", "list", filters],
    initialPageParam: 0,
    queryFn: ({ pageParam }) => api.get<LinkPage>("/api/v1/links", { ...filters, limit: LIMIT, offset: pageParam }),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + LIMIT : undefined),
    enabled: !marking && !sharedId,
  });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["links"] });

  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) =>
      api.patch<LinkItem>(`/api/v1/links/${id}`, body),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/api/v1/links/${id}`),
    onSuccess: refresh,
  });
  // Leeslijst: enkel de lijsten en het getal opnieuw (niet de leesbare kopie die open staat).
  const changeReading = useMutation({
    mutationFn: ({ id, change }: { id: string; change: ReadingChange; auto?: boolean }) => putReading(id, change),
    onSuccess: (link, vars) => {
      setReading((open) => (open && open.id === link.id ? link : open));
      setAutoRead(vars.auto ? link.id : null);
      void qc.invalidateQueries({ queryKey: ["links", "list"] });
      void qc.invalidateQueries({ queryKey: ["links", "reading"] });
    },
  });
  const readingBusy = (id: string) => changeReading.isPending && changeReading.variables?.id === id;
  // Links > Markeringen: de kopie van die link openen, op de markering.
  const openMark = useMutation({
    mutationFn: (h: LinkHighlightFound) => api.get<LinkItem>(`/api/v1/links/${h.link_id}`),
    onSuccess: (link, h) => {
      setFocusMark(h.id);
      setReading(link);
    },
  });

  const cols = collections.data ?? NO_COLLECTIONS;
  const tree = useMemo(() => flatten(cols), [cols]);
  const colById = useMemo(() => new Map(cols.map((c) => [c.id, c])), [cols]);
  // Plugin links-bladwijzerbalk: in de collectie van de balk (of een map erin) standaard de volgorde van de balk.
  const barIds = useMemo(() => {
    const bar = cols.find((c) => c.browser_bar);
    return bar ? descendants(cols, bar.id) : new Set<string>();
  }, [cols]);
  const inBar = barIds.has(view);
  useEffect(() => {
    if (inBar) setSort("bar");
    else setSort((s) => (s === "bar" ? "newest" : s));
  }, [inBar]);
  const items = feed.data?.pages.flatMap((p) => p.items) ?? [];
  const order = items.map((l) => l.id);
  const total = feed.data?.pages[0]?.total ?? 0;
  const current = colById.get(view);

  const go = (c: string, t = "") => {
    const next = new URLSearchParams();
    if (c) next.set("c", c);
    if (t) next.set("tag", t);
    setParams(next, { replace: true });
  };

  const title = current
    ? current.name
    : view === "unsorted"
      ? tx("linksUi.links.withoutCollection")
      : view === "pinned"
        ? tx("linksUi.links.pinned")
        : view === "broken"
          ? tx("linksUi.links.broken")
          : readView
            ? t(readView === "later" ? "links.reading.title" : "links.reading.readTitle")
            : marking
            ? tx("linksUi.links.highlights")
            : doubles
              ? t("links.duplicates.title")
              : tx("linksUi.links.allLinks");

  const path = (c: LinkCollection | undefined): string => {
    const parts: string[] = [];
    let node = c;
    while (node && parts.length < 10) {
      parts.unshift(node.name);
      node = node.parent_id ? colById.get(node.parent_id) : undefined;
    }
    return parts.join(" / ");
  };

  const closeEditing = () => {
    setEditing(null);
    setShared(null);
    setFileMode(false);
    setDropped(null);
  };
  // Een bestand op Links slepen opent Link toevoegen > Bestand met dat bestand; in dat venster kiest slepen
  // een ander bestand (anders opent de browser het bestand zelf en ben je het venster kwijt).
  const fileDialog = editing === "new" && filesOn && fileMode;
  const dropFiles = filesOn && ((!dialogOpen && !switcherOpen) || fileDialog);
  const onDragOver = (e: ReactDragEvent) => {
    if (dropFiles && e.dataTransfer.types.includes("Files")) e.preventDefault();
  };
  const onDrop = (e: ReactDragEvent) => {
    const file = dropFiles ? e.dataTransfer.files[0] : undefined;
    if (!file) return;
    e.preventDefault();
    setDropped(file);
    setFileMode(true);
    setEditing("new");
  };

  return (
    <div className="links-app" onDragOver={onDragOver} onDrop={onDrop}>
      <aside className="notes-side" aria-label={tx("linksUi.links.listsAndFilters")}>
        <input
          className="search notes-search"
          placeholder={marking ? tx("linksUi.links.searchInHighlights") : tx("linksUi.links.searchInLinks")}
          aria-label={marking ? tx("linksUi.links.searchInHighlights") : tx("linksUi.links.searchInLinks")}
          title={tx("linksUi.links.ctrlOOOpenLink")}
          value={q}
          onChange={(e) => setQ(e.target.value)}
        />
        <div className="notes-side-actions">
          <button className="btn btn-primary" onClick={() => setEditing("new")}>
            {tx("linksUi.links.addLink")}
          </button>
          <button className="btn" onClick={() => setEditingCol("new")}>
            {tx("linksUi.links.collection")}
          </button>
        </div>
        <ul className="tree">
          <li>
            <button className={`tree-item${view === "" && !tag ? " active" : ""}`} onClick={() => go("")}>
              <span>{tx("linksUi.links.allLinks")}</span>
            </button>
          </li>
          <li>
            <button className={`tree-item${view === "pinned" ? " active" : ""}`} onClick={() => go("pinned")}>
              <span>{tx("linksUi.links.pinned2")}</span>
            </button>
          </li>
          {readingOn && (
            <li>
              <button
                className={`tree-item${readView ? " active" : ""}`}
                onClick={() => go("leeslijst")}
                title={t("links.reading.sideHint")}
              >
                <span>{t("links.reading.side")}</span>
                <span className="count">{readCounts?.later || ""}</span>
              </button>
            </li>
          )}
          <li>
            <button className={`tree-item${view === "unsorted" ? " active" : ""}`} onClick={() => go("unsorted")}>
              <span>{tx("linksUi.links.withoutCollection")}</span>
            </button>
          </li>
          {checkOn && (
            <li>
              <button
                className={`tree-item${view === "broken" ? " active" : ""}`}
                onClick={() => go("broken")}
                title={tx("linksUi.links.linksThatNoLongerAnswer")}
              >
                <span>{tx("linksUi.links.broken")}</span>
                <span className="count">{checks?.kapot || ""}</span>
              </button>
            </li>
          )}
          {marksOn && (
            <li>
              <button
                className={`tree-item${marking ? " active" : ""}`}
                onClick={() => go("markeringen")}
                title={tx("linksUi.links.whatYouHighlightedInThe")}
              >
                <span>{tx("linksUi.links.highlights")}</span>
              </button>
            </li>
          )}
          {dupesOn && (
            <li>
              <button
                className={`tree-item${doubles ? " active" : ""}`}
                onClick={() => go("dubbels")}
                title={t("links.duplicates.sideHint")}
              >
                <span>{t("links.duplicates.side")}</span>
              </button>
            </li>
          )}
        </ul>
        <div className="side-label">{tx("linksUi.links.collections")}</div>
        {collections.isLoading ? (
          <Loading />
        ) : tree.length === 0 ? (
          <p className="muted small">{tx("linksUi.links.noCollectionsYet")}</p>
        ) : (
          <ul className="tree">
            {tree.map(({ col, depth }) => (
              <li key={col.id}>
                <button
                  className={`tree-item link-col depth-${Math.min(depth, 6)}${view === col.id ? " active" : ""}`}
                  onClick={() => go(col.id)}
                  title={col.description || col.name}
                >
                  <span className="truncate">
                    <svg className="link-dot" viewBox="0 0 10 10" aria-hidden="true">
                      <circle cx="5" cy="5" r="5" fill={col.color} />
                    </svg>
                    {col.name}
                    {col.browser_bar && <span className="muted"> · {tx("linksUi.links.bookmarksBar")}</span>}
                  </span>
                  <span className="count">{col.link_count || ""}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
        {collabOn && (
          <SharedSide items={collab.data ?? []} active={sharedId} onPick={(id) => go(SHARED_PREFIX + id)} />
        )}
        <div className="side-label row">
          <span>Tags</span>
          {!!tags.data?.length && (
            <button className="btn-link small" onClick={() => setManagingTags(true)}>
              {tx("linksUi.links.manage")}
            </button>
          )}
        </div>
        <div className="row wrap">
          {tags.data?.map((t) => (
            <button
              key={t.id}
              className={`chip${tag === t.name ? " active" : ""}`}
              onClick={() => go(view, tag === t.name ? "" : t.name)}
            >
              #{t.name} <span className="muted">{t.link_count}</span>
            </button>
          ))}
          {tags.data?.length === 0 && <span className="muted small">{tx("linksUi.links.noTagsYet")}</span>}
        </div>
        <div className="notes-side-foot">
          <button className="btn btn-ghost" onClick={() => setImporting(true)}>
            {tx("linksUi.links.import")}
          </button>
          <a className="btn btn-ghost" href="/api/v1/links/export" download>
            {tx("linksUi.links.export")}
          </a>
          {feedsOn && (
            <button className="btn btn-ghost" onClick={() => setManagingFeeds(true)}>
              RSS-feeds
            </button>
          )}
          {archiveOn && (
            <button className="btn btn-ghost" onClick={() => setManagingArchive(true)}>
              {tx("linksUi.links.readableCopies")}
            </button>
          )}
          {shareOn && (
            <button className="btn btn-ghost" onClick={() => setSharing(true)}>
              {tx("linksUi.links.sharedLinks")}
            </button>
          )}
          {linkwardenOn && (
            <button className="btn btn-ghost" onClick={() => setLinkwardenOpen(true)}>
              {t("links.linkwarden.button")}
            </button>
          )}
        </div>
      </aside>

      {sharedId ? (
        <section className="links-main" data-focus-box>
          <Suspense fallback={<Loading />}>
            <SharedView
              id={sharedId}
              all={collab.data ?? []}
              loading={collab.isLoading}
              q={q}
              onPick={(id) => go(SHARED_PREFIX + id)}
              onLeft={() => go("")}
            />
          </Suspense>
        </section>
      ) : (
      <section className="links-main" data-focus-box>
        <header className="page-header">
          <div>
            <h1>{title}</h1>
            <p className="muted">
              {current ? (
                <>
                  {path(current) !== current.name && <span>{path(current)} · </span>}
                  {current.description}
                </>
              ) : view === "" && !q && !tag ? (
                tx("linksUi.links.totalLinksInColscountCollections", { total, colsCount: cols.length })
              ) : view === "broken" && !q && !tag ? (
                summaryText(checks)
              ) : readView ? (
                t(readView === "later" ? "links.reading.intro" : "links.reading.readIntro")
              ) : marking ? (
                tx("linksUi.links.whatYouHighlightedInThe2")
              ) : doubles ? (
                t("links.duplicates.intro")
              ) : null}
              {tag && (
                <>
                  {" "}
                  {tx("linksUi.links.withTag")} <Badge tone="info">#{tag}</Badge>{" "}
                  <button className="btn-link small" onClick={() => go(view)}>
                    {tx("linksUi.links.clear")}
                  </button>
                </>
              )}
            </p>
          </div>
          <div className="actions">
            {marking && (
              <select
                value={markColor}
                onChange={(e) => setMarkColor(e.target.value as LinkHighlightColor | "")}
                aria-label={tx("linksUi.links.color")}
              >
                <option value="">{tx("linksUi.links.allColors")}</option>
                {HL_COLORS.map((c) => (
                  <option key={c} value={c}>
                    {HL_LABELS[c]}
                  </option>
                ))}
              </select>
            )}
            {readView && (
              <span className="row link-layout" role="group" aria-label={t("links.reading.tabs")}>
                <button
                  className={readView === "later" ? "btn btn-primary" : "btn"}
                  aria-pressed={readView === "later"}
                  onClick={() => go("leeslijst", tag)}
                >
                  {t("links.reading.tabLater")}
                </button>
                <button
                  className={readView === "read" ? "btn btn-primary" : "btn"}
                  aria-pressed={readView === "read"}
                  onClick={() => go("gelezen", tag)}
                >
                  {t("links.reading.tabRead")}
                </button>
              </span>
            )}
            {current && (
              <button className="btn" onClick={() => setEditingCol(current)}>
                {tx("linksUi.links.editCollection")}
              </button>
            )}
            {current && shareOn && (
              <button className="btn" onClick={() => setSharing(true)}>
                {tx("linksUi.links.share")}
              </button>
            )}
            {current && collabOn && (
              <button className="btn" onClick={() => setMembersOpen(true)}>
                {people?.members[current.id]
                  ? t("links.members.buttonCount", { count: people.members[current.id] })
                  : t("links.members.button")}
              </button>
            )}
            {!marking && !doubles && (
              <>
                {cardsOn && (
                  <span className="row link-layout" role="group" aria-label={t("links.layout.label")}>
                    <button
                      className={cards ? "btn" : "btn btn-primary"}
                      aria-pressed={!cards}
                      onClick={() => setLayout("lijst")}
                    >
                      {t("links.layout.list")}
                    </button>
                    <button
                      className={cards ? "btn btn-primary" : "btn"}
                      aria-pressed={cards}
                      onClick={() => setLayout("kaarten")}
                    >
                      {t("links.layout.cards")}
                    </button>
                  </span>
                )}
                <button
                  className={picking ? "btn btn-primary" : "btn"}
                  aria-pressed={picking}
                  onClick={() => {
                    setPicking(!picking);
                    setPicked(new Set());
                    anchor.current = null;
                  }}
                >
                  {tx("linksUi.links.select")}
                </button>
                <select value={sort} onChange={(e) => setSort(e.target.value as Sort)} aria-label={tx("linksUi.links.sort")}>
                  <option value="newest">{tx("linksUi.links.newestFirst")}</option>
                  <option value="oldest">{tx("linksUi.links.oldestFirst")}</option>
                  <option value="name">{tx("linksUi.links.nameAZ")}</option>
                  <option value="name_desc">{tx("linksUi.links.nameZA")}</option>
                  {inBar && <option value="bar">{tx("linksUi.links.barOrder")}</option>}
                </select>
              </>
            )}
          </div>
        </header>
        {doubles ? (
          <Suspense fallback={<Loading />}>
            <DuplicatesView
              q={q}
              collectionPath={(id) => (id ? path(colById.get(id)) : "")}
              onChanged={refresh}
            />
          </Suspense>
        ) : marking ? (
          <>
            <ErrorBox error={openMark.error} />
            <Suspense fallback={<Loading />}>
              <HighlightSearch
                q={q}
                color={markColor}
                opening={openMark.isPending ? (openMark.variables?.id ?? null) : null}
                onOpen={(h) => openMark.mutate(h)}
              />
            </Suspense>
          </>
        ) : (
          <>
        {picking && (
          <Suspense fallback={null}>
            <LinkBulkBar
              picked={items.filter((l) => picked.has(l.id)).map((l) => l.id)}
              loaded={items.length}
              total={total}
              tree={tree}
              tags={tags.data ?? []}
              readingOn={readingOn}
              onPickAll={(all) => setPicked(new Set(all ? items.map((l) => l.id) : []))}
              onDone={() => {
                setPicked(new Set());
                anchor.current = null;
                refresh();
              }}
            />
          </Suspense>
        )}
        <ErrorBox error={feed.error ?? update.error ?? remove.error ?? changeReading.error} />
        {feed.isLoading ? (
          <Loading />
        ) : items.length === 0 ? (
          <Empty>
            {readView && !q && !tag
              ? t(readView === "later" ? "links.reading.emptyLater" : "links.reading.emptyRead")
              : view === "broken" && !q && !tag
              ? tx("linksUi.links.noBrokenLinksFound")
              : q || tag || view
              ? tx("linksUi.links.noLinksFound")
              : tx("linksUi.links.noLinksYetAddOne")}
          </Empty>
        ) : (
          <>
            <p className="muted small">{total} links</p>
            <ul className={cards ? "link-list link-cards" : "link-list"}>
              {items.map((l) => {
                const col = l.collection_id ? colById.get(l.collection_id) : undefined;
                // Een link zonder adres is een bewaard bestand (backlog 253): de titel opent het.
                const file = fileOf(l);
                const kinds = l.archives.map((a) => a.kind).filter((k) => k !== "preview" && k !== file?.kind);
                return (
                  <li key={l.id} className={picking ? "link-row picking" : "link-row"}>
                    {picking && (
                      <input
                        type="checkbox"
                        className="link-pick"
                        aria-label={tx("linksUi.links.selectV", { v: l.name || l.url })}
                        checked={picked.has(l.id)}
                        onChange={(e) => {
                          const shift = "shiftKey" in e.nativeEvent && (e.nativeEvent as MouseEvent).shiftKey;
                          setPicked(toggleSelection(order, picked, l.id, anchor.current, shift));
                          anchor.current = l.id;
                        }}
                      />
                    )}
                    {cards ? (
                      <LinkThumb link={l} url={(kind) => archiveUrl(l, kind)} host={file ? "" : hostOf(l.url)} />
                    ) : file ? (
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
                        href={file ? archiveUrl(l, file.kind) : l.url}
                        target="_blank"
                        rel="noreferrer noopener"
                        onClick={() => markOpened(l.id)}
                        onAuxClick={(e) => e.button === 1 && markOpened(l.id)}
                      >
                        {l.name || l.url}
                      </a>
                      <div className="muted small truncate-line">
                        {file ? `${fileLabel(file)} · ${formatSize(file.size)}` : hostOf(l.url)}
                        {col && view !== col.id && (
                          <>
                            {" · "}
                            <button className="btn-link small" onClick={() => go(col.id)}>
                              {col.name}
                            </button>
                          </>
                        )}
                        {" · "}
                        {formatDate(l.created_at)}
                      </div>
                      {l.description && <div className="link-desc">{l.description}</div>}
                      {l.snippet && <LinkSnippet parts={l.snippet} />}
                      {marksOn && l.highlight_match && (
                        <HighlightMatch
                          match={l.highlight_match}
                          onOpen={
                            kinds.includes("readable")
                              ? () => {
                                  setFocusMark(l.highlight_match?.id ?? null);
                                  setReading(l);
                                }
                              : undefined
                          }
                        />
                      )}
                      <div className="row wrap">
                        {l.tags.map((t) => (
                          <button key={t} className="chip" onClick={() => go(view, t)}>
                            #{t}
                          </button>
                        ))}
                        {kinds.map((k) =>
                          k === "readable" ? (
                            <button key={k} className="chip chip-archive" onClick={() => setReading(l)}>
                              {archiveLabels[k]}
                              {marksOn && !!l.highlight_count && ` · ${countLabel(l.highlight_count)}`}
                            </button>
                          ) : k === "screenshot" ? (
                            <button key={k} className="chip chip-archive" onClick={() => setShot(l)}>
                              {archiveLabels[k]}
                            </button>
                          ) : (
                            <a
                              key={k}
                              className="chip chip-archive"
                              href={archiveUrl(l, k)}
                              target="_blank"
                              rel="noreferrer noopener"
                            >
                              {archiveLabels[k]}
                            </a>
                          ),
                        )}
                        {file && (
                          <a className="chip chip-archive" href={archiveUrl(l, file.kind, true)}>
                            {t("links.file.download")}
                          </a>
                        )}
                        {archiveOn && !file && !kinds.includes("readable") && (
                          <SaveCopyChip link={l} onSaved={refresh} />
                        )}
                        {checkOn && l.check_status === "kapot" && (
                          <BrokenChip link={l} onChecked={refresh} inBrokenList={view === "broken"} />
                        )}
                      </div>
                    </div>
                    <div className="link-actions">
                      <button
                        className={`btn-icon${l.pinned ? " pinned" : ""}`}
                        title={l.pinned ? tx("linksUi.links.unpin") : tx("linksUi.links.pin")}
                        aria-label={l.pinned ? tx("linksUi.links.unpin") : tx("linksUi.links.pin")}
                        onClick={() => update.mutate({ id: l.id, body: { pinned: !l.pinned } })}
                      >
                        {l.pinned ? "★" : "☆"}
                      </button>
                      {readingOn && (
                        <ReadingButtons
                          link={l}
                          busy={readingBusy(l.id)}
                          onChange={(change) => changeReading.mutate({ id: l.id, change })}
                        />
                      )}
                      <button className="btn btn-ghost" onClick={() => setEditing(l)}>
                        {tx("linksUi.links.edit")}
                      </button>
                      <button
                        className="btn btn-ghost btn-danger-text"
                        onClick={() => {
                          if (confirm(tx("linksUi.links.deleteV", { v: l.name || l.url }))) remove.mutate(l.id);
                        }}
                      >
                        {tx("linksUi.links.delete")}
                      </button>
                    </div>
                  </li>
                );
              })}
            </ul>
            {feed.hasNextPage && (
              <div className="pager">
                <button className="btn" onClick={() => void feed.fetchNextPage()} disabled={feed.isFetchingNextPage}>
                  {tx("linksUi.links.loadMore")}
                </button>
              </div>
            )}
          </>
        )}
          </>
        )}
      </section>
      )}

      <Modal title={editing === "new" ? tx("linksUi.links.addLink") : tx("linksUi.links.editLink")} open={editing !== null} onClose={closeEditing}>
        {editing === "new" && filesOn && (
          <div className="row link-layout link-kind" role="group" aria-label={t("links.file.kind")}>
            <button
              type="button"
              className={fileMode ? "btn" : "btn btn-primary"}
              aria-pressed={!fileMode}
              onClick={() => setFileMode(false)}
            >
              {t("links.file.address")}
            </button>
            <button
              type="button"
              className={fileMode ? "btn btn-primary" : "btn"}
              aria-pressed={fileMode}
              onClick={() => setFileMode(true)}
            >
              {t("links.file.file")}
            </button>
          </div>
        )}
        {fileDialog ? (
          <Suspense fallback={<Loading />}>
            <FileForm
              key={dropped ? `${dropped.name}:${dropped.size}:${dropped.lastModified}` : ""}
              tree={tree}
              defaultCollection={current?.id ?? null}
              initialFile={dropped}
              onDone={() => {
                closeEditing();
                refresh();
              }}
            />
          </Suspense>
        ) : (
          editing !== null && (
            <LinkForm
              link={editing === "new" ? null : editing}
              initial={editing === "new" ? shared : null}
              readingOn={readingOn}
              tree={tree}
              defaultCollection={current?.id ?? null}
              onDone={() => {
                closeEditing();
                refresh();
              }}
            />
          )
        )}
      </Modal>
      <Modal
        title={editingCol === "new" ? tx("linksUi.links.newCollection") : tx("linksUi.links.editCollection")}
        open={editingCol !== null}
        onClose={() => setEditingCol(null)}
      >
        {editingCol !== null && (
          <CollectionForm
            col={editingCol === "new" ? null : editingCol}
            cols={cols}
            tree={tree}
            defaultParent={editingCol === "new" ? (current?.id ?? null) : null}
            onDone={(deleted) => {
              setEditingCol(null);
              if (deleted) go("");
              refresh();
            }}
          />
        )}
      </Modal>
      <LinkSwitcher
        open={switcherOpen}
        links={quick.data?.items ?? []}
        loading={quick.isLoading}
        truncated={quick.data?.truncated ?? false}
        collections={cols}
        recent={recent}
        onOpen={openLink}
        onClose={() => setSwitcherOpen(false)}
      />
      <Modal title={t("links.import.title")} open={importing} onClose={() => setImporting(false)} wide>
        {importing && (
          <Suspense fallback={<Loading />}>
            <ImportForm onImported={refresh} />
          </Suspense>
        )}
      </Modal>
      <Modal title={tx("linksUi.links.rssFeedsTitle")} open={managingFeeds} onClose={() => setManagingFeeds(false)} wide>
        {managingFeeds && (
          <Suspense fallback={<Loading />}>
            <FeedManager collections={tree} defaultCollection={current?.id ?? null} onChanged={refresh} />
          </Suspense>
        )}
      </Modal>
      <Modal title={tx("linksUi.links.shareCollections")} open={sharing} onClose={() => setSharing(false)} wide>
        {sharing && (
          <Suspense fallback={<Loading />}>
            <ShareManager collections={tree} defaultCollection={current?.id ?? null} />
          </Suspense>
        )}
      </Modal>
      <Modal
        title={t("links.members.title", { name: current?.name ?? "" })}
        open={membersOpen && !!current}
        onClose={() => setMembersOpen(false)}
        wide
      >
        {membersOpen && current && (
          <Suspense fallback={<Loading />}>
            <MembersDialog collection={current} />
          </Suspense>
        )}
      </Modal>
      <Modal title={t("links.linkwarden.title")} open={linkwardenOpen} onClose={() => setLinkwardenOpen(false)} wide>
        {linkwardenOpen && (
          <Suspense fallback={<Loading />}>
            <LinkwardenKeys />
          </Suspense>
        )}
      </Modal>
      <Modal title={tx("linksUi.links.manageTags")} open={managingTags} onClose={() => setManagingTags(false)}>
        <TagManager tags={tags.data ?? []} onChanged={refresh} />
      </Modal>
      <Modal title={tx("linksUi.links.readableCopies")} open={managingArchive} onClose={() => setManagingArchive(false)}>
        {managingArchive && (
          <Suspense fallback={<Loading />}>
            <ArchiveSettings feedsOn={feedsOn} onChanged={refresh} />
          </Suspense>
        )}
      </Modal>
      <Modal
        title={reading?.name || tx("linksUi.links.readableVersion")}
        open={reading !== null}
        onClose={() => {
          setReading(null);
          setFocusMark(null);
          setAutoRead(null);
        }}
        wide
      >
        {reading && (
          <Suspense fallback={<Loading />}>
            <Readable
              link={reading}
              marksOn={marksOn}
              focusMark={focusMark}
              // Backlog 258: tot het einde gelezen = gelezen (niet als je kwam voor een markering).
              onReadToEnd={
                readingOn && !reading.read_at && !focusMark
                  ? () => changeReading.mutate({ id: reading.id, change: { read: true }, auto: true })
                  : undefined
              }
              actions={
                archiveOn || readingOn
                  ? (doc) => (
                      <>
                        {readingOn && (
                          <ReadingStatus
                            link={reading}
                            auto={autoRead === reading.id}
                            busy={readingBusy(reading.id)}
                            onChange={(change) => changeReading.mutate({ id: reading.id, change })}
                          />
                        )}
                        {archiveOn && (
                          <CopyActions
                            link={reading}
                            savedAt={doc?.savedAt}
                            truncated={doc?.truncated}
                            onChanged={(l) => {
                              setReading(l);
                              refresh();
                            }}
                          />
                        )}
                      </>
                    )
                  : undefined
              }
            />
          </Suspense>
        )}
      </Modal>
      <Modal title={shot?.name || "Screenshot"} open={shot !== null} onClose={() => setShot(null)} wide>
        {shot && (
          <div className="stack">
            <img className="link-shot" src={archiveUrl(shot, "screenshot")} alt={tx("linksUi.links.screenshotOfUrl", { url: shot.url })} />
            <a className="btn" href={archiveUrl(shot, "screenshot", true)}>
              {tx("linksUi.links.download")}
            </a>
          </div>
        )}
      </Modal>
    </div>
  );
}

function CollectionSelect({
  tree,
  value,
  onChange,
  exclude,
  emptyLabel,
}: {
  tree: TreeNode[];
  value: string;
  onChange: (v: string) => void;
  exclude?: Set<string>;
  emptyLabel: string;
}) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{emptyLabel}</option>
      {tree
        .filter(({ col }) => !exclude?.has(col.id))
        .map(({ col, depth }) => (
          <option key={col.id} value={col.id}>
            {"  ".repeat(depth) + col.name}
          </option>
        ))}
    </select>
  );
}

function LinkForm({
  link,
  initial,
  readingOn = false,
  tree,
  defaultCollection,
  onDone,
}: {
  link: LinkItem | null;
  /** Ingevuld met wat er gedeeld werd (Delen > VaultX). */
  initial?: SharedLink | null;
  /** Plugin links-leeslijst (backlog 258): een nieuwe link meteen op de leeslijst. */
  readingOn?: boolean;
  tree: TreeNode[];
  defaultCollection: string | null;
  onDone: () => void;
}) {
  const t = useT();
  // Een bewaard bestand (backlog 253) heeft geen adres nodig; leeg = niets aan het adres veranderen.
  const isFile = !!link && !link.url;
  const [url, setUrl] = useState(link?.url ?? initial?.url ?? "");
  const [name, setName] = useState(link?.name ?? initial?.name ?? "");
  const [description, setDescription] = useState(link?.description ?? initial?.description ?? "");
  const [collection, setCollection] = useState(link ? (link.collection_id ?? "") : (defaultCollection ?? ""));
  const [tagText, setTagText] = useState(link?.tags.join(", ") ?? "");
  const [pinned, setPinned] = useState(link?.pinned ?? false);
  const [readLater, setReadLater] = useState(false);
  const save = useMutation({
    mutationFn: (target: string) => {
      const body = {
        ...(target || !isFile ? { url: target } : {}),
        name,
        description,
        collection_id: collection || null,
        tags: tagText
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        pinned,
      };
      if (link) return api.patch<LinkItem>(`/api/v1/links/${link.id}`, body);
      return api.post<LinkItem>("/api/v1/links", readingOn && readLater ? { ...body, read_later: true } : body);
    },
    onSuccess: onDone,
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    let value = url.trim();
    if (value && !/^[a-z][a-z0-9+.-]*:/i.test(value)) value = `https://${value}`;
    setUrl(value);
    save.mutate(value);
  };
  return (
    <form className="form" onSubmit={submit}>
      {initial && !initial.url && <p className="muted">{t("links.share.noUrl")}</p>}
      <label className="field">
        <span>{isFile ? t("links.file.urlOptional") : "URL"}</span>
        <input
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          onBlur={() => {
            const v = url.trim();
            if (v && !/^[a-z][a-z0-9+.-]*:/i.test(v)) setUrl(`https://${v}`);
          }}
          placeholder="https://"
          required={!isFile}
          // Gedeeld met een adres: geen toetsenbord dat op de gsm het formulier bedekt.
          autoFocus={!initial?.url}
        />
      </label>
      <label className="field">
        <span>{tx("linksUi.links.title")}</span>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder={tx("linksUi.links.emptyTheUrl")} />
      </label>
      <label className="field">
        <span>{tx("linksUi.links.description")}</span>
        <textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} />
      </label>
      <label className="field">
        <span>{tx("linksUi.links.collection")}</span>
        <CollectionSelect tree={tree} value={collection} onChange={setCollection} emptyLabel={tx("linksUi.links.withoutCollection")} />
      </label>
      <label className="field">
        <span>{tx("linksUi.links.tagsCommasBetweenThem")}</span>
        <input value={tagText} onChange={(e) => setTagText(e.target.value)} placeholder="homelab, docs" />
      </label>
      <label className="check">
        <input type="checkbox" checked={pinned} onChange={(e) => setPinned(e.target.checked)} /> {tx("linksUi.links.pin")}
      </label>
      {readingOn && !link && (
        <label className="check">
          <input type="checkbox" checked={readLater} onChange={(e) => setReadLater(e.target.checked)} />{" "}
          {t("links.reading.later")}
        </label>
      )}
      <ErrorBox error={save.error} />
      <div className="form-actions">
        <button className="btn btn-primary" disabled={save.isPending}>
          {link ? tx("linksUi.links.save") : tx("linksUi.links.add")}
        </button>
      </div>
    </form>
  );
}

function CollectionForm({
  col,
  cols,
  tree,
  defaultParent,
  onDone,
}: {
  col: LinkCollection | null;
  cols: LinkCollection[];
  tree: TreeNode[];
  defaultParent: string | null;
  onDone: (deleted?: boolean) => void;
}) {
  const [name, setName] = useState(col?.name ?? "");
  const [description, setDescription] = useState(col?.description ?? "");
  const [color, setColor] = useState(col?.color ?? COLORS[0]);
  const [parent, setParent] = useState(col ? (col.parent_id ?? "") : (defaultParent ?? ""));
  const below = col ? descendants(cols, col.id) : undefined;
  const save = useMutation({
    mutationFn: () => {
      const body = { name, description, color, parent_id: parent || null };
      return col
        ? api.patch<LinkCollection>(`/api/v1/links/collections/${col.id}`, body)
        : api.post<LinkCollection>("/api/v1/links/collections", body);
    },
    onSuccess: () => onDone(),
  });
  const remove = useMutation({
    mutationFn: () => api.delete(`/api/v1/links/collections/${col!.id}`),
    onSuccess: () => onDone(true),
  });
  const inside = below ? cols.filter((c) => below.has(c.id)) : [];
  const linkCount = inside.reduce((n, c) => n + c.link_count, 0);
  return (
    <form
      className="form"
      onSubmit={(e) => {
        e.preventDefault();
        save.mutate();
      }}
    >
      <label className="field">
        <span>{tx("linksUi.links.name")}</span>
        <input value={name} onChange={(e) => setName(e.target.value)} required autoFocus />
      </label>
      <label className="field">
        <span>{tx("linksUi.links.description")}</span>
        <textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} />
      </label>
      <label className="field">
        <span>{tx("linksUi.links.inCollection")}</span>
        <CollectionSelect
          tree={tree}
          value={parent}
          onChange={setParent}
          exclude={below}
          emptyLabel={tx("linksUi.links.topLevel")}
        />
      </label>
      <div className="field">
        <span>{tx("linksUi.links.color")}</span>
        <div className="row wrap">
          {COLORS.map((c) => (
            <button
              type="button"
              key={c}
              className={`color-swatch${color === c ? " active" : ""}`}
              aria-label={c}
              onClick={() => setColor(c)}
            >
              <svg viewBox="0 0 10 10" aria-hidden="true">
                <circle cx="5" cy="5" r="5" fill={c} />
              </svg>
            </button>
          ))}
          <input type="color" value={color} onChange={(e) => setColor(e.target.value)} aria-label={tx("linksUi.links.ownColor")} />
        </div>
      </div>
      <ErrorBox error={save.error ?? remove.error} />
      <div className="form-actions">
        {col && (
          <button
            type="button"
            className="btn btn-danger"
            onClick={() => {
              const extra =
                inside.length > 1 ? tx("linksUi.links.withVSubcollections", { v: inside.length - 1 }) : "";
              if (confirm(tx("linksUi.links.deleteNameExtraAndLinkcount", { name: col.name, extra, linkCount })))
                remove.mutate();
            }}
          >
            {tx("linksUi.links.delete")}
          </button>
        )}
        <button className="btn btn-primary" disabled={save.isPending}>
          {col ? tx("linksUi.links.save") : tx("linksUi.links.create")}
        </button>
      </div>
    </form>
  );
}

function TagManager({ tags, onChanged }: { tags: LinkTag[]; onChanged: () => void }) {
  const rename = useMutation({
    mutationFn: ({ id, name }: { id: string; name: string }) => api.patch(`/api/v1/links/tags/${id}`, { name }),
    onSuccess: onChanged,
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`/api/v1/links/tags/${id}`),
    onSuccess: onChanged,
  });
  return (
    <div className="stack">
      <p className="muted small">{tx("linksUi.links.ifYouRenameATag")}</p>
      <ErrorBox error={rename.error ?? remove.error} />
      <ul className="plain-list">
        {tags.map((t) => (
          <li key={t.id} className="row">
            <span className="grow">
              #{t.name} <span className="muted small">{t.link_count} links</span>
            </span>
            <button
              className="btn btn-ghost"
              onClick={() => {
                const name = prompt(tx("linksUi.links.newName"), t.name);
                if (name && name.trim() && name.trim() !== t.name) rename.mutate({ id: t.id, name: name.trim() });
              }}
            >
              {tx("linksUi.links.rename")}
            </button>
            <button
              className="btn btn-ghost btn-danger-text"
              onClick={() => {
                if (confirm(tx("linksUi.links.deleteTagNameTheLinks", { name: t.name }))) remove.mutate(t.id);
              }}
            >
              {tx("linksUi.links.delete")}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
