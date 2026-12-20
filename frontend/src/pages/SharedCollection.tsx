import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api/client";
import type { SharedCollection, SharedLink } from "../api/types";
import { linkHost } from "../links/quickOpen";
import { groupShared, sharedHref, shareToken } from "../links/share";
import { locale, t as tx } from "../i18n";

const tag = () => (locale() === "nl" ? "nl-BE" : locale());
const longDate = { format: (d: Date) => new Intl.DateTimeFormat(tag(), { dateStyle: "long" }).format(d) };
const shortDate = { format: (d: Date) => new Intl.DateTimeFormat(tag(), { dateStyle: "medium" }).format(d) };


// Eén oproep per geopende pagina (elke oproep telt als "geopend"), ook als React het effect twee keer
// uitvoert in ontwikkelmodus.
let loading: { token: string; promise: Promise<SharedCollection> } | null = null;

function load(token: string): Promise<SharedCollection> {
  if (loading?.token !== token) loading = { token, promise: api.post<SharedCollection>("/api/v1/gedeeld", { token }) };
  return loading.promise;
}

function problem(err: unknown): string {
  if (err instanceof ApiError && err.status === 410) return tx("linksUi.sharedCollection.thisLinkHasExpiredAsk");
  if (err instanceof ApiError && err.status === 404)
    return tx("linksUi.sharedCollection.thisLinkDoesnTExist");
  return tx("linksUi.sharedCollection.theCollectionCouldNotBe");
}

function SharedRow({ link }: { link: SharedLink }) {
  const href = sharedHref(link.url);
  const host = linkHost(link.url);
  const title = link.name.trim() || host || link.url;
  return (
    <li className="link-row shared-row">
      <div className="link-body">
        {href ? (
          <a className="link-title" href={href} target="_blank" rel="noopener noreferrer">
            {title}
          </a>
        ) : (
          <span className="link-title">{title}</span>
        )}
        <div className="muted small truncate-line">
          {host || link.url} · {shortDate.format(new Date(link.created_at))}
        </div>
        {link.description && <div className="link-desc">{link.description}</div>}
        {link.tags.length > 0 && (
          <div className="row wrap">
            {link.tags.map((t) => (
              <span key={t} className="chip">
                #{t}
              </span>
            ))}
          </div>
        )}
      </div>
    </li>
  );
}

/** Publieke pagina voor een gedeelde collectie uit Links (`/gedeeld#<token>`, backlog 226): zonder login,
 *  alleen lezen. Het token blijft in het #-deel en gaat enkel in de body van één POST naar VaultX. */
export function SharedCollectionPage() {
  const [token] = useState(() => shareToken(window.location.hash));
  const [data, setData] = useState<SharedCollection | null>(null);
  const [error, setError] = useState<string | null>(token ? null : tx("linksUi.sharedCollection.incomplete"));
  const [q, setQ] = useState("");

  useEffect(() => {
    document.title = tx("linksUi.sharedCollection.sharedCollection");
    if (!token) return;
    let current = true;
    load(token)
      .then((d) => {
        if (!current) return;
        setData(d);
        document.title = tx("linksUi.sharedCollection.nameSharedCollection", { name: d.name });
      })
      .catch((err) => current && setError(problem(err)));
    return () => {
      current = false;
    };
  }, [token]);

  const groups = useMemo(() => groupShared(data?.links ?? [], q), [data, q]);
  const shown = groups.reduce((n, g) => n + g.links.length, 0);

  return (
    <main className="shared-page">
      <header className="shared-head">
        <h1>
          {data && (
            <svg className="link-dot" viewBox="0 0 10 10" aria-hidden="true">
              <circle cx="5" cy="5" r="5" fill={data.color} />
            </svg>
          )}
          {data ? data.name : tx("linksUi.sharedCollection.sharedCollection")}
        </h1>
        {data?.description && <p className="link-desc">{data.description}</p>}
        {data && (
          <p className="muted small">
            {data.total === 1 ? "1 link" : `${data.total} links`} {tx("linksUi.sharedCollection.sharedThroughVaultxThisLink")}{" "}
            {longDate.format(new Date(data.expires_at))}
          </p>
        )}
      </header>
      {error && (
        <p className="error-box" role="alert">
          {error}
        </p>
      )}
      {token && !data && !error && (
        <p className="muted" role="status">
          {tx("linksUi.sharedCollection.loading")}
        </p>
      )}
      {data && (
        <>
          {data.links.length > 0 && (
            <input
              className="search"
              type="search"
              placeholder={tx("linksUi.sharedCollection.searchInThisCollection")}
              aria-label={tx("linksUi.sharedCollection.searchInThisCollection")}
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          )}
          {data.truncated && (
            <p className="info-box small">
              {tx("linksUi.sharedCollection.youSeeThe")} {data.links.length} {tx("linksUi.sharedCollection.newestOf")} {data.total} links.
            </p>
          )}
          {q && (
            <p className="muted small" role="status">
              {shown === 1 ? tx("linksUi.sharedCollection.k1LinkFound") : tx("linksUi.sharedCollection.shownLinksFound", { shown })}
            </p>
          )}
          {data.links.length === 0 ? (
            <p className="muted">{tx("linksUi.sharedCollection.thisCollectionIsStillEmpty")}</p>
          ) : (
            groups.map((g) => (
              <section key={g.path || "."} aria-label={g.path || data.name}>
                {g.path && <h2 className="shared-sub">{g.path}</h2>}
                <ul className="link-list">
                  {g.links.map((link, n) => (
                    <SharedRow key={`${link.url}-${n}`} link={link} />
                  ))}
                </ul>
              </section>
            ))
          )}
        </>
      )}
      <footer className="muted small shared-foot">
        {tx("linksUi.sharedCollection.readOnlyWhoeverHasThis")}
      </footer>
    </main>
  );
}
