// Backlog 96: dezelfde Markdown-weergave als Notities, voor de alleen-lezen media-viewer
// (backend/app/static/media_viewer.html). Gebouwd met `npm run viewer-md` naar
// backend/app/static/vendor/vaultx-markdown.iife.js; `npm run viewer-md:check` (CI) faalt als dat
// bestand niet meer klopt met deze code. Zonder KaTeX/highlight.js. Bijlagen (afbeeldingen inline,
// backlog 106) levert de viewer zelf aan: hij ontsleutelt ze uit de snapshot.
import { runDataview } from "../notes/dataview";
import { findFile, type FileResolver } from "../notes/files";
import { renderNote } from "../notes/markdown";
import { buildIndex, type Note, type NoteIndex } from "../notes/model";
import { allTasks, runQuery } from "../notes/tasks";

export interface ViewerNote {
  id: string;
  title: string;
  folder: string;
  body: string;
  updated?: string;
  kind?: string;
}

export function prepare(notes: ViewerNote[]): NoteIndex {
  const now = new Date().toISOString();
  return buildIndex(
    notes.map(
      (n): Note => ({
        v: 1,
        id: n.id,
        title: n.title,
        folder: n.folder ?? "",
        body: n.body ?? "",
        pinned: false,
        revision: 1,
        created_at: n.updated ?? now,
        updated_at: n.updated ?? now,
        deleted_at: null,
        ...(n.kind === "canvas" ? { kind: "canvas" as const } : {}),
      }),
    ),
  );
}

/** Bijlagen van de notities zoals de viewer ze kent (namen ontsleuteld, inhoud nog niet). */
export interface ViewerFiles {
  list: { id: string; name: string; size: number }[];
  /** data:-URL van een ontsleutelde afbeelding, of undefined zolang ze niet klaar is. */
  dataUrl: (id: string) => string | undefined;
  /** Ontsleutelen aanvragen; de viewer rendert de notitie opnieuw zodra het klaar is. */
  request: (id: string) => void;
  broken: (id: string) => boolean;
}

/** HTML (door DOMPurify) en eigenschappen van één notitie; links naar notities hebben data-note,
 * een bijlage die geen afbeelding is een link met data-file. */
export function render(
  index: NoteIndex,
  body: string,
  files?: ViewerFiles,
): { html: string; props: Record<string, unknown> } {
  const today = new Date().toISOString().slice(0, 10);
  const tasks = allTasks(index.notes);
  const resolver: FileResolver | undefined = files && {
    find: (name) => {
      const f = findFile(files.list, name);
      return f ? { ...f, created_at: "" } : null;
    },
    dataUrl: files.dataUrl,
    request: files.request,
    broken: files.broken,
  };
  return renderNote(body, {
    index,
    apps: [],
    files: resolver,
    tasks: (source) => runQuery(tasks, source, today),
    dataview: (source) => runDataview(source, index),
  });
}
