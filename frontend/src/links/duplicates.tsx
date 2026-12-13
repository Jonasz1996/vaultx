import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api } from "../api/client";
import type { LinkDuplicateGroup, LinkDuplicates, LinkMergeResult } from "../api/types";
import { Badge, Empty, ErrorBox, Loading } from "../components/ui";
import { moveFocus } from "../focus";
import { formatDate } from "../format";
import { useT } from "../i18n";

/** Backlog 248: de groepen waarin de zoekterm staat (in het adres, de titel of het opgeschoonde adres). */
export function matchingGroups(groups: LinkDuplicateGroup[], q: string): LinkDuplicateGroup[] {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return groups;
  return groups.filter((g) => {
    const text = [g.key, ...g.links.flatMap((l) => [l.url, l.name])].join(" ").toLowerCase();
    return words.every((w) => text.includes(w));
  });
}

/** Wat samenvoegen deed, in één zin. */
export function mergeSummary(r: LinkMergeResult, t: (key: string, vars?: Record<string, string | number>) => string) {
  const parts = [t("links.duplicates.merged", { count: r.removed })];
  if (r.tags_added) parts.push(t("links.duplicates.movedTags", { count: r.tags_added }));
  if (r.highlights_moved) parts.push(t("links.duplicates.movedMarks", { count: r.highlights_moved }));
  if (r.archives_moved) parts.push(t("links.duplicates.movedCopies", { count: r.archives_moved }));
  const text = `${parts.join(", ")}.`;
  return r.remaining ? `${text} ${t("links.duplicates.remaining", { count: r.remaining })}` : text;
}

/**
 * Links > Dubbels (plugin links-dubbels): links die op hetzelfde adres uitkomen, per groep. Je kiest welke
 * link blijft (VaultX stelt er een voor); Samenvoegen zet de tags, markeringen en leesbare kopieën van de
 * andere erbij en verwijdert die. Beide knoppen vragen eerst "Zeker?".
 */
export function DuplicatesView({
  q,
  collectionPath,
  onChanged,
}: {
  q: string;
  collectionPath: (id: string | null) => string;
  onChanged: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const found = useQuery({
    queryKey: ["links-duplicates"],
    queryFn: () => api.get<LinkDuplicates>("/api/v1/links/duplicates"),
  });
  const [chosen, setChosen] = useState<Record<string, string>>({});
  // De groep (of "*" voor alles) die al één klik kreeg: de tweede klik voert uit.
  const [confirm, setConfirm] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const status = useRef<HTMLParagraphElement>(null);
  const root = useRef<HTMLDivElement>(null);
  // Waar de klik vandaan kwam (de groep, of de hele lijst bij Alles samenvoegen).
  const origin = useRef<Element | null>(null);

  const finish = (r: LinkMergeResult) => {
    setDone(mergeSummary(r, t));
    setConfirm(null);
    void qc.invalidateQueries({ queryKey: ["links-duplicates"] });
    onChanged();
    // De groep verdwijnt zodra de lijst terug is: de focus gaat nu al naar de melding, niet straks naar <body>.
    moveFocus(status.current, origin.current);
  };
  const merge = useMutation({
    mutationFn: (g: LinkDuplicateGroup) => {
      const keep = chosen[g.key] ?? g.keep;
      return api.post<LinkMergeResult>("/api/v1/links/duplicates/merge", {
        keep,
        remove: g.links.filter((l) => l.id !== keep).map((l) => l.id),
      });
    },
    onSuccess: finish,
  });
  const mergeAll = useMutation({
    mutationFn: () => api.post<LinkMergeResult>("/api/v1/links/duplicates/merge-all"),
    onSuccess: finish,
  });
  const busy = merge.isPending || mergeAll.isPending;

  if (found.isLoading) return <Loading />;
  if (!found.data) return <ErrorBox error={found.error} />;
  const data = found.data;
  const groups = matchingGroups(data.groups, q);
  const shownLinks = data.groups.reduce((n, g) => n + g.links.length, 0);

  return (
    <div className="link-dupes" ref={root}>
      <p ref={status} className={done ? "good-box" : "sr-only"} role="status" tabIndex={-1}>
        {done ?? ""}
      </p>
      <ErrorBox error={merge.error ?? mergeAll.error} />
      {data.groups.length === 0 ? (
        <Empty>{t("links.duplicates.none")}</Empty>
      ) : (
        <>
          <div className="row wrap link-dupes-head">
            <p className="muted">
              {t("links.duplicates.summary", { count: data.total_groups, links: data.total_links })}{" "}
              {data.truncated && t("links.duplicates.more", { shown: data.groups.length })}
            </p>
            <button
              className={confirm === "*" ? "btn btn-danger" : "btn"}
              disabled={busy}
              onClick={() => {
                origin.current = root.current;
                if (confirm === "*") mergeAll.mutate();
                else setConfirm("*");
              }}
              title={t("links.duplicates.mergeAllHint")}
            >
              {confirm === "*"
                ? t("links.duplicates.mergeAllConfirm", {
                    count: data.groups.length,
                    links: shownLinks - data.groups.length,
                  })
                : t("links.duplicates.mergeAll")}
            </button>
          </div>
          {groups.length === 0 && <Empty>{t("links.duplicates.noMatch")}</Empty>}
          {groups.map((g, index) => {
            const keep = chosen[g.key] ?? g.keep;
            const gone = g.links.length - 1;
            return (
              <section key={g.key} className="card link-dupe" aria-label={t("links.duplicates.group", { key: g.key })}>
                <div className="row wrap link-dupe-head">
                  <code className="small link-dupe-key">{g.key}</code>
                  <button
                    className={confirm === g.key ? "btn btn-danger small" : "btn btn-primary small"}
                    disabled={busy}
                    onClick={(e) => {
                      origin.current = e.currentTarget.closest("section");
                      if (confirm === g.key) merge.mutate(g);
                      else setConfirm(g.key);
                    }}
                  >
                    {confirm === g.key
                      ? t("links.duplicates.mergeConfirm", { count: gone })
                      : t("links.duplicates.merge")}
                  </button>
                </div>
                <fieldset className="link-dupe-links">
                  <legend className="sr-only">{t("links.duplicates.keep")}</legend>
                  {g.links.map((l) => (
                    <label key={l.id} className={`link-dupe-link${l.id === keep ? " keep" : ""}`}>
                      <input
                        type="radio"
                        name={`dupe-${index}`}
                        checked={l.id === keep}
                        onChange={() => {
                          setChosen((c) => ({ ...c, [g.key]: l.id }));
                          setConfirm(null);
                        }}
                      />
                      <span className="link-dupe-body">
                        <span className="link-title">{l.name || l.url}</span>
                        <span className="muted small truncate-line">{l.url}</span>
                        <span className="muted small">
                          {collectionPath(l.collection_id) || t("links.duplicates.noCollection")}
                          {" · "}
                          {formatDate(l.created_at)}
                          {l.pinned && ` · ★ ${t("links.duplicates.pinned")}`}
                        </span>
                        <span className="row wrap">
                          {l.tags.map((tag) => (
                            <span key={tag} className="chip">
                              #{tag}
                            </span>
                          ))}
                          {l.archives.length > 0 && (
                            <span className="chip chip-archive">
                              {t("links.duplicates.copies", { count: l.archives.length })}
                            </span>
                          )}
                          {!!l.highlight_count && (
                            <span className="chip">{t("links.duplicates.marks", { count: l.highlight_count })}</span>
                          )}
                        </span>
                      </span>
                      {l.id === keep ? (
                        <Badge tone="good">{t("links.duplicates.keep")}</Badge>
                      ) : (
                        l.id === g.keep && <Badge tone="info">{t("links.duplicates.suggested")}</Badge>
                      )}
                    </label>
                  ))}
                </fieldset>
              </section>
            );
          })}
        </>
      )}
    </div>
  );
}
