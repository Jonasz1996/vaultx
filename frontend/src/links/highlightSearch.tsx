// Links > Markeringen (backlog 240, plugin links-markeringen): alle markeringen, de nieuwste eerst. De
// zoekterm uit de zijbalk zoekt in de gemarkeerde tekst, de notitie en de titel of het adres van de link.

import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { LinkHighlightColor, LinkHighlightFound, LinkHighlightPage } from "../api/types";
import { Empty, ErrorBox, Loading } from "../components/ui";
import { formatDate } from "../format";
import { HIGHLIGHTS } from "./highlightPanel";
import { countLabel } from "./highlights";
import { t } from "../i18n";

const LIMIT = 50;

function host(url: string): string {
  try {
    return new URL(url).hostname;
  } catch {
    return url;
  }
}

export function HighlightSearch({
  q,
  color,
  opening,
  onOpen,
}: {
  q: string;
  color: LinkHighlightColor | "";
  /** De markering waarvan de kopie nu opent. */
  opening: string | null;
  onOpen: (h: LinkHighlightFound) => void;
}) {
  const query = q.trim();
  const feed = useInfiniteQuery({
    queryKey: ["links", "markeringen", "zoeken", query, color],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      api.get<LinkHighlightPage>(HIGHLIGHTS, {
        q: query || undefined,
        color: color || undefined,
        limit: LIMIT,
        offset: pageParam,
      }),
    getNextPageParam: (last) => (last.offset + last.items.length < last.total ? last.offset + LIMIT : undefined),
  });
  const items = feed.data?.pages.flatMap((p) => p.items) ?? [];
  const total = feed.data?.pages[0]?.total ?? 0;

  if (feed.isLoading) return <Loading />;
  return (
    <>
      <ErrorBox error={feed.error} />
      {items.length === 0 ? (
        <Empty>
          {query || color
            ? t("linksUi.highlightSearch.noHighlightsFound")
            : t("linksUi.highlightSearch.noHighlightsYetOpenThe")}
        </Empty>
      ) : (
        <>
          <p className="muted small">{countLabel(total)}</p>
          <ul className="vx-hl-items vx-hl-found" aria-label={t("linksUi.highlightSearch.highlights")}>
            {items.map((h) => (
              <li key={h.id} className={`vx-hl-item vx-hl-edge-${h.color}`}>
                <blockquote className="vx-hl-quote">{h.text}</blockquote>
                {h.note && <p className="vx-hl-note">{h.note}</p>}
                <div className="muted small">
                  {h.link_has_copy ? (
                    <button
                      className="btn-link small"
                      title={t("linksUi.highlightSearch.openInTheReadableCopy")}
                      onClick={() => onOpen(h)}
                      disabled={opening === h.id}
                    >
                      {h.link_name || host(h.link_url)}
                    </button>
                  ) : (
                    <a href={h.link_url} target="_blank" rel="noreferrer noopener">
                      {h.link_name || h.link_url}
                    </a>
                  )}
                  {" · "}
                  {formatDate(h.created_at)}
                  {!h.link_has_copy && t("linksUi.highlightSearch.noReadableCopyAnyMore")}
                </div>
              </li>
            ))}
          </ul>
          {feed.hasNextPage && (
            <div className="pager">
              <button className="btn" onClick={() => void feed.fetchNextPage()} disabled={feed.isFetchingNextPage}>
                {t("linksUi.highlightSearch.loadMore")}
              </button>
            </div>
          )}
        </>
      )}
    </>
  );
}
