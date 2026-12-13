import DOMPurify from "dompurify";
import { useEffect, useMemo, useState, type MouseEvent } from "react";
import { api, ApiError } from "../api/client";
import type { PublishedNotePage } from "../api/types";
import { setVisitorLocale, useT } from "../i18n";
import { publishedToken } from "../notes/publish";

// Een eigen DOMPurify: de hooks hieronder gelden enkel voor deze pagina, nooit voor Notities.
const purify = DOMPurify(window);
purify.addHook("afterSanitizeAttributes", (node) => {
  if (node.tagName === "A") {
    const href = node.getAttribute("href") ?? "";
    if (!/^(https?:|mailto:|#)/i.test(href)) node.removeAttribute("href");
    else if (!href.startsWith("#")) {
      node.setAttribute("target", "_blank");
      node.setAttribute("rel", "noopener noreferrer nofollow");
    }
  } else if (node.tagName === "IMG") {
    // Enkel afbeeldingen die in de pagina zelf zitten: niets van elders, dus de bezoeker blijft onzichtbaar.
    if (!/^data:image\//i.test(node.getAttribute("src") ?? "")) node.removeAttribute("src");
    node.setAttribute("loading", "lazy");
  }
});
const PURIFY = {
  ADD_ATTR: ["encoding", "displaystyle", "mathvariant", "stretchy", "fence", "separator", "lspace", "rspace", "accent", "columnalign"],
  ADD_TAGS: ["details", "summary"],
  FORBID_TAGS: [
    "style",
    "form",
    "iframe",
    "object",
    "embed",
    "input",
    "button",
    "textarea",
    "select",
    "video",
    "audio",
    "source",
    "track",
    "picture",
  ],
  FORBID_ATTR: ["style", "srcset", "tabindex"],
};

/** De HTML zoals de pagina ze toont: wat de server geeft, kwam van een browser en wordt opnieuw gezuiverd. */
export function publicHtml(html: string): string {
  return purify.sanitize(html, PURIFY);
}

/** Begint de notitie zelf met de titel als kop (`# Titel`), dan toont de pagina die titel geen twee keer. */
export function opensWithTitle(html: string, title: string): boolean {
  const tpl = document.createElement("template");
  tpl.innerHTML = html;
  const first = tpl.content.firstElementChild;
  return first?.tagName === "H1" && first.textContent?.trim() === title.trim();
}

// Eén oproep per geopende pagina (elke oproep telt als "geopend"), ook als React het effect twee keer
// uitvoert in ontwikkelmodus.
let loading: { token: string; promise: Promise<PublishedNotePage> } | null = null;

function load(token: string): Promise<PublishedNotePage> {
  if (loading?.token !== token) {
    loading = { token, promise: api.post<PublishedNotePage>("/api/v1/gepubliceerd", { token }) };
  }
  return loading.promise;
}

/** Publieke pagina van een gepubliceerde notitie (`/gepubliceerd#<token>`, backlog 263): zonder login, enkel
 *  lezen. Het token blijft in het #-deel en gaat enkel in de body van één POST naar VaultX. */
export function PublishedNotePage() {
  const t = useT();
  const [token, setToken] = useState(() => publishedToken(window.location.hash));
  const [data, setData] = useState<PublishedNotePage | null>(null);
  const [error, setError] = useState<string | null>(token ? null : "incomplete");

  // Wie de link krijgt, heeft meestal geen account: de taal van de browser.
  useEffect(() => setVisitorLocale(navigator.language), []);

  // Een andere link in hetzelfde tabblad verandert enkel het #-deel: de browser laadt dan niets opnieuw.
  useEffect(() => {
    const onHash = () => setToken(publishedToken(window.location.hash));
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    setData(null);
    setError(token ? null : "incomplete");
    if (!token) return;
    let current = true;
    load(token)
      .then((d) => {
        if (!current) return;
        setData(d);
        document.title = d.title;
      })
      .catch((err) => {
        if (!current) return;
        if (err instanceof ApiError && err.status === 410) setError("expired");
        else if (err instanceof ApiError && err.status === 404) setError("unknown");
        else setError("error");
      });
    return () => {
      current = false;
    };
  }, [token]);

  const html = useMemo(() => (data ? publicHtml(data.html) : ""), [data]);
  const ownHeading = useMemo(() => !!data && opensWithTitle(html, data.title), [data, html]);

  // Voetnoten en andere ankers: scrollen zonder het #-deel (het token) te vervangen.
  const onClick = (e: MouseEvent<HTMLElement>) => {
    const a = (e.target as HTMLElement).closest("a");
    const href = a?.getAttribute("href") ?? "";
    if (!href.startsWith("#")) return;
    e.preventDefault();
    let id = href.slice(1);
    try {
      id = decodeURIComponent(id);
    } catch {
      // zoals het is
    }
    const target = id ? e.currentTarget.querySelector(`[id="${CSS.escape(id)}"]`) : null;
    target?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <main className="shared-page published-page">
      {error && (
        <p className="error-box" role="alert">
          {t(`published.${error}`)}
        </p>
      )}
      {token && !data && !error && (
        <p className="muted" role="status">
          {t("common.loading")}
        </p>
      )}
      {data && (
        <article>
          {!ownHeading && <h1 className="preview-title">{data.title}</h1>}
          <p className="muted small">{t("published.updated", { date: new Date(data.updated_at).toLocaleDateString() })}</p>
          <div className="md" onClick={onClick} dangerouslySetInnerHTML={{ __html: html }} />
          <footer className="muted small published-foot">{t("published.footer")}</footer>
        </article>
      )}
    </main>
  );
}
