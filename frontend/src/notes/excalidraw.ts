import { t as tx } from "../i18n";
// Excalidraw-tekeningen uit Obsidian tonen, alleen lezen (backlog 196, plugin excalidraw).
//
// Obsidian Excalidraw bewaart een tekening als Markdown, X.excalidraw.md: eigenschappen met
// `excalidraw-plugin`, de teksten onder "## Text Elements", ingesloten bestanden onder
// "## Embedded Files" en onder "## Drawing" de scène zelf, als ```json of als ```compressed-json
// (LZ-String in base64, in stukken van 256 tekens). Oudere tekeningen zijn een X.excalidraw met enkel
// de JSON. Deze module laadt pas (import()) als een notitie een tekening toont. Ze maakt een eenvoudige
// SVG van vormen, lijnen, pijlen, vrije lijnen, tekst en afbeeldingen, zonder de handgetekende stijl.
// Die SVG gaat als data:-URL in een <img>: wat er ook in de tekening staat, er loopt geen script en er
// laadt niets van buiten. Kleuren, getallen en tekst worden nagekeken of ontsnapt voor ze in de SVG komen.

export type DrawingKind = "md" | "json";

export interface DrawingResult {
  /** data:image/svg+xml;base64,… van de eigen weergave; null als er niets te tekenen valt. */
  url: string | null;
  width: number;
  height: number;
  /** De teksten in de tekening, van boven naar onder en van links naar rechts. */
  texts: string[];
  /** Wat de eenvoudige weergave niet toont, bv. "1 ingesloten webpagina niet getoond". */
  notices: string[];
  /** De tekening kon niet gelezen worden. */
  error?: string;
}

/** Grenzen: een tekening mag de browser niet laten vastlopen. */
export const MAX_SOURCE_CHARS = 16 * 1024 * 1024;
const MAX_SCENE_CHARS = 32 * 1024 * 1024;
export const MAX_ELEMENTS = 5000;
const MAX_POINTS = 5000;
const MAX_TEXT_CHARS = 5000;
const MAX_TEXTS = 500;
const MAX_COORD = 1_000_000;
const PADDING = 10;

// ---------------------------------------------------------------- LZ-String

const KEY = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=";
const VALUE = new Int8Array(128).fill(-1);
for (let i = 0; i < KEY.length; i++) VALUE[KEY.charCodeAt(i)] = i;

/**
 * `LZString.decompressFromBase64`, het formaat van ```compressed-json. Eigen code naar het algoritme
 * van lz-string (geen afhankelijkheid), met een grens op de uitvoer. null = geen geldige invoer.
 */
export function decompressFromBase64(input: string, maxChars = MAX_SCENE_CHARS): string | null {
  const length = input.length;
  if (!length) return null;
  for (let i = 0; i < length; i++) {
    const c = input.charCodeAt(i);
    if (c >= 128 || VALUE[c] < 0) return null;
  }
  let val = VALUE[input.charCodeAt(0)];
  let position = 32;
  let index = 1;
  const bits = (n: number): number => {
    let out = 0;
    for (let i = 0, power = 1; i < n; i++, power *= 2) {
      const bit = val & position;
      position >>= 1;
      if (position === 0) {
        position = 32;
        val = index < length ? VALUE[input.charCodeAt(index)] : 0;
        index++;
      }
      if (bit) out += power;
    }
    return out;
  };

  let first: string;
  switch (bits(2)) {
    case 0:
      first = String.fromCharCode(bits(8));
      break;
    case 1:
      first = String.fromCharCode(bits(16));
      break;
    case 2:
      return "";
    default:
      return null;
  }
  const dict: string[] = [];
  dict[3] = first;
  let dictSize = 4;
  let enlargeIn = 4;
  let numBits = 3;
  let w = first;
  let total = first.length;
  const out = [first];
  for (;;) {
    if (index > length || numBits > 26) return null;
    let code = bits(numBits);
    if (code === 0 || code === 1) {
      dict[dictSize++] = String.fromCharCode(bits(code === 0 ? 8 : 16));
      code = dictSize - 1;
      enlargeIn--;
    } else if (code === 2) {
      return out.join("");
    }
    if (enlargeIn === 0) {
      enlargeIn = 2 ** numBits;
      numBits++;
    }
    let entry: string;
    if (code < dictSize && dict[code] !== undefined) entry = dict[code];
    else if (code === dictSize) entry = w + w.charAt(0);
    else return null;
    total += entry.length;
    if (total > maxChars) return null;
    out.push(entry);
    dict[dictSize++] = w + entry.charAt(0);
    enlargeIn--;
    w = entry;
    if (enlargeIn === 0) {
      enlargeIn = 2 ** numBits;
      numBits++;
    }
  }
}

// ---------------------------------------------------------------- de scène lezen

const DRAWING_BLOCK = /\n#{1,2} Drawing\n[^`]*```(json|compressed-json)\n([\s\S]*?)```/g;
const DRAWING_PLAIN = /\n#{1,2} Drawing\n([\s\S]*?)(?:%%|$)/;

/**
 * De scène (JSON-tekst) uit een X.excalidraw.md. De laatste "Drawing"-sectie telt: een tekst in de
 * tekening kan zelf "# Drawing" heten. null = geen sectie; `json: null` = kapotte compressie.
 */
export function sceneSource(md: string): { json: string | null } | null {
  const text = "\n" + md.replace(/\r\n?/g, "\n");
  let last: RegExpMatchArray | null = null;
  for (const m of text.matchAll(DRAWING_BLOCK)) last = m;
  if (last) {
    if (last[1] === "json") return { json: last[2] };
    return { json: decompressFromBase64(last[2].replace(/\s+/g, "")) };
  }
  const plain = DRAWING_PLAIN.exec(text);
  if (plain && plain[1].trim().startsWith("{")) return { json: plain[1] };
  return null;
}

interface Scene {
  elements: unknown[];
  background: string | null;
  files: Record<string, unknown>;
}

function parseScene(source: string, kind: DrawingKind): Scene | string {
  let json: string | null = source;
  if (kind === "md") {
    const found = sceneSource(source);
    if (!found) return tx("notesUi.excalidraw.noDrawingFoundTheDrawing");
    if (found.json === null) return tx("notesUi.excalidraw.theCompressedDrawingIsDamaged");
    json = found.json;
  }
  let data: unknown;
  try {
    data = JSON.parse(json.slice(0, json.lastIndexOf("}") + 1));
  } catch {
    return tx("notesUi.excalidraw.theDrawingIsNotValid");
  }
  if (!data || typeof data !== "object" || !Array.isArray((data as { elements?: unknown }).elements))
    return tx("notesUi.excalidraw.thisIsNotAnExcalidraw");
  const d = data as { elements: unknown[]; appState?: { viewBackgroundColor?: unknown }; files?: unknown };
  const files = d.files && typeof d.files === "object" && !Array.isArray(d.files) ? (d.files as Record<string, unknown>) : {};
  return { elements: d.elements, background: color(d.appState?.viewBackgroundColor, "#ffffff"), files };
}

// ---------------------------------------------------------------- veilige waarden

const COLOR = /^(?:#[0-9a-f]{3,8}|[a-z]{3,20}|rgba?\(\s*[\d.]+%?\s*(?:,\s*[\d.]+%?\s*){2,3}\))$/i;

/** Een kleur zoals Excalidraw ze bewaart; "transparent" = null, al de rest wordt `fallback`. */
function color(v: unknown, fallback: string | null): string | null {
  if (typeof v !== "string") return fallback;
  const s = v.trim();
  if (s.toLowerCase() === "transparent") return null;
  return COLOR.test(s) ? s : fallback;
}

const num = (v: unknown, d = 0, lim = MAX_COORD) =>
  typeof v === "number" && Number.isFinite(v) ? Math.max(-lim, Math.min(lim, v)) : d;
const r2 = (n: number) => String(Math.round(n * 100) / 100);
const str = (v: unknown) => (typeof v === "string" ? v : "");

// XML 1.0 kent deze tekens niet: een SVG met één zo'n teken toont helemaal niets.
// eslint-disable-next-line no-control-regex -- net die stuurtekens moeten eruit
const XML_BAD = /[\u0000-\u0008\u000B\u000C\u000E-\u001F￾￿]|[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/g;
const ENTITIES: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const xml = (s: string) => s.replace(XML_BAD, "").replace(/[&<>"']/g, (c) => ENTITIES[c]);

const IMAGE_URL = /^data:image\/(?:png|jpeg|jpg|gif|webp|avif|bmp|svg\+xml);base64,[A-Za-z0-9+/]+={0,2}$/;
const imageUrl = (v: unknown) => (typeof v === "string" && IMAGE_URL.test(v) ? v : null);

const FONTS: Record<number, string> = {
  1: "Virgil, Excalifont, 'Segoe Print', 'Comic Sans MS', cursive",
  3: "'Cascadia Code', Consolas, Menlo, monospace",
  5: "Excalifont, Virgil, 'Segoe Print', 'Comic Sans MS', cursive",
  8: "'Comic Shanns', 'Cascadia Code', Consolas, monospace",
};
const SANS = "Helvetica, Arial, sans-serif";

// ---------------------------------------------------------------- tekenen

type Pt = [number, number];

interface Box {
  x1: number;
  y1: number;
  x2: number;
  y2: number;
}

class Canvas {
  parts: string[] = [];
  defs: string[] = [];
  texts: { text: string; x: number; y: number }[] = [];
  missingImages = 0;
  embeds = 0;
  unknown = 0;
  private patterns = new Map<string, string>();
  box: Box | null = null;

  grow(points: Pt[], angle: number, cx: number, cy: number) {
    const cos = Math.cos(angle);
    const sin = Math.sin(angle);
    for (const [px, py] of points) {
      const x = angle ? cx + (px - cx) * cos - (py - cy) * sin : px;
      const y = angle ? cy + (px - cx) * sin + (py - cy) * cos : py;
      if (!this.box) this.box = { x1: x, y1: y, x2: x, y2: y };
      else {
        this.box.x1 = Math.min(this.box.x1, x);
        this.box.y1 = Math.min(this.box.y1, y);
        this.box.x2 = Math.max(this.box.x2, x);
        this.box.y2 = Math.max(this.box.y2, y);
      }
    }
  }

  /** Arcering zoals Excalidraw (hachure, cross-hatch, zigzag) als SVG-patroon. */
  fill(style: string, c: string | null): string {
    if (!c) return "none";
    if (style !== "hachure" && style !== "cross-hatch" && style !== "zigzag") return c;
    const key = `${style}|${c}`;
    let id = this.patterns.get(key);
    if (!id) {
      id = `p${this.patterns.size}`;
      this.patterns.set(key, id);
      const line = (x2: number, y2: number) => `<line x1="0" y1="0" x2="${x2}" y2="${y2}" stroke="${c}" stroke-width="1.5"/>`;
      this.defs.push(
        `<pattern id="${id}" patternUnits="userSpaceOnUse" width="10" height="10" patternTransform="rotate(-41)">` +
          `${line(0, 10)}${style === "cross-hatch" ? line(10, 0) : ""}</pattern>`,
      );
    }
    return `url(#${id})`;
  }
}

interface Common {
  x: number;
  y: number;
  w: number;
  h: number;
  angle: number;
  stroke: string | null;
  sw: number;
  dash: string | null;
  opacity: number;
}

function common(e: Record<string, unknown>): Common {
  let x = num(e.x);
  let y = num(e.y);
  let w = num(e.width);
  let h = num(e.height);
  if (w < 0) [x, w] = [x + w, -w];
  if (h < 0) [y, h] = [y + h, -h];
  const sw = num(e.strokeWidth, 2, 100);
  const style = str(e.strokeStyle);
  return {
    x,
    y,
    w,
    h,
    angle: num(e.angle, 0, 100),
    stroke: color(e.strokeColor, "#1e1e1e"),
    sw,
    dash: style === "dashed" ? `8 ${r2(8 + sw)}` : style === "dotted" ? `1.5 ${r2(6 + sw)}` : null,
    opacity: Math.max(0, Math.min(100, num(e.opacity, 100))) / 100,
  };
}

function strokeAttrs(c: Common, width = c.sw): string {
  if (!c.stroke) return 'stroke="none"';
  return `stroke="${c.stroke}" stroke-width="${r2(width)}"${c.dash ? ` stroke-dasharray="${c.dash}"` : ""} stroke-linecap="round" stroke-linejoin="round"`;
}

/** Hoekstraal van een afgeronde rechthoek, zoals Excalidraw (proportioneel of adaptief). */
function cornerRadius(e: Record<string, unknown>, c: Common): number {
  const round = e.roundness as { type?: unknown; value?: unknown } | null | undefined;
  if (!round || typeof round !== "object") return 0;
  const x = Math.min(c.w, c.h);
  if (num(round.type) === 3) {
    const fixed = num(round.value, 32, 1000) || 32;
    return x <= fixed / 0.25 ? x * 0.25 : fixed;
  }
  return x * 0.25;
}

function pointsOf(e: Record<string, unknown>, c: Common): Pt[] {
  const raw = Array.isArray(e.points) ? e.points.slice(0, MAX_POINTS) : [];
  const pts: Pt[] = [];
  for (const p of raw) if (Array.isArray(p)) pts.push([c.x + num(p[0]), c.y + num(p[1])]);
  return pts;
}

/** Pad door de punten; met `smooth` een Catmull-Rom-kromme, zoals een afgeronde lijn in Excalidraw. */
function pathOf(pts: Pt[], smooth: boolean, closed: boolean): { d: string; startFrom: Pt; endFrom: Pt } {
  const p = (q: Pt) => `${r2(q[0])} ${r2(q[1])}`;
  const n = pts.length;
  if (!smooth || n < 3) {
    const d = `M${pts.map(p).join(" L")}${closed ? " Z" : ""}`;
    return { d, startFrom: pts[1] ?? pts[0], endFrom: pts[n - 2] ?? pts[0] };
  }
  let d = `M${p(pts[0])}`;
  let startFrom: Pt = pts[1];
  let endFrom: Pt = pts[n - 2];
  for (let i = 0; i < n - 1; i++) {
    const p0 = pts[i - 1] ?? pts[i];
    const p1 = pts[i];
    const p2 = pts[i + 1];
    const p3 = pts[i + 2] ?? p2;
    const c1: Pt = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2: Pt = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    if (i === 0 && (c1[0] !== p1[0] || c1[1] !== p1[1])) startFrom = c1;
    if (i === n - 2 && (c2[0] !== p2[0] || c2[1] !== p2[1])) endFrom = c2;
    d += ` C${p(c1)} ${p(c2)} ${p(p2)}`;
  }
  return { d: closed ? `${d} Z` : d, startFrom, endFrom };
}

/** Pijlpunt op `tip`, in de richting van `from` naar `tip`, met de punten voor de omtrek. */
function arrowhead(kind: string, tip: Pt, from: Pt, c: Common): { svg: string; pts: Pt[] } {
  const dx = tip[0] - from[0];
  const dy = tip[1] - from[1];
  const len = Math.hypot(dx, dy);
  if (!len || !c.stroke) return { svg: "", pts: [] };
  const ux = dx / len;
  const uy = dy / len;
  const k = kind.startsWith("crowfoot") ? "bar" : kind;
  const diamond = k.startsWith("diamond");
  const size = Math.min(k === "arrow" ? 25 : diamond ? 12 : 15, len * (diamond ? 0.25 : 0.5));
  const at = (back: number, side: number): Pt => [tip[0] - ux * back - uy * side, tip[1] - uy * back + ux * side];
  const pts = (list: Pt[]) => list.map((q) => `${r2(q[0])},${r2(q[1])}`).join(" ");
  const solid = `stroke="${c.stroke}" stroke-width="${r2(c.sw)}" stroke-linejoin="round" stroke-linecap="round"`;
  const spread = Math.tan((25 * Math.PI) / 180) * size;
  const outline = [at(0, size), at(0, -size), at(size * 2, size), at(size * 2, -size)];
  const svg = (() => {
    if (k === "triangle" || k === "triangle_outline")
      return `<polygon points="${pts([tip, at(size, spread), at(size, -spread)])}" fill="${k === "triangle" ? c.stroke : "none"}" ${solid}/>`;
    if (k === "dot" || k === "circle" || k === "circle_outline") {
      const [cx, cy] = at(size / 2, 0);
      return `<circle cx="${r2(cx)}" cy="${r2(cy)}" r="${r2(size / 2)}" fill="${k === "circle_outline" ? "none" : c.stroke}" ${solid}/>`;
    }
    if (k === "bar") return `<polyline points="${pts([at(0, size / 2), at(0, -size / 2)])}" fill="none" ${solid}/>`;
    if (diamond)
      return `<polygon points="${pts([tip, at(size, size / 2), at(size * 2, 0), at(size, -size / 2)])}" fill="${k === "diamond" ? c.stroke : "none"}" ${solid}/>`;
    return `<polyline points="${pts([at(size, spread), tip, at(size, -spread)])}" fill="none" ${solid}/>`;
  })();
  return { svg, pts: outline };
}

function textSvg(e: Record<string, unknown>, c: Common, cv: Canvas): string {
  const text = str(e.text).slice(0, MAX_TEXT_CHARS);
  const original = str(e.originalText).slice(0, MAX_TEXT_CHARS) || text;
  if (original.trim()) cv.texts.push({ text: original.replace(/\s+/g, " ").trim(), x: c.x, y: c.y });
  if (!text.trim() || !c.stroke) return "";
  const size = num(e.fontSize, 20, 1000) || 20;
  const lh = size * (num(e.lineHeight, 1.25, 10) || 1.25);
  const align = str(e.textAlign);
  const [anchor, ax] = align === "center" ? ["middle", c.x + c.w / 2] : align === "right" ? ["end", c.x + c.w] : ["start", c.x];
  const font = xml(FONTS[num(e.fontFamily, 1)] ?? SANS);
  const lines = text.split(/\r?\n/).slice(0, 500);
  cv.grow(
    [
      [c.x, c.y],
      [c.x + Math.max(c.w, 1), c.y + Math.max(c.h, lines.length * lh)],
    ],
    c.angle,
    c.x + c.w / 2,
    c.y + c.h / 2,
  );
  return lines
    .map(
      (line, i) =>
        `<text x="${r2(ax)}" y="${r2(c.y + i * lh + lh / 2 + size * 0.3)}" font-size="${r2(size)}" font-family="${font}" ` +
        `fill="${c.stroke}" text-anchor="${anchor}" xml:space="preserve">${xml(line)}</text>`,
    )
    .join("");
}

function elementSvg(e: Record<string, unknown>, scene: Scene, images: ReadonlyMap<string, string>, cv: Canvas): string {
  const type = str(e.type);
  const c = common(e);
  const cx = c.x + c.w / 2;
  const cy = c.y + c.h / 2;
  const corners: Pt[] = [
    [c.x, c.y],
    [c.x + c.w, c.y + c.h],
    [c.x + c.w, c.y],
    [c.x, c.y + c.h],
  ];
  const fill = cv.fill(str(e.fillStyle), color(e.backgroundColor, null));
  let body = "";
  let center: Pt = [cx, cy];
  switch (type) {
    case "rectangle": {
      const r = cornerRadius(e, c);
      cv.grow(corners, c.angle, cx, cy);
      body = `<rect x="${r2(c.x)}" y="${r2(c.y)}" width="${r2(c.w)}" height="${r2(c.h)}"${r ? ` rx="${r2(r)}" ry="${r2(r)}"` : ""} fill="${fill}" ${strokeAttrs(c)}/>`;
      break;
    }
    case "ellipse":
      cv.grow(corners, c.angle, cx, cy);
      body = `<ellipse cx="${r2(cx)}" cy="${r2(cy)}" rx="${r2(c.w / 2)}" ry="${r2(c.h / 2)}" fill="${fill}" ${strokeAttrs(c)}/>`;
      break;
    case "diamond": {
      cv.grow(corners, c.angle, cx, cy);
      const pts = [
        [cx, c.y],
        [c.x + c.w, cy],
        [cx, c.y + c.h],
        [c.x, cy],
      ];
      body = `<polygon points="${pts.map((q) => `${r2(q[0])},${r2(q[1])}`).join(" ")}" fill="${fill}" ${strokeAttrs(c)}/>`;
      break;
    }
    case "frame":
    case "magicframe": {
      cv.grow([...corners, [c.x, c.y - 24]], c.angle, cx, cy);
      const name = str(e.name).slice(0, 200) || (type === "magicframe" ? "AI Frame" : "Frame");
      cv.texts.push({ text: name, x: c.x, y: c.y - 24 });
      body =
        `<rect x="${r2(c.x)}" y="${r2(c.y)}" width="${r2(c.w)}" height="${r2(c.h)}" rx="8" ry="8" fill="none" stroke="#adb5bd" stroke-width="1"/>` +
        `<text x="${r2(c.x)}" y="${r2(c.y - 8)}" font-size="14" font-family="${SANS}" fill="#868e96">${xml(name)}</text>`;
      break;
    }
    case "line":
    case "arrow":
    case "freedraw": {
      const pts = pointsOf(e, c);
      if (pts.length === 0) return "";
      if (pts.length === 1) pts.push([pts[0][0] + 0.01, pts[0][1]]);
      const xs = pts.map((q) => q[0]);
      const ys = pts.map((q) => q[1]);
      center = [(Math.min(...xs) + Math.max(...xs)) / 2, (Math.min(...ys) + Math.max(...ys)) / 2];
      cv.grow(pts, c.angle, center[0], center[1]);
      const closed = type === "line" && e.polygon === true;
      const smooth = type !== "freedraw" && !!e.roundness && e.elbowed !== true;
      const path = pathOf(pts, smooth, closed);
      const width = type === "freedraw" ? c.sw * 1.5 : c.sw;
      body = `<path d="${path.d}" fill="${closed ? fill : "none"}" ${strokeAttrs(c, width)}/>`;
      if (type === "arrow") {
        const start = typeof e.startArrowhead === "string" ? e.startArrowhead : null;
        const end = e.endArrowhead === undefined ? "arrow" : typeof e.endArrowhead === "string" ? e.endArrowhead : null;
        for (const [kind, tip, from] of [
          [start, pts[0], path.startFrom],
          [end, pts[pts.length - 1], path.endFrom],
        ] as const) {
          if (!kind) continue;
          const head = arrowhead(kind, tip, from, c);
          body += head.svg;
          cv.grow(head.pts, c.angle, center[0], center[1]);
        }
      }
      break;
    }
    case "text":
      body = textSvg(e, c, cv);
      break;
    case "image": {
      cv.grow(corners, c.angle, cx, cy);
      const id = str(e.fileId);
      const file = id ? scene.files[id] : undefined;
      const src = imageUrl(images.get(id)) ?? imageUrl(file && typeof file === "object" ? (file as { dataURL?: unknown }).dataURL : null);
      if (src) {
        body = `<image href="${src}" x="${r2(c.x)}" y="${r2(c.y)}" width="${r2(c.w)}" height="${r2(c.h)}" preserveAspectRatio="none"/>`;
      } else {
        cv.missingImages++;
        body = `<rect x="${r2(c.x)}" y="${r2(c.y)}" width="${r2(c.w)}" height="${r2(c.h)}" fill="#f1f3f5" stroke="#adb5bd" stroke-dasharray="6 6"/>`;
      }
      break;
    }
    case "embeddable":
    case "iframe":
      cv.grow(corners, c.angle, cx, cy);
      cv.embeds++;
      body = `<rect x="${r2(c.x)}" y="${r2(c.y)}" width="${r2(c.w)}" height="${r2(c.h)}" fill="#f8f9fa" stroke="#adb5bd" stroke-dasharray="6 6"/>`;
      break;
    case "selection":
      return "";
    default:
      cv.unknown++;
      return "";
  }
  if (!body) return "";
  const attrs: string[] = [];
  if (c.angle) attrs.push(`transform="rotate(${r2((c.angle * 180) / Math.PI)} ${r2(center[0])} ${r2(center[1])})"`);
  if (c.opacity < 1) attrs.push(`opacity="${r2(c.opacity)}"`);
  return attrs.length ? `<g ${attrs.join(" ")}>${body}</g>` : body;
}

function svgUrl(svg: string): string {
  const bytes = new TextEncoder().encode(svg);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return `data:image/svg+xml;base64,${btoa(bin)}`;
}

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

function draw(scene: Scene, images: ReadonlyMap<string, string>): DrawingResult {
  const cv = new Canvas();
  const live = scene.elements.filter(
    (e): e is Record<string, unknown> => !!e && typeof e === "object" && (e as { isDeleted?: unknown }).isDeleted !== true,
  );
  for (const e of live.slice(0, MAX_ELEMENTS)) {
    const svg = elementSvg(e, scene, images, cv);
    if (svg) cv.parts.push(svg);
  }
  const notices: string[] = [];
  if (live.length > MAX_ELEMENTS) notices.push(tx("notesUi.excalidraw.onlyTheFirstMaxElements", { MAX_ELEMENTS, liveCount: live.length }));
  if (cv.missingImages) notices.push(tx("notesUi.excalidraw.vNotFound", { v: plural(cv.missingImages, tx("notesUi.excalidraw.image"), tx("notesUi.excalidraw.images")) }));
  if (cv.embeds) notices.push(tx("notesUi.excalidraw.vNotShown", { v: plural(cv.embeds, tx("notesUi.excalidraw.embeddedWebPage"), tx("notesUi.excalidraw.embeddedWebPages")) }));
  if (cv.unknown) notices.push(tx("notesUi.excalidraw.vSkipped", { v: plural(cv.unknown, tx("notesUi.excalidraw.unknownElement"), tx("notesUi.excalidraw.unknownElements")) }));
  const texts = cv.texts
    .sort((a, b) => Math.round(a.y / 10) - Math.round(b.y / 10) || a.x - b.x)
    .slice(0, MAX_TEXTS)
    .map((t) => t.text);
  if (!cv.box || !cv.parts.length) return { url: null, width: 0, height: 0, texts, notices };
  const x = cv.box.x1 - PADDING;
  const y = cv.box.y1 - PADDING;
  const width = Math.max(1, cv.box.x2 - cv.box.x1 + 2 * PADDING);
  const height = Math.max(1, cv.box.y2 - cv.box.y1 + 2 * PADDING);
  const background = scene.background
    ? `<rect x="${r2(x)}" y="${r2(y)}" width="${r2(width)}" height="${r2(height)}" fill="${scene.background}"/>`
    : "";
  const svg =
    `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${r2(x)} ${r2(y)} ${r2(width)} ${r2(height)}" ` +
    `width="${Math.ceil(width)}" height="${Math.ceil(height)}">` +
    (cv.defs.length ? `<defs>${cv.defs.join("")}</defs>` : "") +
    background +
    cv.parts.join("") +
    "</svg>";
  return { url: svgUrl(svg), width: Math.ceil(width), height: Math.ceil(height), texts, notices };
}

const cache = new Map<string, DrawingResult>();
const CACHE_SIZE = 16;
const CACHE_MAX_CHARS = 2 * 1024 * 1024;

/**
 * Tekent een tekening: `md` = de hele X.excalidraw.md, `json` = een X.excalidraw. `images` geeft per
 * bestands-id de data:-URL van een afbeelding uit "## Embedded Files" (enkel wat al ontsleuteld is).
 */
export function renderDrawing(source: string, kind: DrawingKind, images: ReadonlyMap<string, string> = new Map()): DrawingResult {
  if (source.length > MAX_SOURCE_CHARS) return { url: null, width: 0, height: 0, texts: [], notices: [], error: tx("notesUi.excalidraw.theDrawingIsTooBig") };
  const key = `${kind}\u0000${[...images.keys()].sort().join(",")}\u0000${source}`;
  const hit = cache.get(key);
  if (hit) {
    cache.delete(key);
    cache.set(key, hit);
    return hit;
  }
  const scene = parseScene(source, kind);
  const result = typeof scene === "string" ? { url: null, width: 0, height: 0, texts: [], notices: [], error: scene } : draw(scene, images);
  // Enkel kleine tekeningen onthouden: de sleutel is de hele tekst.
  if (source.length <= CACHE_MAX_CHARS) {
    cache.set(key, result);
    if (cache.size > CACHE_SIZE) cache.delete(cache.keys().next().value!);
  }
  return result;
}
