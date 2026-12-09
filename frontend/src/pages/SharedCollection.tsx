import { useEffect, useMemo, useState } from "react";
import { api, ApiError } from "../api/client";
import type { SharedCollection, SharedLink } from "../api/types";
import { linkHost } from "../links/quickOpen";
import { groupShared, sharedHref, shareToken } from "../links/share";

const longDate = new Intl.DateTimeFormat("nl-BE", { dateStyle: "long" });
const shortDate = new Intl.DateTimeFormat("nl-BE", { dateStyle: "medium" });

const INCOMPLETE = "Deze link is onvolledig. Kopieer de volledige link, met alles na het #-teken.";

// Eén oproep per geopende pagina (elke oproep telt als "geopend"), ook als React het effect twee keer
// uitvoert in ontwikkelmodus.
let loading: { token: string; promise: Promise<SharedCollection> } | null = null;

function load(token: string): Promise<SharedCollection> {
  if (loading?.token !== token) loading = { token, promise: api.post<SharedCollection>("/api/v1/gedeeld", { token }) };
  return loading.promise;
}

function problem(err: unknown): string {
  if (err instanceof ApiError && err.status === 410) return "Deze link is verlopen. Vraag wie hem deelde om een nieuwe.";
  if (err instanceof ApiError && err.status === 404)
    return "Deze link bestaat niet (meer): hij werd ingetrokken, of delen staat uit in deze VaultX.";
  return "De collectie kon niet geladen worden. Probeer het later opnieuw.";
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
  const [error, setError] = useState<string | null>(token ? null : INCOMPLETE);
  const [q, setQ] = useState("");

  useEffect(() => {
    document.title = "Gedeelde collectie";
    if (!token) return;
    let current = true;
    load(token)
      .then((d) => {
        if (!current) return;
        setData(d);
        document.title = `${d.name} · gedeelde collectie`;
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
          {data ? data.name : "Gedeelde collectie"}
        </h1>
        {data?.description && <p className="link-desc">{data.description}</p>}
        {data && (
          <p className="muted small">
            {data.total === 1 ? "1 link" : `${data.total} links`} · gedeeld via VaultX · deze link verloopt op{" "}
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
          Laden…
        </p>
      )}
      {data && (
        <>
          {data.links.length > 0 && (
            <input
              className="search"
              type="search"
              placeholder="Zoeken in deze collectie"
              aria-label="Zoeken in deze collectie"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
          )}
          {data.truncated && (
            <p className="info-box small">
              Je ziet de {data.links.length} nieuwste van {data.total} links.
            </p>
          )}
          {q && (
            <p className="muted small" role="status">
              {shown === 1 ? "1 link gevonden" : `${shown} links gevonden`}
            </p>
          )}
          {data.links.length === 0 ? (
            <p className="muted">Deze collectie is (nog) leeg.</p>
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
        Alleen lezen. Wie deze link heeft, ziet deze lijst; zoekmachines nemen de pagina niet op.
      </footer>
    </main>
  );
}
