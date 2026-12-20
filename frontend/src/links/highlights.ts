// Links > Markeringen (backlog 240, plugin links-markeringen): tekst markeren in de leesbare kopie, zoals de
// highlights van Linkwarden. Hier het rekenwerk zonder React: waar een selectie staat in de tekst van de
// kopie, een bewaarde markering terugvinden (ook als de kopie vernieuwd werd) en ze tonen met <mark>.
//
// "De tekst" is de data van elke tekstknoop, in volgorde, met een regeleinde tussen twee blokken (alinea,
// kop, lijstitem, cel) of na een <br> als er geen witruimte stond: zo leest een markering over twee
// alinea's als "controles.\nOpzetten" en niet als "controles.Opzetten". Een selectie en een markering
// rekenen met dezelfde posities, ook als er al <mark>s in de kopie staan (die zijn inline).

import type { LinkHighlightColor } from "../api/types";
import { t as tx } from "../i18n";

export const HL_COLORS: readonly LinkHighlightColor[] = ["geel", "groen", "blauw", "roze"];
export const HL_LABELS: Record<LinkHighlightColor, string> = {
  get geel() { return tx("linksUi.highlights.yellow"); },
  get groen() { return tx("linksUi.highlights.green"); },
  get blauw() { return tx("linksUi.highlights.blue"); },
  get roze() { return tx("linksUi.highlights.pink"); },
};
/** Zoveel tekens ervoor en erna bewaart VaultX, om een markering terug te vinden. */
export const CONTEXT = 32;
/** Zo lang mag een gemarkeerd stuk hoogstens zijn (zoals de server). */
export const MAX_TEXT = 5000;
/** De <mark>s van VaultX: een eigen klasse, zodat een <mark> uit de pagina zelf er nooit voor doorgaat. */
export const MARK_CLASS = "vx-hl";
export const MARK_ATTR = "data-vx-hl";

export interface Anchor {
  text: string;
  prefix: string;
  suffix: string;
  start: number;
}

export interface Placeable extends Anchor {
  id: string;
  color: string;
  note?: string;
}

const BLOCKS = new Set([
  "ADDRESS", "ARTICLE", "ASIDE", "BLOCKQUOTE", "DD", "DETAILS", "DIV", "DL", "DT", "FIGCAPTION", "FIGURE",
  "FOOTER", "H1", "H2", "H3", "H4", "H5", "H6", "HEADER", "HR", "LI", "MAIN", "OL", "P", "PRE", "SECTION",
  "SUMMARY", "TABLE", "TBODY", "TD", "TFOOT", "TH", "THEAD", "TR", "UL",
]);

/** De tekst van een kopie: elke tekstknoop met waar hij begint in `text`. */
export interface TextMap {
  nodes: Text[];
  starts: number[];
  text: string;
}

function blockOf(node: Node, root: Node): Node {
  for (let n = node.parentNode; n && n !== root; n = n.parentNode) {
    if (n.nodeType === Node.ELEMENT_NODE && BLOCKS.has((n as Element).tagName)) return n;
  }
  return root;
}

export function textMap(root: Node): TextMap {
  const doc = root.ownerDocument ?? (root as Document);
  const walker = doc.createTreeWalker(root, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  const nodes: Text[] = [];
  const starts: number[] = [];
  let text = "";
  let lastBlock: Node | null = null;
  let br = false;
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (n.nodeType === Node.ELEMENT_NODE) {
      if ((n as Element).tagName === "BR") br = true;
      continue;
    }
    const t = n as Text;
    const block = blockOf(t, root);
    if (text && (br || block !== lastBlock) && !/\s$/.test(text)) text += "\n";
    nodes.push(t);
    starts.push(text.length);
    text += t.data;
    lastBlock = block;
    br = false;
  }
  return { nodes, starts, text };
}

/** Alle tekst van `root` (zie bovenaan). */
export function fullText(root: Node): string {
  return textMap(root).text;
}

/** Waar een grenspunt (knoop + positie) valt in de tekst van `map`. */
export function offsetIn(map: TextMap, container: Node, offset: number): number {
  if (container.nodeType === Node.TEXT_NODE) {
    const i = map.nodes.indexOf(container as Text);
    if (i >= 0) return map.starts[i] + Math.min(offset, (container as Text).data.length);
  }
  // Een grens tussen knopen: waar de eerste tekstknoop erna begint (of het einde van de tekst).
  const doc = container.ownerDocument ?? (container as Document);
  const r = doc.createRange();
  r.setStart(container, offset);
  r.collapse(true);
  for (let i = 0; i < map.nodes.length; i++) {
    if (r.comparePoint(map.nodes[i], 0) >= 0) return map.starts[i];
  }
  return map.text.length;
}

/**
 * Een selectie in `root` als markering: het stuk tekst (zonder witruimte aan de randen), wat ervoor en
 * erna staat en waar het begint. Valt de selectie deels buiten root, dan telt enkel het stuk erin. Null
 * zonder tekst.
 */
export function anchorFor(root: Node, range: Range): Anchor | null {
  if (range.collapsed || !range.intersectsNode(root)) return null;
  const r = range.cloneRange();
  if (!root.contains(r.startContainer)) r.setStart(root, 0);
  if (!root.contains(r.endContainer)) r.setEnd(root, root.childNodes.length);
  const map = textMap(root);
  const all = map.text;
  let start = offsetIn(map, r.startContainer, r.startOffset);
  let end = offsetIn(map, r.endContainer, r.endOffset);
  while (start < end && /\s/.test(all[start])) start++;
  while (end > start && /\s/.test(all[end - 1])) end--;
  if (start >= end) return null;
  return {
    text: all.slice(start, end),
    prefix: all.slice(Math.max(0, start - CONTEXT), start),
    suffix: all.slice(end, end + CONTEXT),
    start,
  };
}

/**
 * Een markering terugvinden in de tekst `all`: eerst op de bewaarde plek, anders elke plek met dezelfde
 * tekst, de beste eerst (dezelfde tekst ervoor en erna, dan het dichtst bij de oude plek). Null als de
 * tekst er niet meer staat.
 */
export function locate(all: string, a: Anchor): [number, number] | null {
  const { text } = a;
  if (!text) return null;
  const fits = (i: number): number =>
    (a.prefix && all.slice(Math.max(0, i - a.prefix.length), i) === a.prefix ? 1 : 0) +
    (a.suffix && all.slice(i + text.length, i + text.length + a.suffix.length) === a.suffix ? 1 : 0);
  const want = (a.prefix ? 1 : 0) + (a.suffix ? 1 : 0);
  if (all.startsWith(text, a.start) && fits(a.start) === want) return [a.start, a.start + text.length];
  let best = -1;
  let bestScore = -1;
  let bestDistance = Infinity;
  // Hoogstens 1000 plekken bekijken: een woord als "de" in een lang artikel mag niet blijven zoeken.
  for (let i = all.indexOf(text), n = 0; i !== -1 && n < 1000; i = all.indexOf(text, i + 1), n++) {
    const score = fits(i);
    const distance = Math.abs(i - a.start);
    if (score > bestScore || (score === bestScore && distance < bestDistance)) {
      best = i;
      bestScore = score;
      bestDistance = distance;
    }
  }
  return best === -1 ? null : [best, best + text.length];
}

/** De <mark>s van VaultX weghalen; de tekst blijft zoals ze was. */
export function clearHighlights(root: Element): void {
  const marks = root.querySelectorAll(`mark.${MARK_CLASS}`);
  if (!marks.length) return;
  marks.forEach((m) => m.replaceWith(...Array.from(m.childNodes)));
  root.normalize();
}

/** De eerste <mark> van een markering (die over meer alinea's loopt, heeft er een per stuk). */
export function firstMark(root: Element, id: string): HTMLElement | null {
  for (const m of Array.from(root.querySelectorAll<HTMLElement>(`mark.${MARK_CLASS}`))) {
    if (m.getAttribute(MARK_ATTR) === id) return m;
  }
  return null;
}

interface Segment {
  node: Text;
  from: number;
  to: number;
  item: Placeable;
}

/**
 * De markeringen tonen in `root`: eerst de oude <mark>s weg, dan elke markering die het terugvindt. Twee
 * die overlappen: de latere begint pas waar de vorige ophoudt. Witruimte tussen blokken krijgt geen <mark>.
 * Geeft de ids die gevonden werden.
 */
export function applyHighlights(root: Element, items: readonly Placeable[]): Set<string> {
  clearHighlights(root);
  const { nodes, starts, text: all } = textMap(root);
  const placed: { item: Placeable; start: number; end: number }[] = [];
  for (const item of items) {
    const at = locate(all, item);
    if (at) placed.push({ item, start: at[0], end: at[1] });
  }
  placed.sort((a, b) => a.start - b.start || a.end - b.end);
  const segments: Segment[] = [];
  let reach = 0;
  let i = 0;
  for (const p of placed) {
    const start = Math.max(p.start, reach);
    if (start >= p.end) continue; // helemaal binnen de vorige: gevonden, maar niets apart te tonen
    reach = p.end;
    while (i + 1 < nodes.length && starts[i + 1] <= start) i++;
    for (let k = i; k < nodes.length && starts[k] < p.end; k++) {
      const from = Math.max(start - starts[k], 0);
      const to = Math.min(p.end - starts[k], nodes[k].data.length);
      if (to <= from || !nodes[k].data.slice(from, to).trim()) continue;
      segments.push({ node: nodes[k], from, to, item: p.item });
    }
  }
  // Van achter naar voor: zo blijven de posities in een tekstknoop kloppen terwijl we hem opsplitsen.
  for (let k = segments.length - 1; k >= 0; k--) wrap(segments[k]);
  return new Set(placed.map((p) => p.item.id));
}

function wrap({ node, from, to, item }: Segment): void {
  let n = node;
  if (to < n.data.length) n.splitText(to);
  if (from > 0) n = n.splitText(from);
  const mark = n.ownerDocument.createElement("mark");
  const color = (HL_COLORS as readonly string[]).includes(item.color) ? item.color : "geel";
  mark.className = `${MARK_CLASS} ${MARK_CLASS}-${color}`;
  mark.setAttribute(MARK_ATTR, item.id);
  if (item.note) mark.title = item.note;
  n.parentNode?.insertBefore(mark, n);
  mark.append(n);
}

/** Een stuk tekst kort tonen: witruimte samengevoegd, hoogstens `max` tekens. */
export function excerpt(text: string, max = 80): string {
  const flat = text.replace(/\s+/g, " ").trim();
  return flat.length > max ? `${flat.slice(0, max - 1).trimEnd()}…` : flat;
}

/** "1 markering", "3 markeringen". */
export function countLabel(n: number): string {
  return n === 1 ? tx("linksUi.highlights.k1Highlight") : tx("linksUi.highlights.nHighlights", { n });
}
