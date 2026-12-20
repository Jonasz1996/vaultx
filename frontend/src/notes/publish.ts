import { t } from "../i18n";
// Notities > Publiceren (backlog 263, plugin notities-publiceren): van de weergave van een notitie naar
// de leesbare versie voor een publieke pagina, in de browser. Wat je in *Lezen* ziet, zonder wat naar de
// rest van je kluis wijst: links naar andere notities en tags worden gewone tekst, bijlagen (behalve
// afbeeldingen) gaan niet mee, ||geheime|| stukken ook niet, en de ids van notities, bijlagen en taken
// (data-attributen) verdwijnen. Afbeeldingen gaan mee als data:-adres, zo nodig verkleind, zolang alles
// onder MAX_BYTES blijft. De server bewaart enkel deze versie; de publieke pagina zuivert ze opnieuw.

/** Zelfde grens als de server (backend/app/schemas/note_publish.py). */
export const MAX_BYTES = 800_000;
/** Zo lang kan een gepubliceerde notitie leesbaar zijn, zoals bij de deellinks van Links. */
export const PUBLISH_DAYS = [1, 7, 30, 90, 365] as const;
// Een afbeelding groter dan dit (lengte van het data:-adres) wordt verkleind tot hoogstens 1600 pixels.
const SHRINK_FROM = 150_000;
const MAX_SIDE = 1600;

export interface PublishLabels {
  /** In de plaats van een ||geheim||. */
  secret: string;
  /** In de plaats van een afbeelding die niet meer past. */
  tooBig: string;
}

export interface Prepared {
  html: string;
  bytes: number;
  /** Ingesloten andere notities (![[…]]): hun tekst gaat mee. */
  embeds: number;
  /** ||Geheime|| stukken die niet meegaan. */
  secrets: number;
  /** Bijlagen (geen afbeelding) die niet meegaan: enkel hun naam blijft staan. */
  files: number;
  /** Afbeeldingen die de browser nog ontsleutelt. */
  loading: number;
  /** Afbeeldingen die eruit moesten om onder MAX_BYTES te blijven. */
  dropped: number;
}

const SAFE_HREF = /^(https?:|mailto:|#)/i;
const DATA_IMAGE = /^data:image\//i;

function replaceWith(el: Element, tag: string, className: string, text: string): void {
  const span = el.ownerDocument.createElement(tag);
  if (className) span.className = className;
  span.textContent = text;
  el.replaceWith(span);
}

function stripAttributes(root: DocumentFragment): void {
  for (const el of root.querySelectorAll("*")) {
    for (const { name } of [...el.attributes]) {
      if (name.startsWith("data-") || name.startsWith("on") || ["tabindex", "contenteditable", "draggable"].includes(name)) {
        el.removeAttribute(name);
      }
    }
  }
}

/** De leesbare versie zonder afbeeldingen te verkleinen: telt wat (niet) meegaat. */
export function cleanForPublish(html: string, labels: PublishLabels): { root: DocumentFragment } & Omit<Prepared, "html" | "bytes" | "dropped"> {
  const tpl = document.createElement("template");
  tpl.innerHTML = html;
  const root = tpl.content;
  const count = (sel: string) => root.querySelectorAll(sel).length;
  const embeds = count(".embed:not(.excalidraw)");
  const loading = count(".file-loading");
  const files = count("a.file-link");

  const secrets = root.querySelectorAll(".secret");
  for (const el of secrets) replaceWith(el, "span", "secret-omitted", labels.secret);
  // Knoppen (Kopiëren bij code) werken niet op de pagina; wat nog ontsleuteld wordt, toont er niets.
  for (const el of root.querySelectorAll("button, .file-loading")) el.remove();
  for (const box of root.querySelectorAll<HTMLInputElement>("input")) {
    if (box.type === "checkbox") replaceWith(box, "span", "task-box", box.hasAttribute("checked") ? "☑" : "☐");
    else box.remove();
  }
  for (const a of root.querySelectorAll("a")) {
    const href = a.getAttribute("href") ?? "";
    // Wikilinks, tags, bijlagen, apps en adressen binnen VaultX wijzen naar je kluis: gewone tekst.
    if (a.matches(".wikilink, .tag, .file-link") || !SAFE_HREF.test(href)) {
      replaceWith(a, "span", a.className, a.textContent ?? "");
    } else if (!href.startsWith("#")) {
      a.setAttribute("target", "_blank");
      a.setAttribute("rel", "noopener noreferrer nofollow");
    }
  }
  for (const img of root.querySelectorAll("img")) {
    const src = img.getAttribute("src") ?? "";
    // Een afbeelding van elders laadt de pagina nooit (CSP, en de bezoeker blijft onzichtbaar).
    if (!DATA_IMAGE.test(src)) replaceWith(img, "span", "embed-missing", img.getAttribute("alt") || "🖼");
    else img.setAttribute("loading", "lazy");
  }
  stripAttributes(root);
  return { root, embeds, secrets: secrets.length, files, loading };
}

function serialize(root: DocumentFragment): string {
  const div = document.createElement("div");
  div.append(root.cloneNode(true));
  return div.innerHTML;
}

export function byteLength(text: string): number {
  return new TextEncoder().encode(text).length;
}

/** Haalt de grootste afbeeldingen weg tot de pagina onder `max` blijft (of er geen meer zijn). */
export function fitImages(root: DocumentFragment, labels: PublishLabels, max = MAX_BYTES): { html: string; bytes: number; dropped: number } {
  let html = serialize(root);
  let bytes = byteLength(html);
  let dropped = 0;
  const images = [...root.querySelectorAll("img")].sort(
    (a, b) => (b.getAttribute("src")?.length ?? 0) - (a.getAttribute("src")?.length ?? 0),
  );
  for (const img of images) {
    if (bytes <= max) break;
    replaceWith(img, "span", "embed-missing", labels.tooBig);
    dropped++;
    html = serialize(root);
    bytes = byteLength(html);
  }
  return { html, bytes, dropped };
}

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error(t("notesUi.publish.image")));
    img.src = src;
  });
}

/** Grote foto's verkleinen (WebP, of JPEG als de browser geen WebP maakt). SVG en GIF blijven zoals ze zijn. */
async function shrinkImages(root: DocumentFragment): Promise<void> {
  for (const img of root.querySelectorAll("img")) {
    const src = img.getAttribute("src") ?? "";
    if (src.length < SHRINK_FROM || !/^data:image\/(png|jpe?g|webp);/i.test(src)) continue;
    try {
      const pic = await loadImage(src);
      const scale = Math.min(1, MAX_SIDE / Math.max(pic.naturalWidth, pic.naturalHeight));
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(pic.naturalWidth * scale));
      canvas.height = Math.max(1, Math.round(pic.naturalHeight * scale));
      const g = canvas.getContext("2d");
      if (!g) continue;
      g.drawImage(pic, 0, 0, canvas.width, canvas.height);
      let smaller = canvas.toDataURL("image/webp", 0.82);
      if (!smaller.startsWith("data:image/webp")) smaller = canvas.toDataURL("image/jpeg", 0.85);
      if (smaller.length < src.length) img.setAttribute("src", smaller);
    } catch {
      // Niet te lezen: zoals ze is; fitImages haalt ze weg als ze niet past.
    }
  }
}

/** De volledige leesbare versie: opschonen, grote foto's verkleinen, en wat niet past eruit. */
export async function preparePublish(html: string, labels: PublishLabels): Promise<Prepared> {
  const { root, ...counts } = cleanForPublish(html, labels);
  await shrinkImages(root);
  return { ...counts, ...fitImages(root, labels) };
}

/** Het token uit `/gepubliceerd#<token>`. */
export function publishedToken(hash: string): string {
  const token = hash.replace(/^#/, "").trim();
  return /^[A-Za-z0-9_-]{20,100}$/.test(token) ? token : "";
}
