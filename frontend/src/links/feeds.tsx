// Links > RSS-feeds (backlog 193, plugin links-rss): feeds volgen per collectie. VaultX haalt ze elk uur op
// en zet nieuwe items als link met tag rss in de collectie; bij het volgen meteen de 5 nieuwste.
// Backlog 272: als OPML importeren (mappen als subcollecties) en exporteren.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { LinkCollection, LinkFeed, LinkFeedCreated } from "../api/types";
import { ErrorBox, Loading } from "../components/ui";
import { formatDate, relative } from "../format";
import { t } from "../i18n";

const FEEDS = "/api/v1/links/feeds";
const MAX_OPML = 1024 * 1024;

export interface OpmlResult {
  added: number;
  skipped: { name: string; reason: string }[];
  collections_created: number;
}

/** Eén zin na het importeren van een OPML-bestand. */
export function opmlNotice(r: OpmlResult, collection: string): string {
  const skipped = r.skipped.length ? t("linksUi.feeds.skippedcountSkippedSeeBelow", { skippedCount: r.skipped.length }) : "";
  if (!r.added) return t("linksUi.feeds.noNewFeedsSkipped", { skipped });
  const feeds = r.added === 1 ? "1 feed" : `${r.added} feeds`;
  const cols = !r.collections_created
    ? ""
    : r.collections_created === 1
      ? t("linksUi.feeds.k1NewCollection")
      : t("linksUi.feeds.collectionsCreatedNewCollections", { collections_created: r.collections_created });
  return (
    t("linksUi.feeds.feedsFollowedInCollectionCols", { feeds, collection, cols }) +
    t("linksUi.feeds.newestItemsSkipped", { skipped })
  );
}

function links(n: number): string {
  return n === 1 ? t("linksUi.feeds.k1NewLink") : t("linksUi.feeds.nNewLinks", { n });
}

/** Eén zin over de stand van een feed: wanneer opgehaald en wat het gaf, of waarom het mislukte. */
export function feedStatus(f: LinkFeed): string {
  if (f.last_error) {
    const next = f.next_check_at ? t("linksUi.feeds.nextAttemptDate", { date: formatDate(f.next_check_at) }) : "";
    return t("linksUi.feeds.failedDateLastErrorNext", { date: relative(f.last_checked_at), last_error: f.last_error, next });
  }
  if (!f.last_ok_at) return t("linksUi.feeds.notFetchedYetThatHappens");
  return t("linksUi.feeds.fetchedDateVAddedTotal", { date: relative(f.last_ok_at), v: links(f.last_added), added_total: f.added_total });
}

export function FeedManager({
  collections,
  defaultCollection,
  onChanged,
}: {
  collections: { col: LinkCollection; depth: number }[];
  defaultCollection: string | null;
  onChanged: () => void;
}) {
  const qc = useQueryClient();
  const feeds = useQuery({ queryKey: ["links", "feeds"], queryFn: () => api.get<LinkFeed[]>(FEEDS) });
  const [url, setUrl] = useState("");
  const [collection, setCollection] = useState(defaultCollection ?? collections[0]?.col.id ?? "");
  const [notice, setNotice] = useState("");
  const nameOf = (id: string) => collections.find((c) => c.col.id === id)?.col.name ?? t("linksUi.feeds.aCollection");
  const done = (text: string) => {
    setNotice(text);
    void qc.invalidateQueries({ queryKey: ["links", "feeds"] });
    onChanged();
  };

  const add = useMutation({
    mutationFn: () => api.post<LinkFeedCreated>(FEEDS, { url, collection_id: collection }),
    onSuccess: (r) => {
      setUrl("");
      done(t("linksUi.feeds.youNowFollowNameV", { name: r.feed.name, v: links(r.added), v2: nameOf(r.feed.collection_id) }));
    },
  });
  const refresh = useMutation({
    mutationFn: (f: LinkFeed) => api.post<LinkFeed>(`${FEEDS}/${f.id}/refresh`, {}),
    onSuccess: (f) => done(`${f.name}: ${feedStatus(f)}`),
  });
  const remove = useMutation({
    mutationFn: (f: LinkFeed) => api.delete(`${FEEDS}/${f.id}`),
    onSuccess: (_, f) => done(t("linksUi.feeds.youNoLongerFollowName", { name: f.name })),
  });

  // Elke nieuwe actie begint zonder de melding of fout van de vorige.
  const start = () => {
    setNotice("");
    add.reset();
    refresh.reset();
    remove.reset();
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    start();
    add.mutate();
  };

  return (
    <div className="stack">
      <p className="small muted">
        {t("linksUi.feeds.vaultxFetchesEveryFeedEvery")} <code>#rss</code> {t("linksUi.feeds.inTheCollectionWithThe")}
      </p>
      {collections.length === 0 ? (
        <p className="small">{t("linksUi.feeds.createACollectionFirstA")}</p>
      ) : (
        <form className="feed-form" onSubmit={submit}>
          <label className="field">
            {t("linksUi.feeds.addressOfTheFeedOr")}
            <input
              type="url"
              required
              value={url}
              placeholder="https://example.com/feed.xml"
              spellCheck={false}
              onChange={(e) => setUrl(e.target.value)}
            />
          </label>
          <label className="field">
            {t("linksUi.feeds.collection")}
            <select value={collection} required onChange={(e) => setCollection(e.target.value)}>
              {collections.map(({ col, depth }) => (
                <option key={col.id} value={col.id}>
                  {"  ".repeat(depth) + col.name}
                </option>
              ))}
            </select>
          </label>
          <button className="btn btn-primary" disabled={add.isPending}>
            {add.isPending ? t("linksUi.feeds.fetching") : t("linksUi.feeds.follow")}
          </button>
        </form>
      )}
      <ErrorBox error={add.error ?? refresh.error ?? remove.error} />
      <p className="small" role="status">
        {notice}
      </p>
      {feeds.isLoading ? (
        <Loading />
      ) : !feeds.data?.length ? (
        <p className="muted small">{t("linksUi.feeds.youDonTFollowAny")}</p>
      ) : (
        <ul className="feed-list" aria-label={t("linksUi.feeds.followedFeeds")}>
          {feeds.data.map((f) => (
            <li key={f.id} className={f.last_error ? "feed-failed" : undefined}>
              <div className="feed-main">
                <strong>{f.name}</strong>
                <span className="small muted truncate" title={f.url}>
                  {nameOf(f.collection_id)} · {f.url}
                </span>
                <span className="small">{feedStatus(f)}</span>
              </div>
              <div className="row">
                <button
                  className="btn"
                  disabled={refresh.isPending}
                  onClick={() => {
                    start();
                    refresh.mutate(f);
                  }}
                >
                  {t("linksUi.feeds.fetchNow")}<span className="sr-only"> ({f.name})</span>
                </button>
                <button
                  className="btn btn-ghost btn-danger-text"
                  onClick={() => {
                    start();
                    remove.mutate(f);
                  }}
                >
                  {t("linksUi.feeds.unfollow")}<span className="sr-only"> ({f.name})</span>
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {collections.length > 0 && (
        <OpmlTools collections={collections} defaultCollection={collection} nameOf={nameOf} onDone={onChanged} />
      )}
    </div>
  );
}

function OpmlTools({
  collections,
  defaultCollection,
  nameOf,
  onDone,
}: {
  collections: { col: LinkCollection; depth: number }[];
  defaultCollection: string;
  nameOf: (id: string) => string;
  onDone: () => void;
}) {
  const qc = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [target, setTarget] = useState(defaultCollection);
  const [folders, setFolders] = useState(true);
  const [result, setResult] = useState<OpmlResult | null>(null);
  const run = useMutation({
    mutationFn: async () => {
      if (!file) throw new Error(t("linksUi.feeds.chooseAnOpmlFileFirst"));
      if (file.size > MAX_OPML) throw new Error(t("linksUi.feeds.theOpmlFileIsBigger"));
      const opml = await file.text();
      return api.post<OpmlResult>(`${FEEDS}/opml`, { opml, collection_id: target, folders });
    },
    onSuccess: (r) => {
      setResult(r);
      void qc.invalidateQueries({ queryKey: ["links", "feeds"] });
      onDone();
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setResult(null);
    run.mutate();
  };
  return (
    <section className="stack" aria-labelledby="opml-title">
      <h3 id="opml-title">{t("linksUi.feeds.fromAnotherReaderOpml")}</h3>
      <p className="small muted">
        {t("linksUi.feeds.exportYourFeedsAsOpml")}
      </p>
      <form className="feed-form" onSubmit={submit}>
        <label className="field">
          {t("linksUi.feeds.opmlFile")}
          <input
            type="file"
            required
            accept=".opml,.xml,text/x-opml,text/xml,application/xml"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </label>
        <label className="field">
          {t("linksUi.feeds.importInto")}
          <select value={target} required onChange={(e) => setTarget(e.target.value)}>
            {collections.map(({ col, depth }) => (
              <option key={col.id} value={col.id}>
                {"  ".repeat(depth) + col.name}
              </option>
            ))}
          </select>
        </label>
        <button className="btn" disabled={run.isPending}>
          {run.isPending ? t("linksUi.feeds.working") : t("linksUi.feeds.import")}
        </button>
      </form>
      <label className="check small">
        <input type="checkbox" checked={folders} onChange={(e) => setFolders(e.target.checked)} />
        {t("linksUi.feeds.keepFoldersFromTheFile")}
      </label>
      <ErrorBox error={run.error} />
      {result && (
        <div className="small" role="status">
          <p>{opmlNotice(result, nameOf(target))}</p>
          {result.skipped.length > 0 && (
            <ul aria-label={t("linksUi.feeds.skippedFeeds")}>
              {result.skipped.map((x, i) => (
                <li key={`${i}-${x.name}`}>
                  {x.name}: {x.reason}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <p className="small">
        <a className="btn btn-ghost" href={`${FEEDS}/opml`} download>
          {t("linksUi.feeds.exportMyFeedsOpml")}
        </a>
      </p>
    </section>
  );
}
