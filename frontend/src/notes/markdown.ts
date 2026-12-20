// Markdown naar HTML met de Obsidian-uitbreidingen: [[wikilinks]], ![[embeds]], #tags,
// ==markeren==, %%commentaar%%, > [!callouts], taken, eigenschappen, voetnoten, $wiskunde$,
// Mermaid en code-kleuren. Daarbovenop een eigen ||geheim|| dat wazig blijft tot je erop
// klikt. Alles gaat door DOMPurify.

import DOMPurify from "dompurify";
import { Marked, type Tokens } from "marked";
import markedFootnote from "marked-footnote";
import type { DiagramResolver } from "./diagrams";
import { loadedExtras, loadExtras } from "./extras";
import type { BaseCell, BaseResult } from "./bases";
import type { DrawingKind, DrawingResult } from "./excalidraw";
import type { DvResult, DvValue } from "./dataview";
import { taskRef, type QueryResult, type Task } from "./tasks";
import {
  appLinkName,
  BLOCK_ID_RE,
  isAppLink,
  isExcalidraw,
  maskCode,
  notePath,
  parseLinkInner,
  sectionOf,
  slug,
  splitFrontmatter,
  type NoteIndex,
  type Properties,
} from "./model";
import { baseName, extOf, formatSize, isImage, looksLikeFile, textOfDataUrl, type FileResolver } from "./files";
import { t as tx } from "../i18n";

export interface AppRef {
  name: string;
  href: string;
  url: string | null;
}

export interface RenderContext {
  index: NoteIndex;
  apps: AppRef[];
  /** Bijlagen; zonder resolver worden ze als ontbrekend getoond (bv. in de versiegeschiedenis). */
  files?: FileResolver;
  /** Mermaid-diagrammen; zonder resolver wordt de broncode getoond. */
  diagrams?: DiagramResolver;
  /** ```tasks-zoekopdrachten over alle notities; zonder wordt de broncode getoond. */
  tasks?: (source: string) => QueryResult;
  /** ```dataview-blokken (plugin Dataview-lite); zonder wordt de broncode getoond. */
  dataview?: (source: string) => DvResult;
  /** Obsidian Bases (plugin Bases): ```base-blokken en ![[X.base]]; zonder blijft het broncode of een bijlage. */
  bases?: (source: string, opts: { view?: string | null; self?: string }) => BaseResult | null;
  /**
   * Excalidraw-tekeningen (plugin Excalidraw): ![[X.excalidraw]] en een geopende X.excalidraw.md tonen de
   * tekening. null = de tekenmodule laadt nog. Zonder blijft het tekst of een bijlage, zoals voorheen.
   */
  excalidraw?: (source: string, kind: DrawingKind, images: ReadonlyMap<string, string>) => DrawingResult | null;
  /** Id van de getoonde notitie: `this` in een base. Ingesloten notities staan achteraan in `trail`. */
  self?: string;
  /** Diepte van ingesloten notities; stopt bij 2 (en bij lussen). */
  depth?: number;
  trail?: string[];
}

const esc = (s: string) =>
  s.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]!);

const CALLOUTS: Record<string, string> = {
  get note() { return tx("notesUi.markdown.note"); },
  info: "Info",
  tip: "Tip",
  hint: "Tip",
  get important() { return tx("notesUi.markdown.important"); },
  get success() { return tx("notesUi.markdown.success"); },
  get check() { return tx("notesUi.markdown.success"); },
  get done() { return tx("notesUi.markdown.done"); },
  get question() { return tx("notesUi.markdown.question"); },
  get help() { return tx("notesUi.markdown.question"); },
  get faq() { return tx("notesUi.markdown.question"); },
  get warning() { return tx("notesUi.markdown.warning"); },
  get caution() { return tx("notesUi.markdown.warning"); },
  get attention() { return tx("notesUi.markdown.warning"); },
  get failure() { return tx("notesUi.markdown.failed"); },
  get fail() { return tx("notesUi.markdown.failed"); },
  get missing() { return tx("notesUi.markdown.missing"); },
  get danger() { return tx("notesUi.markdown.danger"); },
  get error() { return tx("notesUi.markdown.error"); },
  bug: "Bug",
  get example() { return tx("notesUi.markdown.example"); },
  get quote() { return tx("notesUi.markdown.quote"); },
  get cite() { return tx("notesUi.markdown.quote"); },
  get abstract() { return tx("notesUi.markdown.summary"); },
  get summary() { return tx("notesUi.markdown.summary"); },
  get tldr() { return tx("notesUi.markdown.summary"); },
  get todo() { return tx("notesUi.markdown.toDo"); },
};

function calloutTone(type: string): string {
  if (["warning", "caution", "attention", "question", "help", "faq"].includes(type)) return "warn";
  if (["failure", "fail", "missing", "danger", "error", "bug"].includes(type)) return "bad";
  if (["success", "check", "done"].includes(type)) return "good";
  if (["example", "quote", "cite", "abstract", "summary", "tldr"].includes(type)) return "neutral";
  return "info";
}

/** Breedte uit Obsidian-syntax: ![[foto.png|300]] of ![[foto.png|300x200]]. */
function widthAttr(alias: string | null | undefined): string {
  const m = /^(\d{1,4})(?:x(\d{1,4}))?$/.exec(alias?.trim() ?? "");
  return m ? ` width="${m[1]}"${m[2] ? ` height="${m[2]}"` : ""}` : "";
}

function fileHtml(target: string, ctx: RenderContext, embed: boolean, alias?: string | null, alt?: string): string | null {
  const f = ctx.files?.find(target);
  if (!f) {
    if (!looksLikeFile(target)) return null;
    return tx("notesUi.markdown.spanClassEmbedMissingAttachment", { v: esc(target) });
  }
  if (embed && isImage(f.name)) {
    const url = ctx.files!.dataUrl(f.id);
    if (url) return `<img class="note-img" src="${esc(url)}" alt="${esc(alias && !widthAttr(alias) ? alias : alt ?? f.name)}"${widthAttr(alias)}>`;
    if (ctx.files!.broken(f.id)) return tx("notesUi.markdown.spanClassEmbedMissingImage", { v: esc(f.name) });
    ctx.files!.request(f.id);
    return tx("notesUi.markdown.spanClassFileLoadingDecrypting", { v: esc(f.name) });
  }
  const label = alias && !widthAttr(alias) ? alias : f.name;
  return tx("notesUi.markdown.aClassFileLinkData", { v: esc(f.id), v2: esc(formatSize(f.size)), v3: esc(label) });
}

function linkHtml(inner: string, ctx: RenderContext): string {
  const { target, heading, alias } = parseLinkInner(inner);
  const label = esc(alias ?? (heading && target ? `${target} › ${heading}` : heading ?? target));
  if (isAppLink(target)) {
    const name = appLinkName(target);
    const app = ctx.apps.find((a) => a.name.toLowerCase() === name.toLowerCase());
    if (!app) return tx("notesUi.markdown.spanClassWikilinkUnresolvedTitle", { v: esc(alias ?? name) });
    return `<a class="wikilink app-link" href="${esc(app.href)}" data-app="1">${esc(alias ?? app.name)}</a>`;
  }
  if (target && !ctx.index.resolve(target)) {
    const file = fileHtml(target, ctx, false, alias);
    if (file) return file;
  }
  if (!target && heading) return `<a class="wikilink" data-heading="${esc(slug(heading))}">${label}</a>`;
  const note = ctx.index.resolve(target);
  if (!note) return tx("notesUi.markdown.aClassWikilinkUnresolvedData", { v: esc(target), label });
  return `<a class="wikilink" data-note="${esc(note.id)}"${heading ? ` data-heading="${esc(slug(heading))}"` : ""}>${label}</a>`;
}

/** Een .base-bijlage, ingesloten als ![[Boeken.base]] of ![[Boeken.base#Weergave]]. */
function baseEmbedHtml(target: string, view: string | null, ctx: RenderContext): string | null {
  const f = ctx.files?.find(target);
  if (!f || !ctx.bases) return null;
  const title = `${baseName(f.name).replace(/\.base$/i, "")}${view ? ` › ${view}` : ""}`;
  if (f.size > BASE_MAX_BYTES) return tx("notesUi.markdown.spanClassEmbedMissingBase", { v: esc(f.name) });
  const url = ctx.files!.dataUrl(f.id);
  const source = url ? textOfDataUrl(url) : null;
  if (url && source === null) return tx("notesUi.markdown.spanClassEmbedMissingBase2", { v: esc(f.name) });
  if (source === null) {
    if (ctx.files!.broken(f.id)) return tx("notesUi.markdown.spanClassEmbedMissingBase3", { v: esc(f.name) });
    ctx.files!.request(f.id);
    return tx("notesUi.markdown.spanClassFileLoadingDecrypting2", { v: esc(f.name) });
  }
  return baseHtml(ctx.bases(source, { view, self: selfOf(ctx) }), title);
}

/** Een .base is klein (YAML); groter is geen base om in de browser door te rekenen. */
const BASE_MAX_BYTES = 1024 * 1024;

const selfOf = (ctx: RenderContext) => (ctx.trail?.length ? ctx.trail[ctx.trail.length - 1] : ctx.self);

// ------------------------------------------------------------ Excalidraw (plugin excalidraw)

/** De export die Obsidian Excalidraw naast de tekening bewaart (Auto-export SVG/PNG), op naam. */
const EXPORTS = ["svg", "light.svg", "png", "light.png", "dark.svg", "dark.png"];

function drawingExport(stem: string, ctx: RenderContext) {
  if (!stem) return null;
  for (const ext of EXPORTS) {
    const f = ctx.files?.find(`${stem}.${ext}`);
    if (f) return f;
  }
  return null;
}

/** Afbeeldingen uit "## Embedded Files" (`id: [[foto.png]]`) die al ontsleuteld zijn; de rest wordt gevraagd. */
function drawingImages(md: string, ctx: RenderContext): Map<string, string> {
  const images = new Map<string, string>();
  const at = md.search(/^#{1,2} Embedded files?\s*$/im);
  if (at < 0 || !ctx.files) return images;
  for (const m of md.slice(at).matchAll(/^([\w-]+):\s*!?\[\[([^\]|#]+)[^\]]*\]\]/gm)) {
    const f = ctx.files.find(m[2].trim());
    if (!f || !isImage(f.name)) continue;
    const url = ctx.files.dataUrl(f.id);
    if (url) images.set(m[1], url);
    else if (!ctx.files.broken(f.id)) ctx.files.request(f.id);
  }
  return images;
}

/** Notitietekst boven de tekening (vóór "# Excalidraw Data"), zonder de waarschuwing van de plugin. */
function drawingIntro(content: string): string {
  const cut = content.search(/^(?:%%[ \t]*\r?\n(?:[ \t]*\r?\n)*)?#{1,2} (?:Excalidraw Data|Text Elements|Drawing)[ \t]*$/m);
  return (cut >= 0 ? content.slice(0, cut) : "").replace(/^==⚠\s+Switch to EXCALIDRAW VIEW[^\n]*$/gm, "").trim();
}

/**
 * Een tekening: de export uit Obsidian als die er is, anders de eigen weergave. `read` geeft de bron
 * (Markdown of JSON) of, zolang een bijlage ontsleutelt, kant-en-klare HTML.
 */
function drawingHtml(
  opts: { stem: string; title: string; head: string; alias?: string | null; kind: DrawingKind },
  read: () => string | { html: string },
  ctx: RenderContext,
): string {
  const { stem, title, head, alias, kind } = opts;
  const wrap = (inner: string) => `<div class="${head ? "embed excalidraw" : "excalidraw"}">${head}${inner}</div>`;
  const exported = drawingExport(stem, ctx);
  if (exported) return wrap(fileHtml(exported.name, ctx, true, alias, tx("notesUi.markdown.drawingTitle", { title })) ?? "");
  const source = read();
  if (typeof source !== "string") return wrap(source.html);
  const result = ctx.excalidraw!(source, kind, kind === "md" ? drawingImages(source, ctx) : new Map());
  if (!result) return wrap(tx("notesUi.markdown.spanClassFileLoadingLoading", { v: esc(title) }));
  if (result.error) return wrap(tx("notesUi.markdown.spanClassEmbedMissingDrawing", { v: esc(title), v2: esc(result.error) }));
  const img = result.url
    ? `<img class="note-img excalidraw-img" src="${esc(result.url)}" alt="${esc(tx("notesUi.markdown.drawingTitle", { title }))}"${widthAttr(alias)}>`
    : tx("notesUi.markdown.pClassSmallMutedEmpty");
  const extra = result.notices.length ? ` (${esc(result.notices.join(", "))})` : "";
  const note =
    tx("notesUi.markdown.pClassSmallMutedExcalidraw", { extra }) +
    tx("notesUi.markdown.emAutoExportSvgEm");
  const texts = result.texts.length
    ? tx("notesUi.markdown.detailsClassExcalidrawTextsSummary", { textsCount: result.texts.length }) +
      result.texts.map((t) => `<li>${esc(t)}</li>`).join("") +
      "</ul></details>"
    : "";
  return wrap(img + note + texts);
}

/** ![[X.excalidraw]] als bijlage: een oudere tekening (enkel JSON), naast een eventuele export X.svg. */
function drawingFileHtml(target: string, alias: string | null | undefined, ctx: RenderContext): string | null {
  const f = ctx.files?.find(target);
  if (!f) return null;
  const stem = f.name.replace(/\.excalidraw$/i, "");
  const title = baseName(stem);
  const head = tx("notesUi.markdown.divClassEmbedTitleA", { v: esc(f.id), v2: esc(baseName(f.name)) });
  return drawingHtml({ stem, title, head, alias, kind: "json" }, () => {
    if (f.size > DRAWING_MAX_BYTES) return { html: tx("notesUi.markdown.spanClassEmbedMissingDrawing2", { v: esc(f.name) }) };
    const url = ctx.files!.dataUrl(f.id);
    const source = url ? textOfDataUrl(url) : null;
    if (url && source === null) return { html: tx("notesUi.markdown.spanClassEmbedMissingDrawing3", { v: esc(f.name) }) };
    if (source !== null) return source;
    if (ctx.files!.broken(f.id)) return { html: tx("notesUi.markdown.spanClassEmbedMissingDrawing4", { v: esc(f.name) }) };
    ctx.files!.request(f.id);
    return { html: tx("notesUi.markdown.spanClassFileLoadingDecrypting3", { v: esc(f.name) }) };
  }, ctx);
}

/** Een tekening als bijlage ontsleutelt en leest de browser zelf; groter laat hij liggen. */
const DRAWING_MAX_BYTES = 16 * 1024 * 1024;

function embedHtml(inner: string, ctx: RenderContext): string {
  const { target, heading, alias } = parseLinkInner(inner);
  const note = ctx.index.resolve(target);
  if (note && ctx.excalidraw && note.kind !== "canvas" && isExcalidraw(note)) {
    const head = `<div class="embed-title"><a class="wikilink" data-note="${esc(note.id)}">${esc(note.title)}</a></div>`;
    return drawingHtml({ stem: notePath(note), title: note.title.replace(/\.excalidraw$/i, ""), head, alias, kind: "md" }, () => note.body, ctx);
  }
  if (!note && ctx.excalidraw && extOf(target) === "excalidraw") {
    const drawing = drawingFileHtml(target, alias, ctx);
    if (drawing) return drawing;
  }
  if (!note && ctx.bases && extOf(target) === "base") {
    const base = baseEmbedHtml(target, heading, ctx);
    if (base) return base;
  }
  if (!note) {
    const file = fileHtml(target, ctx, true, alias);
    if (file) return file;
  }
  if (!note) return linkHtml(inner, ctx);
  const trail = ctx.trail ?? [];
  if ((ctx.depth ?? 0) >= 2 || trail.includes(note.id)) return linkHtml(inner, ctx);
  // Eigenschappen (frontmatter) horen niet in de ingesloten tekst, zoals in Obsidian.
  const own = splitFrontmatter(note.body).content;
  const src = heading ? sectionOf(own, heading) : own;
  const body = renderBody(src ?? tx("notesUi.markdown.headingHeadingNotFound", { heading: heading ?? "" }), {
    ...ctx,
    depth: (ctx.depth ?? 0) + 1,
    trail: [...trail, note.id],
  });
  // Taken in een ingesloten notitie vink je af in die notitie zelf.
  const readOnly = body.replace(/data-task="\d+"/g, "disabled");
  return `<div class="embed"><div class="embed-title"><a class="wikilink" data-note="${esc(note.id)}">${esc(note.title)}${heading ? ` › ${esc(heading)}` : ""}</a></div>${readOnly}</div>`;
}

/** Wiskunde als MathML: de browser zet het zelf op, zonder stylesheet of inline stijlen. */
function mathHtml(tex: string, display: boolean): string {
  const { katex } = loadedExtras();
  if (!katex) {
    void loadExtras().catch(() => {});
    return `<code class="math-source">${esc(tex)}</code>`;
  }
  return katex.renderToString(tex, { output: "mathml", displayMode: display, throwOnError: false, strict: "ignore", trust: false });
}

const PRIORITY_SIGN = ["🔺", "⏫", "🔼", "", "🔽", "⏬"];

/** Resultaat van een ```tasks-blok; afvinken gebeurt in de notitie waar de taak staat. */
function tasksHtml(r: QueryResult): string {
  const item = (t: Task) => {
    const done = t.status === "done" || t.status === "cancelled";
    const meta = [
      PRIORITY_SIGN[t.priority],
      t.recurrence ? `🔁 ${esc(t.recurrence)}` : "",
      t.start ? `🛫 ${t.start}` : "",
      t.scheduled ? `⏳ ${t.scheduled}` : "",
      t.due ? `📅 ${t.due}` : "",
      t.done ? `✅ ${t.done}` : "",
    ].filter(Boolean);
    return (
      tx("notesUi.markdown.liClassTaskItemWord", { word: done ? " task-done" : "", v: esc(taskRef(t)), word2: done ? " checked" : "" }) +
      `<span class="task-desc">${esc(t.description)}</span>` +
      (meta.length ? ` <span class="task-meta">${meta.join(" ")}</span>` : "") +
      ` <a class="wikilink task-source" data-note="${esc(t.noteId)}">${esc(t.noteTitle)}</a></li>`
    );
  };
  const errors = r.errors.map((e) => `<div class="small task-error">${esc(e)}</div>`).join("");
  const groups = r.groups
    .map((g) => `${g.name ? `<div class="task-group">${esc(g.name)}</div>` : ""}<ul class="task-list">${g.tasks.map(item).join("")}</ul>`)
    .join("");
  const count = `<div class="small muted">${r.total} ${r.total === 1 ? tx("notesUi.markdown.task") : "taken"}</div>`;
  return `<div class="task-query">${errors}${groups}${count}</div>`;
}

function dvCell(v: DvValue, ctx: RenderContext): string {
  if (v === null || v === undefined) return '<span class="muted">-</span>';
  if (Array.isArray(v)) return v.map((x) => dvCell(x, ctx)).join(", ");
  const s = String(v);
  const link = /^\[\[([^\]]+)\]\]$/.exec(s);
  if (link) {
    const target = link[1].split("|");
    const note = ctx.index.resolve(target[0]);
    if (note) return `<a class="wikilink" data-note="${esc(note.id)}">${esc(target[1] ?? note.title)}</a>`;
  }
  return esc(s);
}

/** Resultaat van een ```dataview-blok; taken van `TASK` vink je hier af, in de notitie waar ze staan. */
function dataviewHtml(r: DvResult, ctx: RenderContext): string {
  if (r.error) return `<div class="dataview"><div class="small task-error">Dataview: ${esc(r.error)}</div></div>`;
  const link = (id: string, title: string) => `<a class="wikilink" data-note="${esc(id)}">${esc(title)}</a>`;
  if (r.kind === "task") {
    const groups = r.tasks ?? [];
    const n = groups.reduce((a, g) => a + g.tasks.length, 0);
    const item = (t: Task) => {
      const done = t.status === "done" || t.status === "cancelled";
      const due = t.due ? ` <span class="small muted">📅 ${esc(t.due)}</span>` : "";
      const cls = t.status === "cancelled" ? " task-cancelled" : "";
      return tx("notesUi.markdown.liClassTaskListItem", { cls, v: esc(taskRef(t)), word: done ? " checked" : "", v2: esc(t.description), due });
    };
    const body = groups
      .map((g) => `<div class="dv-task-note">${link(g.note.id, g.note.title)}<ul class="contains-task-list">${g.tasks.map(item).join("")}</ul></div>`)
      .join("");
    return `<div class="dataview">${body}<div class="small muted">${n} ${n === 1 ? tx("notesUi.markdown.task") : "taken"}</div></div>`;
  }
  const count = `<div class="small muted">${r.rows.length} ${r.rows.length === 1 ? tx("notesUi.markdown.result") : tx("notesUi.markdown.results")}</div>`;
  if (r.kind === "list") {
    const items = r.rows
      .map(({ note, values }) => {
        const extra = r.columns.length ? `: ${dvCell(values[0], ctx)}` : "";
        return `<li>${r.withoutId && r.columns.length ? dvCell(values[0], ctx) : link(note.id, note.title) + extra}</li>`;
      })
      .join("");
    return `<div class="dataview"><ul>${items}</ul>${count}</div>`;
  }
  const head = [...(r.withoutId ? [] : [tx("notesUi.markdown.file")]), ...r.columns.map((c) => c.label)];
  const rows = r.rows
    .map(
      ({ note, values }) =>
        `<tr>${r.withoutId ? "" : `<td>${link(note.id, note.title)}</td>`}${values.map((v) => `<td>${dvCell(v, ctx)}</td>`).join("")}</tr>`,
    )
    .join("");
  return `<div class="dataview"><table><thead><tr>${head.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${rows}</tbody></table>${count}</div>`;
}

function baseCell(c: BaseCell): string {
  if (c.error) return `<span class="muted" title="${esc(c.error)}">⚠</span>`;
  if (!c.parts.length) return '<span class="muted">-</span>';
  return c.parts
    .map((p) => {
      if (p.noteId) return `<a class="wikilink" data-note="${esc(p.noteId)}">${esc(p.text)}</a>`;
      if (p.url) return `<a href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">${esc(p.text)}</a>`;
      return esc(p.text);
    })
    .join("");
}

/** Een Obsidian Base als tabel, alleen lezen; wat VaultX niet kent, staat eronder uitgelegd. Null = de engine laadt nog. */
function baseHtml(r: BaseResult | null, title?: string): string {
  const head = title ? `<div class="embed-title">${esc(title)}</div>` : "";
  if (!r) return tx("notesUi.markdown.divClassDataviewBaseView", { head });
  if (r.error) return `<div class="dataview base-view">${head}<div class="small task-error">Base: ${esc(r.error)}</div></div>`;
  const n = r.columns.length;
  const rows = r.groups
    .map((g) => {
      const label = r.groups.length > 1 || g.label !== null ? `<tr class="base-group"><th colspan="${n}" scope="colgroup">${esc(g.label ?? tx("notesUi.markdown.empty"))} <span class="muted">${g.rows.length}</span></th></tr>` : "";
      return label + g.rows.map((row) => `<tr>${row.cells.map((c) => `<td>${baseCell(c)}</td>`).join("")}</tr>`).join("");
    })
    .join("");
  const foot = r.summaries
    ? `<tfoot><tr>${r.summaries.map((x) => `<td>${x ? `<span class="muted">${esc(x.label)}</span> ${esc(x.value ?? "-")}` : ""}</td>`).join("")}</tr></tfoot>`
    : "";
  const what = r.shown < r.matched ? tx("notesUi.markdown.shownOfMatchedResults", { shown: r.shown, matched: r.matched }) : `${r.shown} ${r.shown === 1 ? tx("notesUi.markdown.result") : tx("notesUi.markdown.results")}`;
  const others = r.views.filter((v) => v !== r.view);
  const meta = [r.views.length > 1 ? tx("notesUi.markdown.viewV", { v: esc(r.view) }) : "", what, others.length ? tx("notesUi.markdown.alsoViews", { views: others.map(esc).join(", ") }) : ""].filter(Boolean).join(" · ");
  const notices = r.notices.length ? `<ul class="small muted base-notices">${r.notices.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : "";
  return (
    `<div class="dataview base-view">${head}<table><thead><tr>${r.columns.map((c) => `<th scope="col">${esc(c.label)}</th>`).join("")}</tr></thead>` +
    `<tbody>${rows}</tbody>${foot}</table><div class="small muted">${meta}</div>${notices}</div>`
  );
}

function codeHtml(text: string, lang: string | undefined, ctx: RenderContext): string {
  const l = (lang ?? "").trim().split(/\s+/)[0] ?? "";
  if (l.toLowerCase() === "mermaid" && ctx.diagrams) {
    const d = ctx.diagrams.get(text);
    if (!d) {
      ctx.diagrams.request(text);
      return `<div class="diagram diagram-loading">Diagram tekenen…</div>`;
    }
    if ("url" in d) return `<div class="diagram"><img src="${esc(d.url)}" alt="Mermaid-diagram"></div>`;
    return `<div class="diagram diagram-error"><div class="small">Mermaid: ${esc(d.error)}</div><pre><code>${esc(text)}</code></pre></div>`;
  }
  if (l.toLowerCase() === "tasks" && ctx.tasks) return tasksHtml(ctx.tasks(text));
  if (l.toLowerCase() === "dataview" && ctx.dataview) return dataviewHtml(ctx.dataview(text), ctx);
  if (l.toLowerCase() === "base" && ctx.bases) return baseHtml(ctx.bases(text, { self: selfOf(ctx) }));
  if (l.toLowerCase() === "math" || l.toLowerCase() === "latex") return `<div class="math-block">${mathHtml(text, true)}</div>`;
  const { highlight } = loadedExtras();
  if (!highlight) void loadExtras().catch(() => {});
  const colored = highlight ? highlight(text, l) : null;
  const label = l ? `<span class="code-lang">${esc(l)}</span>` : "";
  return tx("notesUi.markdown.divClassCodeBlockLabel", { label, v: l ? ` language-${esc(l)}` : "", v2: colored ?? esc(text) });
}

function makeMarked(ctx: RenderContext): Marked {
  let task = 0;
  const m = new Marked({ gfm: true, breaks: true });
  m.use(markedFootnote({ description: tx("notesUi.markdown.footnotes"), prefixId: "voetnoot-" }));
  m.use({
    extensions: [
      {
        name: "mathBlock",
        level: "block",
        start: (src: string) => src.match(/^\$\$/m)?.index,
        tokenizer(src: string) {
          const r = /^\$\$([\s\S]+?)\$\$[ \t]*(?:\n|$)/.exec(src);
          if (r) return { type: "mathBlock", raw: r[0], text: r[1].trim() };
          return undefined;
        },
        renderer: (t) => `<div class="math-block">${mathHtml((t as unknown as { text: string }).text, true)}</div>\n`,
      },
      {
        name: "math",
        level: "inline",
        start: (src: string) => src.indexOf("$"),
        tokenizer(src: string) {
          const r = /^\$\$([^$]+?)\$\$/.exec(src) ?? /^\$(?![\s$])([^$\n]*?[^\s\\$])\$(?!\d)/.exec(src);
          if (r) return { type: "math", raw: r[0], text: r[1], display: r[0].startsWith("$$") };
          return undefined;
        },
        renderer: (t) => {
          const { text, display } = t as unknown as { text: string; display: boolean };
          return mathHtml(text, display);
        },
      },
      {
        name: "embed",
        level: "inline",
        start: (src: string) => src.indexOf("![["),
        tokenizer(src: string) {
          const r = /^!\[\[([^\][\n]+?)\]\]/.exec(src);
          if (r) return { type: "embed", raw: r[0], inner: r[1] };
          return undefined;
        },
        renderer: (t) => embedHtml((t as unknown as { inner: string }).inner, ctx),
      },
      {
        name: "wikilink",
        level: "inline",
        start: (src: string) => src.indexOf("[["),
        tokenizer(src: string) {
          const r = /^\[\[([^\][\n]+?)\]\]/.exec(src);
          if (r) return { type: "wikilink", raw: r[0], inner: r[1] };
          return undefined;
        },
        renderer: (t) => linkHtml((t as unknown as { inner: string }).inner, ctx),
      },
      {
        name: "tag",
        level: "inline",
        start(src: string) {
          const r = /(^|[\s(,;])#[\p{L}\p{N}_\-/]*[\p{L}_\-/]/u.exec(src);
          return r ? r.index + r[1].length : undefined;
        },
        tokenizer(src: string) {
          const r = /^#([\p{L}\p{N}_\-/]*[\p{L}_\-/][\p{L}\p{N}_\-/]*)/u.exec(src);
          if (r) return { type: "tag", raw: r[0], tag: r[1].replace(/\/+$/, "") };
          return undefined;
        },
        renderer: (t) => {
          const tag = (t as unknown as { tag: string }).tag;
          return `<a class="tag" data-tag="${esc(tag)}">#${esc(tag)}</a>`;
        },
      },
      {
        name: "highlight",
        level: "inline",
        start: (src: string) => src.indexOf("=="),
        tokenizer(this: { lexer: { inlineTokens: (s: string) => Tokens.Generic[] } }, src: string) {
          const r = /^==(?=\S)([\s\S]*?\S)==/.exec(src);
          if (r) return { type: "highlight", raw: r[0], tokens: this.lexer.inlineTokens(r[1]) };
          return undefined;
        },
        renderer(this: { parser: { parseInline: (t: Tokens.Generic[]) => string } }, t) {
          return `<mark>${this.parser.parseInline((t as Tokens.Generic).tokens ?? [])}</mark>`;
        },
      },
      {
        name: "secret",
        level: "inline",
        start: (src: string) => src.indexOf("||"),
        tokenizer(src: string) {
          const r = /^\|\|(?=\S)([^\n]*?\S)\|\|/.exec(src);
          if (r) return { type: "secret", raw: r[0], text: r[1] };
          return undefined;
        },
        renderer: (t) =>
          tx("notesUi.markdown.spanClassSecretTabindex0", { v: esc((t as unknown as { text: string }).text) }),
      },
    ],
    renderer: {
      code({ text, lang }) {
        return codeHtml(text, lang, ctx);
      },
      heading({ tokens, depth, text }) {
        return `<h${depth} data-heading="${esc(slug(text))}">${this.parser.parseInline(tokens)}</h${depth}>\n`;
      },
      checkbox({ checked }) {
        return tx("notesUi.markdown.inputTypeCheckboxAriaLabel", { v: task++, word: checked ? " checked" : "" });
      },
      link({ href, title, tokens }) {
        const text = this.parser.parseInline(tokens);
        // "//host" is protocol-relatief en dus extern, ook al begint het met een slash.
        const external = /^(https?:)?\/\//i.test(href);
        if (!/^(https?:|mailto:|\/|#)/i.test(href)) return text;
        return `<a href="${esc(href)}"${title ? ` title="${esc(title)}"` : ""}${external ? ' target="_blank" rel="noopener noreferrer"' : ""}>${text}</a>`;
      },
      image({ href, text }) {
        // Enkel eigen bijlagen. De CSP van VaultX laadt geen externe afbeeldingen (geen lekken naar derden).
        if (!/^[a-z]+:/i.test(href)) {
          let name = href;
          try {
            name = decodeURIComponent(href);
          } catch {
            /* geen geldige URL-codering: naam zoals hij is */
          }
          const file = fileHtml(name, ctx, true, text);
          if (file) return file;
        }
        return tx("notesUi.markdown.spanClassEmbedMissingImage2", { v: esc(text || href) });
      },
      blockquote({ tokens }) {
        const inner = this.parser.parse(tokens);
        const c = /^<p>\[!([A-Za-z-]+)\]([+-]?)[ \t]*([^\n<]*)(?:<br>\n?|\n|<\/p>\n?)/.exec(inner);
        if (!c) return `<blockquote>\n${inner}</blockquote>\n`;
        const type = c[1].toLowerCase();
        // c[3] komt uit HTML die marked al ontsnapt heeft: niet nog eens esc() (anders "Q&amp;A").
        const title = c[3].trim() || esc(CALLOUTS[type] || c[1]);
        let rest = inner.slice(c[0].length);
        if (!c[0].endsWith("</p>") && !c[0].endsWith("</p>\n")) rest = `<p>${rest}`;
        rest = rest.replace(/^<p><\/p>\n?/, "");
        const tag = c[2] ? "details" : "div";
        const open = c[2] === "+" ? " open" : "";
        const head = c[2] ? `<summary class="callout-title">${title}</summary>` : `<div class="callout-title">${title}</div>`;
        return `<${tag} class="callout callout-${calloutTone(type)}"${open}>${head}<div class="callout-body">${rest}</div></${tag}>\n`;
      },
    },
  });
  return m;
}

/**
 * Blok-ID's (` ^id` op het einde van een regel) verdwijnen uit de weergave en worden een onzichtbaar
 * anker, zodat [[notitie#^id]] er naartoe springt. Niet in codeblokken.
 */
function blockAnchors(content: string): string {
  const masked = maskCode(content).split("\n");
  return content
    .split("\n")
    .map((line, i) => {
      const m = BLOCK_ID_RE.exec(masked[i] ?? "");
      if (!m) return line;
      const anchor = `<span class="block-id" data-heading="${esc(slug(`^${m[2]}`))}"></span>`;
      return line.replace(BLOCK_ID_RE, (_all, lead: string) => `${lead}${anchor}`);
    })
    .join("\n");
}

/**
 * Inline voetnoten van Obsidian (`tekst^[uitleg]`) worden gewone voetnoten (`[^vx-1]` met de
 * definitie onderaan), zodat marked-footnote ze nummert. Niet in code.
 */
function inlineFootnotes(content: string): string {
  const masked = maskCode(content);
  const re = /\^\[([^\]\n]+)\]/g;
  const defs: string[] = [];
  let out = "";
  let last = 0;
  for (const m of masked.matchAll(re)) {
    const at = m.index ?? 0;
    const n = defs.length + 1;
    defs.push(`[^vx-${n}]: ${content.slice(at + 2, at + m[0].length - 1)}`);
    out += content.slice(last, at) + `[^vx-${n}]`;
    last = at + m[0].length;
  }
  if (!defs.length) return content;
  return `${out}${content.slice(last)}\n\n${defs.join("\n")}\n`;
}

/** Takenstatussen van Obsidian Tasks: `[/]` bezig, `[-]` geannuleerd (alleen weergave). */
function taskStatuses(html: string): string {
  return html.replace(/<li>(\s*<p>)?\[([/-])\]\s/g, (_all, p: string | undefined, mark: string) => {
    const cancelled = mark === "-";
    const label = cancelled ? "geannuleerd" : tx("notesUi.markdown.working");
    return (
      `<li class="task-status ${cancelled ? "task-cancelled" : "task-progress"}">${p ?? ""}` +
      `<input type="checkbox" disabled${cancelled ? " checked" : ""} aria-label="${label}" title="${label}"> `
    );
  });
}

/** Rendert notitietekst (zonder eigenschappen) naar veilige HTML. */
export function renderBody(content: string, ctx: RenderContext): string {
  const withoutComments = inlineFootnotes(blockAnchors(content.replace(/%%[\s\S]*?%%/g, "")));
  const html = taskStatuses(makeMarked(ctx).parse(withoutComments, { async: false }) as string);
  return DOMPurify.sanitize(html, PURIFY);
}

const PURIFY = {
  ADD_ATTR: ["target", "tabindex", "encoding", "displaystyle", "mathvariant", "stretchy", "fence", "separator", "lspace", "rspace", "accent", "columnalign"],
  ADD_TAGS: ["details", "summary"],
  FORBID_TAGS: ["style", "form", "iframe", "object", "embed"],
};

export function renderNote(body: string, ctx: RenderContext): { props: Properties; html: string } {
  const { props, content } = splitFrontmatter(body);
  const self = ctx.self ? ctx.index.byId.get(ctx.self) : undefined;
  if (ctx.excalidraw && isExcalidraw({ title: self?.title ?? "", body }) && /(?:^|\n)#{1,2} Drawing\r?\n/.test(body)) {
    // De geopende tekening: de tekening zelf, met de eigen notitietekst eronder.
    const title = (self?.title ?? tx("notesUi.markdown.drawing")).replace(/\.excalidraw$/i, "");
    const drawing = drawingHtml({ stem: self ? notePath(self) : "", title, head: "", kind: "md" }, () => body, ctx);
    const intro = drawingIntro(content);
    return { props, html: DOMPurify.sanitize(drawing, PURIFY) + (intro ? renderBody(intro, ctx) : "") };
  }
  return { props, html: renderBody(content, ctx) };
}
