// Synchronisatie tussen een Obsidian-kluis (bestanden) en de notities in VaultX.
//
// - .md en .canvas worden VaultX-notities (titel = bestandsnaam, map = pad, inhoud = de hele tekst
//   met frontmatter). Zo werken alle Obsidian-plugins gewoon: zij zien gewone bestanden, VaultX
//   bewaart ze end-to-end versleuteld.
// - Alle andere bestanden (afbeeldingen, pdf's, .excalidraw, data van plugins) worden
//   VaultX-bijlagen met het pad als naam. Bijlagen zijn onveranderlijk: een nieuwe versie is een
//   nieuwe bijlage, de oude wordt weggehaald.
// - Conflict (beide kanten gewijzigd): de VaultX-versie komt op het pad, jouw lokale versie wordt
//   een kopie "<naam> (conflict JJJJ-MM-DD).md". Er gaat nooit stil iets verloren.
//
// Deze module kent Obsidian niet: main.ts geeft een LocalFs en een Remote mee, de tests ook.

export interface Doc {
  title: string;
  folder: string;
  body: string;
  pinned: boolean;
  kind?: "canvas";
}

export interface RemoteNote {
  id: string;
  revision: number;
  deleted: boolean;
  doc: Doc;
}

export interface RemoteFile {
  id: string;
  path: string;
}

export type UpdateResult = { revision: number } | { conflict: RemoteNote };

export interface Remote {
  listNotes(): Promise<RemoteNote[]>;
  createNote(doc: Doc): Promise<{ id: string; revision: number }>;
  updateNote(id: string, doc: Doc, baseRevision: number): Promise<UpdateResult>;
  trashNote(id: string): Promise<void>;
  listFiles(): Promise<RemoteFile[]>;
  uploadFile(path: string, data: Uint8Array): Promise<string>;
  downloadFile(id: string): Promise<Uint8Array>;
  deleteFile(id: string): Promise<void>;
}

export interface LocalFs {
  /** Alle bestanden van de kluis (paden met /), ook verborgen mappen. */
  list(): Promise<string[]>;
  readText(path: string): Promise<string>;
  writeText(path: string, text: string): Promise<void>;
  readBytes(path: string): Promise<Uint8Array>;
  writeBytes(path: string, data: Uint8Array): Promise<void>;
  remove(path: string): Promise<void>;
  rename(from: string, to: string): Promise<void>;
}

export interface NoteState {
  id: string;
  revision: number;
  hash: string;
  /** Pad van de VaultX-notitie bij de laatste sync (om een hernoeming in de web te zien). */
  rpath: string;
}

export interface FileState {
  id: string;
  hash: string;
}

export interface SyncState {
  notes: Record<string, NoteState>;
  files: Record<string, FileState>;
}

export interface SyncOptions {
  /** .obsidian (instellingen, thema's, plugins) mee synchroniseren. */
  syncConfig: boolean;
  /** Grootste bijlage in bytes; grotere bestanden worden overgeslagen. */
  maxFileBytes: number;
  /** Map van deze plugin zelf (nooit synchroniseren: daar staan tokens en de syncstand). */
  pluginDir: string;
  now?: () => Date;
}

export interface SyncReport {
  pulled: number;
  pushed: number;
  deletedLocal: number;
  deletedRemote: number;
  conflicts: string[];
  skipped: string[];
}

export const emptyState = (): SyncState => ({ notes: {}, files: {} });

const isNotePath = (p: string) => /\.(md|canvas)$/i.test(p);

/** Welke bestanden synchroniseren. Nooit: de prullenbak, de eigen plugindata en werkruimtes. */
export function syncable(path: string, opt: Pick<SyncOptions, "syncConfig" | "pluginDir">): boolean {
  if (path.startsWith(".trash/")) return false;
  if (path === opt.pluginDir || path.startsWith(`${opt.pluginDir}/`)) return false;
  if (path.startsWith(".obsidian/")) {
    if (!opt.syncConfig) return false;
    // Per toestel: open tabbladen en laatste bestanden.
    return !/^\.obsidian\/workspace[^/]*\.json$/.test(path) && !path.startsWith(".obsidian/cache");
  }
  // Andere verborgen mappen/bestanden (.git, .DS_Store) niet.
  return !path.split("/").some((part) => part.startsWith("."));
}

export function docPath(doc: Pick<Doc, "title" | "folder" | "kind">): string {
  const name = `${doc.title}.${doc.kind === "canvas" ? "canvas" : "md"}`;
  return doc.folder ? `${doc.folder}/${name}` : name;
}

export function pathToDoc(path: string, body: string, pinned = false): Doc {
  const slash = path.lastIndexOf("/");
  const folder = slash >= 0 ? path.slice(0, slash) : "";
  const file = slash >= 0 ? path.slice(slash + 1) : path;
  const canvas = /\.canvas$/i.test(file);
  const title = file.replace(/\.(md|canvas)$/i, "");
  return { title, folder, body, pinned, ...(canvas ? { kind: "canvas" as const } : {}) };
}

export function conflictPath(path: string, taken: (p: string) => boolean, now = new Date()): string {
  const dot = path.lastIndexOf(".");
  const slash = path.lastIndexOf("/");
  const hasExt = dot > slash + 1;
  const stem = hasExt ? path.slice(0, dot) : path;
  const ext = hasExt ? path.slice(dot) : "";
  const day = now.toISOString().slice(0, 10);
  let candidate = `${stem} (conflict ${day})${ext}`;
  for (let i = 2; taken(candidate); i++) candidate = `${stem} (conflict ${day} ${i})${ext}`;
  return candidate;
}

async function sha256(data: Uint8Array | string): Promise<string> {
  const bytes = typeof data === "string" ? new TextEncoder().encode(data) : data;
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes as BufferSource);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** Eén synchronisatieronde. Geeft de nieuwe stand terug (de oude blijft onaangeroerd). */
export async function syncOnce(
  fs: LocalFs,
  remote: Remote,
  state: SyncState,
  opt: SyncOptions,
): Promise<{ state: SyncState; report: SyncReport }> {
  const now = opt.now ?? (() => new Date());
  const report: SyncReport = { pulled: 0, pushed: 0, deletedLocal: 0, deletedRemote: 0, conflicts: [], skipped: [] };
  const next = emptyState();

  const all = (await fs.list()).filter((p) => syncable(p, opt));
  const present = new Set(all);
  const taken = (p: string) => present.has(p) || p in next.notes || p in next.files;
  const writeText = async (p: string, text: string) => {
    await fs.writeText(p, text);
    present.add(p);
  };
  const writeBytes = async (p: string, data: Uint8Array) => {
    await fs.writeBytes(p, data);
    present.add(p);
  };
  const removeLocal = async (p: string) => {
    await fs.remove(p);
    present.delete(p);
    report.deletedLocal++;
  };

  // ------------------------------------------------------------------ notities
  const remoteNotes = await remote.listNotes();
  const byId = new Map(remoteNotes.map((n) => [n.id, n]));
  const handled = new Set<string>();

  const track = async (path: string, id: string, revision: number, body: string, rpath = path) => {
    next.notes[path] = { id, revision, hash: await sha256(body), rpath };
  };
  const pushNew = async (path: string, body: string) => {
    const created = await remote.createNote(pathToDoc(path, body));
    handled.add(created.id);
    await track(path, created.id, created.revision, body);
    report.pushed++;
  };
  const keepBoth = async (path: string, r: RemoteNote, localText: string) => {
    // VaultX-versie op het pad, de lokale als conflictkopie (ook naar VaultX).
    const copy = conflictPath(path, taken, now());
    await writeText(copy, localText);
    await writeText(path, r.doc.body);
    await track(path, r.id, r.revision, r.doc.body, docPath(r.doc));
    await pushNew(copy, localText);
    report.conflicts.push(copy);
    report.pulled++;
  };

  for (const [path, st] of Object.entries(state.notes)) {
    const r = byId.get(st.id);
    handled.add(st.id);
    const alive = r !== undefined && !r.deleted;
    const hasLocal = present.has(path);
    if (!hasLocal && !alive) continue;
    const localText = hasLocal ? await fs.readText(path) : null;
    const localHash = localText === null ? null : await sha256(localText);
    const lChanged = hasLocal && localHash !== st.hash;
    // Een nieuwe revisie in VaultX met dezelfde inhoud op hetzelfde pad is niets nieuws voor Obsidian:
    // zo gaat het na een sleutelrotatie (alles opnieuw versleuteld) of als enkel "vastgepind" wijzigde.
    // Geen bestanden opnieuw schrijven en geen conflictkopieën voor wat hier intussen wijzigde.
    const same = alive && docPath(r.doc) === st.rpath && (await sha256(r.doc.body)) === st.hash;
    const rChanged = alive && r.revision !== st.revision && !same;

    if (hasLocal && !alive) {
      if (!lChanged) await removeLocal(path);
      else await pushNew(path, localText!); // elders weggegooid, hier gewijzigd: blijft bestaan
      continue;
    }
    if (!hasLocal && alive) {
      if (!rChanged) {
        await remote.trashNote(r.id); // in VaultX naar de prullenbak, terug te zetten
        report.deletedRemote++;
      } else {
        const target = taken(docPath(r.doc)) ? conflictPath(docPath(r.doc), taken, now()) : docPath(r.doc);
        await writeText(target, r.doc.body);
        await track(target, r.id, r.revision, r.doc.body, docPath(r.doc));
        report.pulled++;
      }
      continue;
    }
    // Beide kanten bestaan.
    let target = path;
    const rpath = docPath(r!.doc);
    // Pad gewijzigd in Obsidian (hernoemen houdt de stand bij onder het nieuwe pad) of in VaultX.
    const localMoved = path !== st.rpath && !(rChanged && rpath !== st.rpath);
    if (rChanged && rpath !== st.rpath && rpath !== path && !taken(rpath)) {
      await fs.rename(path, rpath);
      present.delete(path);
      present.add(rpath);
      target = rpath;
    }
    if (!lChanged && !rChanged && !localMoved) {
      next.notes[target] = { ...st, rpath, revision: r!.revision };
    } else if ((lChanged || localMoved) && !rChanged) {
      const doc = pathToDoc(target, localText!, r!.doc.pinned);
      // De revisie van VaultX als basis: die is gelijk aan de vorige, of heeft dezelfde inhoud.
      const res = await remote.updateNote(r!.id, doc, r!.revision);
      if ("revision" in res) {
        await track(target, r!.id, res.revision, localText!);
        report.pushed++;
      } else if (res.conflict.doc.body === localText) {
        await track(target, r!.id, res.conflict.revision, localText!, docPath(res.conflict.doc));
      } else {
        await keepBoth(target, res.conflict, localText!);
      }
    } else if (!lChanged && rChanged) {
      await writeText(target, r!.doc.body);
      await track(target, r!.id, r!.revision, r!.doc.body, rpath);
      report.pulled++;
    } else if (r!.doc.body === localText) {
      await track(target, r!.id, r!.revision, localText!, rpath);
    } else {
      await keepBoth(target, r!, localText!);
    }
  }

  // Nieuw in VaultX.
  for (const r of remoteNotes) {
    if (r.deleted || handled.has(r.id)) continue;
    handled.add(r.id);
    let path = docPath(r.doc);
    if (!syncable(path, opt)) continue;
    if (path in next.notes || path in next.files) path = conflictPath(path, taken, now());
    if (present.has(path) && !(path in state.notes)) {
      // Bestaat lokaal al, nog nooit gesynchroniseerd (bv. eerste keer koppelen).
      const localText = await fs.readText(path);
      if (localText === r.doc.body) await track(path, r.id, r.revision, localText);
      else await keepBoth(path, r, localText);
      continue;
    }
    await writeText(path, r.doc.body);
    await track(path, r.id, r.revision, r.doc.body);
    report.pulled++;
  }

  // Nieuw in Obsidian.
  for (const path of all) {
    if (!isNotePath(path) || path in next.notes || path in state.notes || !present.has(path)) continue;
    await pushNew(path, await fs.readText(path));
  }

  // ------------------------------------------------------------------ bijlagen
  const remoteFiles = await remote.listFiles();
  const fileById = new Map(remoteFiles.map((f) => [f.id, f]));
  const fileHandled = new Set<string>();
  const upload = async (path: string, data: Uint8Array): Promise<boolean> => {
    if (data.byteLength > opt.maxFileBytes) {
      report.skipped.push(path);
      return false;
    }
    const id = await remote.uploadFile(path, data);
    fileHandled.add(id);
    next.files[path] = { id, hash: await sha256(data) };
    report.pushed++;
    return true;
  };

  for (const [path, st] of Object.entries(state.files)) {
    const rf = fileById.get(st.id);
    fileHandled.add(st.id);
    const hasLocal = present.has(path) && !isNotePath(path);
    if (!hasLocal && !rf) continue;
    if (!hasLocal && rf) {
      await remote.deleteFile(rf.id);
      report.deletedRemote++;
      continue;
    }
    const data = await fs.readBytes(path);
    const changed = (await sha256(data)) !== st.hash;
    if (!rf) {
      if (!changed) await removeLocal(path);
      else await upload(path, data);
      continue;
    }
    if (!changed) {
      next.files[path] = st;
      continue;
    }
    if (await upload(path, data)) {
      await remote.deleteFile(rf.id);
    } else {
      next.files[path] = st;
    }
  }

  for (const rf of remoteFiles) {
    if (fileHandled.has(rf.id)) continue;
    fileHandled.add(rf.id);
    let path = rf.path;
    if (!syncable(path, opt) || isNotePath(path)) continue;
    if (path in next.files || path in next.notes) path = conflictPath(path, taken, now());
    const data = await remote.downloadFile(rf.id);
    const hash = await sha256(data);
    if (present.has(path) && !(path in state.files)) {
      const local = await fs.readBytes(path);
      if ((await sha256(local)) !== hash) {
        const copy = conflictPath(path, taken, now());
        await writeBytes(copy, local);
        await writeBytes(path, data);
        await upload(copy, local);
        report.conflicts.push(copy);
      }
    } else {
      await writeBytes(path, data);
      report.pulled++;
    }
    next.files[path] = { id: rf.id, hash };
  }

  for (const path of all) {
    if (isNotePath(path) || path in next.files || path in state.files || !present.has(path)) continue;
    await upload(path, await fs.readBytes(path));
  }

  return { state: next, report };
}

/**
 * Zonder bestandsgebeurtenissen (vaultx-notes, backlog 115): een notitie die sinds de vorige sync
 * verdween terwijl er een nieuwe met precies dezelfde inhoud verscheen, is hernoemd of verplaatst.
 * De stand verhuist dan mee (zoals bij renameInState), zodat VaultX dezelfde notitie hernoemt en de
 * geschiedenis houdt. Enkel als het eenduidig is: één verdwenen en één nieuwe met die inhoud.
 */
export async function renamesByContent(
  state: SyncState,
  paths: string[],
  readText: (path: string) => Promise<string>,
): Promise<{ state: SyncState; renamed: [string, string][] }> {
  const present = new Set(paths);
  const gone = new Map<string, string[]>();
  for (const [path, st] of Object.entries(state.notes)) {
    if (!present.has(path)) gone.set(st.hash, [...(gone.get(st.hash) ?? []), path]);
  }
  const added = paths.filter((p) => isNotePath(p) && !(p in state.notes));
  if (!gone.size || !added.length) return { state, renamed: [] };
  const appeared = new Map<string, string[]>();
  for (const path of added) {
    const hash = await sha256(await readText(path));
    if (gone.has(hash)) appeared.set(hash, [...(appeared.get(hash) ?? []), path]);
  }
  let next = state;
  const renamed: [string, string][] = [];
  for (const [hash, from] of gone) {
    const to = appeared.get(hash);
    if (from.length !== 1 || to?.length !== 1) continue;
    next = renameInState(next, from[0], to[0]);
    renamed.push([from[0], to[0]]);
  }
  return { state: next, renamed };
}

/** Obsidian hernoemt een bestand of map: de stand verhuist mee, zodat VaultX dezelfde notitie
 *  hernoemt (met behoud van geschiedenis). Bijlagen zijn onveranderlijk: die worden onder het nieuwe
 *  pad opnieuw opgeladen en de oude weggehaald. */
export function renameInState(state: SyncState, from: string, to: string): SyncState {
  const notes: Record<string, NoteState> = {};
  for (const [path, st] of Object.entries(state.notes)) {
    let moved = path;
    if (path === from) moved = to;
    else if (path.startsWith(`${from}/`)) moved = to + path.slice(from.length);
    notes[isNotePath(moved) ? moved : path] = st;
  }
  return { notes, files: { ...state.files } };
}
