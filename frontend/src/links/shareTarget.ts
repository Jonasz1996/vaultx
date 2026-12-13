// Delen > VaultX op je telefoon (backlog 249, plugin app-installeren). Het manifest maakt van
// /links/delen een deeldoel: de browser opent het met ?title=&text=&url=. Android stuurt het adres
// bijna altijd in `text` (vaak met tekst errond), soms in `title`, zelden in `url`. Wat hier uitkomt,
// komt enkel ingevuld in Link toevoegen: bewaren doet de gebruiker zelf.

export interface SharedLink {
  url: string;
  name: string;
  description: string;
}

const MAX_NAME = 300;
const MAX_DESCRIPTION = 2000;
const URL_RE = /https?:\/\/[^\s<>"'`]+/i;
// Leestekens die na een adres in een zin staan, niet in het adres zelf.
const TRAILING = /[.,;:!?'"»”’>\]}]+$/;

const count = (text: string, ch: string) => text.split(ch).length - 1;
const tidy = (text: string | null) => (text ?? "").replace(/\s+/g, " ").trim();

/** Het eerste http(s)-adres in een tekst, zonder de leestekens erachter. */
export function firstUrl(text: string): string {
  const match = URL_RE.exec(text);
  if (!match) return "";
  let url = match[0].replace(TRAILING, "");
  // Een ) achteraan hoort enkel bij het adres als er een ( in staat (bv. Wikipedia).
  while (url.endsWith(")") && count(url, "(") < count(url, ")")) url = url.slice(0, -1).replace(TRAILING, "");
  return url;
}

/** Wat er rest van een tekst zonder het adres, de leestekens erachter en losse scheidingstekens. */
function without(text: string, url: string): string {
  const parts = url ? text.split(url) : [text];
  const rest = parts.map((part, i) => (i > 0 ? part.replace(/^[.,;:!?'"»”’>\]})]+/, "") : part)).join(" ");
  return tidy(rest).replace(/^[\s\-–—|:·•.,;!?)]+|[\s\-–—|:·•(]+$/g, "");
}

/** Adres, titel en beschrijving uit wat er gedeeld werd. Geen adres gevonden: url is "". */
export function sharedLink(params: URLSearchParams): SharedLink {
  const title = tidy(params.get("title"));
  const text = tidy(params.get("text"));
  const given = tidy(params.get("url"));
  const url = firstUrl(given) || firstUrl(text) || firstUrl(title);
  const titleRest = without(title, url);
  const textRest = without(text, url);
  const name = titleRest || textRest;
  const description = titleRest && textRest !== titleRest ? textRest : "";
  return { url, name: name.slice(0, MAX_NAME), description: description.slice(0, MAX_DESCRIPTION) };
}
