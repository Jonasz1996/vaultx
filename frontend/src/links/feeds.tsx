// Links > RSS-feeds (backlog 193, plugin links-rss): feeds volgen per collectie. VaultX haalt ze elk uur op
// en zet nieuwe items als link met tag rss in de collectie; bij het volgen meteen de 5 nieuwste.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { LinkCollection, LinkFeed, LinkFeedCreated } from "../api/types";
import { ErrorBox, Loading } from "../components/ui";
import { formatDate, relative } from "../format";

const FEEDS = "/api/v1/links/feeds";

function links(n: number): string {
  return n === 1 ? "1 nieuwe link" : `${n} nieuwe links`;
}

/** Eén zin over de stand van een feed: wanneer opgehaald en wat het gaf, of waarom het mislukte. */
export function feedStatus(f: LinkFeed): string {
  if (f.last_error) {
    const next = f.next_check_at ? ` Volgende poging: ${formatDate(f.next_check_at)}.` : "";
    return `Mislukt ${relative(f.last_checked_at)}: ${f.last_error}.${next}`;
  }
  if (!f.last_ok_at) return "Nog niet opgehaald.";
  return `Opgehaald ${relative(f.last_ok_at)}: ${links(f.last_added)}, ${f.added_total} in totaal.`;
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
  const nameOf = (id: string) => collections.find((c) => c.col.id === id)?.col.name ?? "een collectie";
  const done = (text: string) => {
    setNotice(text);
    void qc.invalidateQueries({ queryKey: ["links", "feeds"] });
    onChanged();
  };

  const add = useMutation({
    mutationFn: () => api.post<LinkFeedCreated>(FEEDS, { url, collection_id: collection }),
    onSuccess: (r) => {
      setUrl("");
      done(`Je volgt nu ${r.feed.name}: ${links(r.added)} in ${nameOf(r.feed.collection_id)}.`);
    },
  });
  const refresh = useMutation({
    mutationFn: (f: LinkFeed) => api.post<LinkFeed>(`${FEEDS}/${f.id}/refresh`, {}),
    onSuccess: (f) => done(`${f.name}: ${feedStatus(f)}`),
  });
  const remove = useMutation({
    mutationFn: (f: LinkFeed) => api.delete(`${FEEDS}/${f.id}`),
    onSuccess: (_, f) => done(`Je volgt ${f.name} niet meer; de links blijven staan.`),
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
        VaultX haalt elke feed elk uur op en zet nieuwe items als link met tag <code>#rss</code> in de collectie, met
        de tekst uit de feed om in te zoeken. Bij het volgen komen meteen de 5 nieuwste items. Een link die je
        verwijdert, komt niet terug. Plak het adres van de feed of van de site zelf.
      </p>
      {collections.length === 0 ? (
        <p className="small">Maak eerst een collectie: een feed zet zijn links altijd in een collectie.</p>
      ) : (
        <form className="feed-form" onSubmit={submit}>
          <label className="field">
            Adres van de feed of de site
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
            Collectie
            <select value={collection} required onChange={(e) => setCollection(e.target.value)}>
              {collections.map(({ col, depth }) => (
                <option key={col.id} value={col.id}>
                  {"  ".repeat(depth) + col.name}
                </option>
              ))}
            </select>
          </label>
          <button className="btn btn-primary" disabled={add.isPending}>
            {add.isPending ? "Ophalen…" : "Volgen"}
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
        <p className="muted small">Je volgt nog geen feeds.</p>
      ) : (
        <ul className="feed-list" aria-label="Gevolgde feeds">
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
                  Nu ophalen<span className="sr-only"> ({f.name})</span>
                </button>
                <button
                  className="btn btn-ghost btn-danger-text"
                  onClick={() => {
                    start();
                    remove.mutate(f);
                  }}
                >
                  Niet meer volgen<span className="sr-only"> ({f.name})</span>
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
