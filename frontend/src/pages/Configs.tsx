// Configs-kluis (plugin configs-kluis, backlog 122): een aparte, end-to-end versleutelde kluis voor
// configs, scripts, txt-bestanden en templates. Mappen en submappen, zoeken in alle bestanden,
// syntax-kleuren, versies met vergelijken, importeren (bestanden, map of zip) en exporteren als zip.
//
// Paden en mapnamen zijn ook inhoud: ze staan enkel versleuteld op de server en komen niet in de
// adresbalk (enkel het id van een bestand), zodat ze niet in logs of de browsergeschiedenis belanden.

import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api/client";
import type { VaultStatus } from "../api/types";
import { Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { VaultNotEnrolled, VaultUnlock } from "../components/VaultUnlock";
import { DiffView } from "../configs/code";
import {
  CompareDialog,
  ConfigTree,
  FileSwitcher,
  FileView,
  FolderView,
  ImportDialog,
  PathDialog,
  RecoveredDraft,
  TrashView,
  VersionsDialog,
  type Draft,
} from "../configs/panels";
import {
  MAX_BODY_BYTES,
  allFolders,
  baseName,
  buildTree,
  byteLength,
  dirName,
  docOf,
  emptyDoc,
  fromTemplatePath,
  inFolder,
  isTemplate,
  movePath,
  search,
  sizeLabel,
  uniquePath,
  type ConfigFile,
  type TreeFolder,
} from "../configs/model";
import { TooLargeError, reportTransfer, useConfigsStore, type ConfigVersion } from "../configs/store";
import { download, exportable, exportZip, planImport, readInput, readZip, type ImportPlan, type Incoming } from "../configs/transfer";
import { relative } from "../format";
import { recentStore } from "../recent";
import { useVaultKey } from "../notes/session";
import { decryptText, encryptText, type UserKey } from "../vault/crypto";
import { t as tx } from "../i18n";


export function ConfigsPage() {
  const status = useQuery({ queryKey: ["vault"], queryFn: () => api.get<VaultStatus>("/api/v1/me/vault") });
  const { key } = useVaultKey();
  if (status.isLoading) return <Loading />;
  if (!status.data) return <ErrorBox error={status.error} />;
  if (!status.data.enrolled) return <VaultNotEnrolled title={tx("configsUi.configs.title")} subtitle={tx("configsUi.configs.subtitle")} what="Configs" />;
  if (!key)
    return (
      <VaultUnlock
        status={status.data}
        title={tx("configsUi.configs.title")}
        subtitle={tx("configsUi.configs.subtitle")}
        intro={tx("configsUi.configs.yourConfigsAreEncryptedWith")}
      />
    );
  return <Workspace userKey={key} />;
}

// ------------------------------------------------------------------------------- hulpjes

type View = { kind: "folder"; path: string } | { kind: "trash" };

type Dialog =
  | { kind: "new-file"; folder: string; path?: string; template?: string }
  | { kind: "new-folder"; folder: string }
  | { kind: "move-file"; file: ConfigFile }
  | { kind: "copy-file"; file: ConfigFile }
  | { kind: "move-folder"; path: string }
  | { kind: "versions"; file: ConfigFile }
  | { kind: "import"; plan: ImportPlan; target: string }
  | { kind: "conflict"; theirs: ConfigFile; mine: string }
  | { kind: "compare"; first: ConfigFile; second: ConfigFile };

const newId = () => crypto.randomUUID();

/** Recent geopende bestanden op dit toestel (enkel id's), voor de snelkiezer (backlog 144). */
const recentFiles = recentStore("vaultx.configs.recent");

/** Niet-bewaarde wijzigingen, versleuteld in dit tabblad: overleven vergrendelen en herladen. */
const DRAFT_KEY = "vaultx.configs.concept";

function session(op: "get" | "set" | "remove", value?: string): string | null {
  try {
    if (op === "get") return sessionStorage.getItem(DRAFT_KEY);
    if (op === "set") sessionStorage.setItem(DRAFT_KEY, value ?? "");
    else sessionStorage.removeItem(DRAFT_KEY);
  } catch {
    /* geen opslag beschikbaar */
  }
  return null;
}

/** De templates (zie isTemplate) die in de keuzelijst van een nieuw bestand komen. */
function templatesOf(files: ConfigFile[]): ConfigFile[] {
  return files.filter((f) => !f.deleted_at && f.kind === "file" && isTemplate(f.path)).sort((a, b) => a.path.localeCompare(b.path));
}

function findFolder(tree: TreeFolder, path: string): TreeFolder | null {
  if (!path) return tree;
  let node: TreeFolder | undefined = tree;
  for (const part of path.split("/")) {
    node = node.folders.find((f) => f.name === part);
    if (!node) return null;
  }
  return node;
}

function marked(text: string, query: string): ReactNode {
  const q = query.trim().toLowerCase();
  if (!q) return text;
  const out: ReactNode[] = [];
  const lower = text.toLowerCase();
  let at = 0;
  for (let i = lower.indexOf(q); i >= 0; i = lower.indexOf(q, i + q.length)) {
    out.push(text.slice(at, i), <mark key={i}>{text.slice(i, i + q.length)}</mark>);
    at = i + q.length;
  }
  out.push(text.slice(at));
  return out;
}

const isoDate = () => new Date().toISOString().slice(0, 10);

/** Een functie met een vaste identiteit die altijd de laatste versie oproept (voor memo-onderdelen). */
function useStable<A extends unknown[], R>(fn: (...args: A) => R): (...args: A) => R {
  const ref = useRef(fn);
  useLayoutEffect(() => {
    ref.current = fn;
  });
  return useCallback((...args: A) => ref.current(...args), []);
}

// ------------------------------------------------------------------------------- werkruimte

function Workspace({ userKey }: { userKey: UserKey }) {
  const { lock } = useVaultKey();
  const store = useConfigsStore(userKey);
  const [params, setParams] = useSearchParams();
  const [view, setView] = useState<View>({ kind: "folder", path: "" });
  const fileId = params.get("id");
  const line = Number(params.get("regel")) || null;

  const all = useMemo(() => (store.files ? [...store.files.values()] : []), [store.files]);
  const live = useMemo(() => all.filter((f) => !f.deleted_at), [all]);
  const liveFiles = useMemo(() => live.filter((f) => f.kind === "file"), [live]);
  const tree = useMemo(() => buildTree(all), [all]);
  const folders = useMemo(() => allFolders(tree), [tree]);
  const found = fileId ? store.files?.get(fileId) : undefined;
  const file = found && found.kind === "file" ? found : null;

  const [draft, setDraft] = useState<Draft | null>(null);
  const editing = draft !== null && file !== null && draft.id === file.id;
  const dirty = editing && (draft.body !== file.body || draft.lang !== file.lang);
  const [conflict, setConflict] = useState<ConfigFile | null>(null);
  const [dialog, setDialog] = useState<Dialog | null>(null);
  const [menu, setMenu] = useState<"main" | "file" | null>(null);
  const [switcher, setSwitcher] = useState(false);
  // Vergelijk met ander bestand… (backlog 161): het bestand waarvoor de snelkiezer het andere kiest.
  const [comparing, setComparing] = useState<ConfigFile | null>(null);
  const [recent, setRecent] = useState<string[]>([]);
  const openSwitcher = useCallback(() => {
    setMenu(null);
    setRecent(recentFiles.load());
    setSwitcher(true);
  }, []);
  // Wat je opent, komt bovenaan in de snelkiezer (ook via de boom, zoeken of een link).
  const openedId = file?.id;
  useEffect(() => {
    if (openedId) recentFiles.push(openedId);
  }, [openedId]);
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());
  const [recovered, setRecovered] = useState<(Draft & { at: string }) | null>(null);
  const searchBox = useRef<HTMLInputElement>(null);
  const toastTimer = useRef(0);

  const hits = useMemo(() => (query.trim() ? search(all, query) : null), [all, query]);

  const flash = useCallback((msg: string) => {
    setToast(msg);
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), 3000);
  }, []);

  // ---------------------------------------------------------------- concept bewaren (versleuteld)

  // Eerst lezen, dan pas het bewaar-effect hieronder (dat wist enkel wat het zelf schreef).
  useEffect(() => {
    const enc = session("get");
    if (!enc) return;
    decryptText(enc, userKey).then(
      (t) => setRecovered(JSON.parse(t) as Draft & { at: string }),
      () => session("remove"),
    );
  }, [userKey]);

  const stored = useRef(false);
  const generation = useRef(0);
  const backup = useCallback(
    async (d: Draft) => {
      const mine = ++generation.current;
      const enc = await encryptText(JSON.stringify({ ...d, at: new Date().toISOString() }), userKey);
      if (generation.current === mine) {
        session("set", enc);
        stored.current = true;
      }
    },
    [userKey],
  );
  useEffect(() => {
    if (!draft || !dirty) {
      generation.current++;
      if (stored.current) session("remove");
      stored.current = false;
      return;
    }
    const t = window.setTimeout(() => void backup(draft), 600);
    return () => window.clearTimeout(t);
  }, [draft, dirty, backup]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  // Terug naar dit tabblad: wat een ander toestel intussen bewaarde, ophalen (hoogstens om de 30 s).
  const lastLoad = useRef(Date.now());
  const { reload } = store;
  useEffect(() => {
    const onVisible = () => {
      if (document.visibilityState !== "visible" || Date.now() - lastLoad.current < 30_000) return;
      lastLoad.current = Date.now();
      void reload();
    };
    document.addEventListener("visibilitychange", onVisible);
    return () => document.removeEventListener("visibilitychange", onVisible);
  }, [reload]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && !e.altKey && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchBox.current?.focus();
        searchBox.current?.select();
      } else if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "o") {
        e.preventDefault();
        openSwitcher();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [openSwitcher]);

  // ---------------------------------------------------------------- navigeren

  const leave = useCallback(() => {
    if (dirty && !confirm(tx("configsUi.configs.yourChangesHavenTBeen"))) return false;
    setDraft(null);
    setConflict(null);
    setError(null);
    setMenu(null);
    return true;
  }, [dirty]);

  const openFile = useCallback(
    (id: string, at?: number) => {
      if (id !== fileId && !leave()) return;
      const p = new URLSearchParams({ id });
      if (at) p.set("regel", String(at));
      setParams(p);
    },
    [fileId, leave, setParams],
  );

  const openView = useCallback(
    (next: View) => {
      if (!leave()) return;
      setView(next);
      if (fileId) setParams(new URLSearchParams());
      if (next.kind === "folder" && next.path) {
        // De map en alles erboven openklappen.
        setCollapsed((c) => {
          const n = new Set(c);
          for (let p = next.path; p; p = dirName(p)) n.delete(p);
          return n;
        });
      }
    },
    [fileId, leave, setParams],
  );

  const currentFolder = file ? dirName(file.path) : view.kind === "folder" ? view.path : "";

  const taken = useCallback((except: Set<string> = new Set()) => new Set(live.filter((f) => !except.has(f.id)).map((f) => f.path)), [live]);

  // ---------------------------------------------------------------- acties op bestanden

  const run = async (label: string, fn: () => Promise<void>) => {
    setBusy(label);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e);
    } finally {
      setBusy(null);
    }
  };

  const startEdit = (f: ConfigFile) => {
    setDraft({ id: f.id, body: f.body, lang: f.lang, base: f.revision });
    setConflict(null);
    setMenu(null);
  };

  const save = async (overwrite = false) => {
    if (!draft || !file || draft.id !== file.id) return;
    if (!dirty && !overwrite) {
      flash(tx("configsUi.configs.nothingChanged"));
      return;
    }
    if (byteLength(draft.body) > MAX_BODY_BYTES) {
      setError(new Error(tx("configsUi.configs.thisFileIsVThe", { v: sizeLabel(byteLength(draft.body)) })));
      return;
    }
    await run(tx("configsUi.configs.saving"), async () => {
      const res = await store.save({ ...docOf(file), body: draft.body, lang: draft.lang }, overwrite ? file.revision : draft.base);
      if (res.ok) {
        setDraft((d) => (d && d.id === res.file.id ? { ...d, base: res.file.revision } : d));
        setConflict(null);
        flash(tx("configsUi.configs.savedAsVersionRevision", { revision: res.file.revision }));
      } else setConflict(res.current);
    });
  };

  const closeEditor = () => {
    if (dirty && !confirm(tx("configsUi.configs.yourChangesHavenTBeen"))) return;
    setDraft(null);
    setConflict(null);
  };

  const createFile = async (path: string, from: { body: string; lang: string } | null) => {
    const f = await store.create({ ...emptyDoc(newId(), path), body: from?.body ?? "", lang: from?.lang ?? "" });
    openFile(f.id);
    startEdit(f);
  };

  const createFolder = async (path: string) => {
    if (findFolder(tree, path)) throw new Error(tx("configsUi.configs.thatFolderAlreadyExists"));
    await store.create(emptyDoc(newId(), path, "folder"));
    openView({ kind: "folder", path });
  };

  const moveFile = async (f: ConfigFile, path: string) => {
    if (path === f.path) return;
    if (taken(new Set([f.id])).has(path)) throw new Error(tx("configsUi.configs.aFileWithThatPath"));
    await store.update(f.id, (d) => ({ ...d, path }));
    flash(tx("configsUi.configs.movedToPath", { path }));
  };

  const copyFile = async (f: ConfigFile, path: string) => {
    if (taken().has(path)) throw new Error(tx("configsUi.configs.aFileWithThatPath"));
    const copy = await store.create({ ...emptyDoc(newId(), path), body: f.body, lang: f.lang });
    openFile(copy.id);
  };

  const moveFolder = async (from: string, to: string) => {
    if (to === from) return;
    if (inFolder(to, from)) throw new Error(tx("configsUi.configs.aFolderCanTGo"));
    const items = live.filter((f) => inFolder(f.path, from));
    const others = taken(new Set(items.map((f) => f.id)));
    const clash = items.find((f) => others.has(movePath(f.path, from, to)));
    if (clash) throw new Error(tx("configsUi.configs.vAlreadyExists", { v: movePath(clash.path, from, to) }));
    let done = 0;
    for (const f of items) {
      setBusy(tx("configsUi.configs.movingVItemscount", { v: ++done, itemsCount: items.length }));
      await store.update(f.id, (d) => ({ ...d, path: movePath(d.path, from, to) }));
    }
    setBusy(null);
    openView({ kind: "folder", path: to });
    flash(tx("configsUi.configs.folderMovedToTo", { to }));
  };

  const trashFile = (f: ConfigFile) =>
    run(tx("configsUi.configs.toTheTrash"), async () => {
      await store.trash(f.id);
      setDraft(null);
      setConflict(null);
      setView({ kind: "folder", path: dirName(f.path) });
      setParams(new URLSearchParams());
      flash(tx("configsUi.configs.vIsInTheTrash", { v: baseName(f.path) }));
    });

  const trashFolder = (path: string) => {
    const items = live.filter((f) => inFolder(f.path, path));
    const count = items.filter((f) => f.kind === "file").length;
    if (count && !confirm(tx("configsUi.configs.moveFolderPathWithCount", { path, count, word: count === 1 ? tx("configsUi.configs.file") : tx("configsUi.configs.files") }))) return;
    void run(tx("configsUi.configs.toTheTrash"), async () => {
      let done = 0;
      for (const f of items) {
        setBusy(tx("configsUi.configs.toTheTrashVItemscount", { v: ++done, itemsCount: items.length }));
        await store.trash(f.id);
      }
      openView({ kind: "folder", path: dirName(path) });
      flash(tx("configsUi.configs.folderVIsInThe", { v: baseName(path) }));
    });
  };

  const restoreFile = (f: ConfigFile) =>
    run("Terugzetten…", async () => {
      const busyPaths = taken(new Set([f.id]));
      await store.restore(f.id);
      // Intussen een ander bestand met hetzelfde pad: dit krijgt een vrije naam.
      if (busyPaths.has(f.path)) await store.update(f.id, (d) => ({ ...d, path: uniquePath(busyPaths, d.path) }));
      flash(tx("configsUi.configs.vWasRestored", { v: baseName(f.path) }));
    });

  const removeForever = (items: ConfigFile[]) => {
    const what = items.length === 1 ? `"${items[0].path}"` : `${items.length} items`;
    if (!confirm(tx("configsUi.configs.permanentlyDeleteWhatThisCan", { what }))) return;
    void run(tx("configsUi.configs.deleting"), async () => {
      for (const f of items) await store.remove(f.id);
    });
  };

  const copyText = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      flash(tx("configsUi.configs.copied"));
    } catch {
      setError(new Error(tx("configsUi.configs.copyingDoesnTWorkIn")));
    }
  };

  const restoreVersion = async (f: ConfigFile, v: ConfigVersion) => {
    const res = await store.save({ ...docOf(f), body: v.doc.body, lang: v.doc.lang }, f.revision);
    if (!res.ok) throw new Error(tx("configsUi.configs.theFileWasChangedElsewhere"));
    flash(tx("configsUi.configs.versionRevisionRestoredAsVersion", { revision: v.revision, revision2: res.file.revision }));
  };

  // ---------------------------------------------------------------- importeren en exporteren

  const startImport = async (source: Promise<Incoming[]>) => {
    setMenu(null);
    setError(null);
    try {
      const incoming = await source;
      if (!incoming.length) throw new Error(tx("configsUi.configs.noFilesFound"));
      setDialog({ kind: "import", plan: planImport(incoming, all, currentFolder, newId), target: currentFolder });
    } catch (e) {
      setError(e);
    }
  };

  const runImport = async (plan: ImportPlan, target: string) => {
    const total = plan.create.length + plan.update.length;
    let done = 0;
    const show = () => setBusy(tx("configsUi.configs.importingDoneTotal", { done, total }));
    show();
    try {
      const created = plan.create.length
        ? await store.importMany(plan.create, (n) => {
            done = n;
            show();
          })
        : { done: 0, tooLarge: [] };
      const base = done;
      let updated = 0;
      const notUpdated: string[] = [];
      for (const u of plan.update) {
        try {
          const res = await store.save({ ...docOf(u.file), body: u.body }, u.file.revision);
          if (res.ok) updated++;
          else notUpdated.push(tx("configsUi.configs.pathChangedElsewhereInThe", { path: u.file.path }));
        } catch (e) {
          if (!(e instanceof TooLargeError)) throw e;
          notUpdated.push(tx("configsUi.configs.pathTooBig", { path: u.file.path }));
        }
        done = base + updated + notUpdated.length;
        show();
      }
      openView({ kind: "folder", path: target });
      const skipped = [...created.tooLarge.map((p) => tx("configsUi.configs.pTooBig", { p })), ...notUpdated];
      void reportTransfer({
        event: "import",
        files: created.done,
        updated,
        unchanged: plan.same,
        skipped: plan.skipped.length + skipped.length,
      });
      flash(tx("configsUi.configs.doneNewUpdatedUpdated", { done: created.done, updated }));
      if (skipped.length) setError(new Error(tx("configsUi.configs.notImportedV", { v: skipped.join(", ") })));
    } finally {
      setBusy(null);
    }
  };

  const exportFolder = (path: string) => {
    setMenu(null);
    download(exportZip(all, path), `${path ? baseName(path) : "vaultx-configs"}-${isoDate()}.zip`);
    // Auditlog: enkel hoeveel bestanden en of het de hele kluis was, nooit paden.
    const files = exportable(all, path).filter((f) => f.kind !== "folder").length;
    void reportTransfer({ event: "export", files, whole: !path });
  };

  // ---------------------------------------------------------------- de boom (memo: typen in de editor tekent hem niet opnieuw)

  const treeFolder = useStable((path: string) => {
    if (!fileId && view.kind === "folder" && view.path === path && path) {
      setCollapsed((c) => {
        const n = new Set(c);
        if (n.has(path)) n.delete(path);
        else n.add(path);
        return n;
      });
    } else openView({ kind: "folder", path });
  });
  const treeFile = useStable((id: string) => openFile(id));
  const treeDrop = useStable((id: string, folder: string) => {
    const f = store.files?.get(id);
    if (!f || dirName(f.path) === folder) return;
    if (editing && f.id === file?.id) {
      setError(new Error(tx("configsUi.configs.saveOrCloseTheFile")));
      return;
    }
    void run(tx("configsUi.configs.moving"), () => moveFile(f, folder ? `${folder}/${baseName(f.path)}` : baseName(f.path)));
  });

  // ---------------------------------------------------------------- weergave

  if (store.loadError)
    return (
      <div className="configs-app configs-error">
        <ErrorBox error={store.loadError} />
        <button className="btn" onClick={() => void store.reload()}>
          {tx("configsUi.configs.tryAgain")}
        </button>
      </div>
    );
  if (!store.files) return <Loading />;

  const trashCount = all.filter((f) => f.deleted_at).length;
  const selectedFolder = !file && !fileId && view.kind === "folder" ? view.path : null;

  return (
    <div className="configs-app">
      <aside className="notes-side configs-side" aria-label={tx("configsUi.configs.searchAndChooseConfigs")}>
        <div className="notes-side-actions">
          <button className="btn btn-primary" onClick={() => setDialog({ kind: "new-file", folder: currentFolder })}>
            {tx("configsUi.configs.file2")}
          </button>
          <button className="btn" onClick={() => setDialog({ kind: "new-folder", folder: currentFolder })}>
            + {tx("configsUi.configs.folder")}
          </button>
          <div className="menu-wrap">
            <button className="btn btn-ghost" onClick={() => setMenu(menu === "main" ? null : "main")} aria-label={tx("configsUi.configs.moreImportExportTrash")} aria-expanded={menu === "main"}>
              ⋯
            </button>
            {menu === "main" && (
              <div className="menu" onKeyDown={(e) => e.key === "Escape" && setMenu(null)}>
                <button className="menu-item" onClick={openSwitcher}>
                  {tx("configsUi.configs.openFileCtrlO")}
                </button>
                <label className="menu-item">
                  {tx("configsUi.configs.importFiles")}
                  <input type="file" multiple hidden onChange={(e) => e.target.files && void startImport(readInput(e.target.files))} />
                </label>
                <label className="menu-item">
                  {tx("configsUi.configs.importFolder")}
                  <input
                    type="file"
                    multiple
                    hidden
                    ref={(el) => el?.setAttribute("webkitdirectory", "")}
                    onChange={(e) => e.target.files && void startImport(readInput(e.target.files))}
                  />
                </label>
                <label className="menu-item">
                  {tx("configsUi.configs.importZip")}
                  <input
                    type="file"
                    accept=".zip,application/zip"
                    hidden
                    onChange={(e) => {
                      const z = e.target.files?.[0];
                      if (z) void startImport(z.arrayBuffer().then((b) => readZip(new Uint8Array(b))));
                    }}
                  />
                </label>
                <button className="menu-item" onClick={() => exportFolder("")}>
                  {tx("configsUi.configs.exportEverythingZip")}
                </button>
                <button className="menu-item" onClick={() => (setMenu(null), openView({ kind: "trash" }))}>
                  {tx("configsUi.configs.trash")}{trashCount ? ` (${trashCount})` : ""}
                </button>
              </div>
            )}
          </div>
        </div>
        <input
          ref={searchBox}
          className="notes-search"
          type="search"
          aria-label={tx("configsUi.configs.searchInAllConfigs")}
          placeholder={tx("configsUi.configs.searchCtrlK")}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        {hits ? (
          hits.length ? (
            <ul className="results configs-results" aria-label={tx("configsUi.configs.searchResults")}>
              {hits.map((h) => (
                <li key={h.file.id}>
                  <button className={`result${h.file.id === fileId ? " active" : ""}`} onClick={() => openFile(h.file.id, h.lines[0]?.line)}>
                    <span className="result-title">{marked(baseName(h.file.path), query)}</span>
                    {dirName(h.file.path) && <span className="muted small">{marked(dirName(h.file.path), query)}</span>}
                  </button>
                  {h.lines.map((l) => (
                    <button key={l.line} className="result-line mono" onClick={() => openFile(h.file.id, l.line)}>
                      <span className="muted">{l.line}</span> {marked(l.text, query)}
                    </button>
                  ))}
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted small pad">{tx("configsUi.configs.nothingFound")}</p>
          )
        ) : (
          <ConfigTree
            tree={tree}
            collapsed={collapsed}
            selectedFolder={selectedFolder}
            fileId={fileId}
            onFolder={treeFolder}
            onFile={treeFile}
            onDrop={treeDrop}
          />
        )}
        <div className="notes-side-foot">
          <span className="muted small">
            🔒 {liveFiles.length} {liveFiles.length === 1 ? tx("configsUi.configs.file") : tx("configsUi.configs.files")}{tx("configsUi.configs.endToEndEncrypted")}
          </span>
          <button
            className="btn btn-ghost"
            onClick={() => {
              if (draft && dirty) void backup(draft).finally(lock);
              else lock();
            }}
          >
            {tx("configsUi.configs.lock")}
          </button>
        </div>
      </aside>

      <section className="notes-main configs-main" aria-busy={busy !== null}>
        {toast && (
          <div className="toast" role="status">
            {toast}
          </div>
        )}
        {busy && (
          <div className="configs-busy muted small" role="status">
            {busy}
          </div>
        )}
        <ErrorBox error={error} />
        {store.unreadable > 0 && (
          <div className="warn-box small">{store.unreadable} {tx("configsUi.configs.filesCouldNotBeDecrypted")}</div>
        )}
        {recovered && !editing && (
          <RecoveredDraft
            draft={recovered}
            file={store.files.get(recovered.id) ?? null}
            onResume={(f) => {
              if (!leave()) return;
              session("remove");
              setParams(new URLSearchParams({ id: f.id }));
              setDraft({ id: f.id, body: recovered.body, lang: recovered.lang, base: recovered.base });
              setRecovered(null);
            }}
            onDiscard={() => {
              session("remove");
              setRecovered(null);
            }}
          />
        )}

        {fileId ? (
          file ? (
            <FileView
              file={file}
              draft={editing ? draft : null}
              dirty={dirty}
              line={line}
              menuOpen={menu === "file"}
              busy={busy !== null}
              conflict={conflict}
              onMenu={(open) => setMenu(open ? "file" : null)}
              onFolder={(path) => openView({ kind: "folder", path })}
              onLine={(n) => setParams(new URLSearchParams({ id: file.id, regel: String(n) }), { replace: true })}
              onEdit={() => startEdit(file)}
              onDraft={(change) => setDraft((d) => (d ? { ...d, ...change } : d))}
              onSave={(overwrite) => void save(overwrite)}
              onClose={closeEditor}
              onCopy={() => void copyText(file.body)}
              onDownload={() => download(file.body, baseName(file.path), "text/plain;charset=utf-8")}
              onVersions={() => (setMenu(null), setDialog({ kind: "versions", file }))}
              onMove={() => (setMenu(null), setDialog({ kind: "move-file", file }))}
              onDuplicate={() => (setMenu(null), setDialog({ kind: "copy-file", file }))}
              onFromTemplate={() => {
                setMenu(null);
                setDialog({ kind: "new-file", folder: "", path: uniquePath(taken(), fromTemplatePath(file.path)), template: file.id });
              }}
              onCompare={
                live.filter((f) => f.kind === "file").length > 1 ? () => (setMenu(null), setComparing(file)) : undefined
              }
              onTrash={() => (setMenu(null), void trashFile(file))}
              onRestore={() => void restoreFile(file)}
              onShowConflict={(theirs) => draft && setDialog({ kind: "conflict", theirs, mine: draft.body })}
              onDropMine={(theirs) => {
                setDraft({ id: theirs.id, body: theirs.body, lang: theirs.lang, base: theirs.revision });
                setConflict(null);
              }}
            />
          ) : (
            <Empty>{tx("configsUi.configs.thisFileDoesnTExist")}</Empty>
          )
        ) : view.kind === "trash" ? (
          <TrashView files={all} onRestore={(f) => void restoreFile(f)} onRemove={removeForever} />
        ) : (
          <FolderView
            path={view.path}
            node={findFolder(tree, view.path)}
            empty={!live.length}
            onFolder={(path) => openView({ kind: "folder", path })}
            onFile={(id) => openFile(id)}
            onNewFile={() => setDialog({ kind: "new-file", folder: view.path })}
            onNewFolder={() => setDialog({ kind: "new-folder", folder: view.path })}
            onMove={() => setDialog({ kind: "move-folder", path: view.path })}
            onExport={() => exportFolder(view.path)}
            onTrash={() => trashFolder(view.path)}
            onImport={(source) => void startImport(source)}
          />
        )}
      </section>

      <FileSwitcher
        open={switcher}
        files={all}
        recent={recent}
        currentId={file?.id ?? null}
        onOpen={(id) => openFile(id)}
        onClose={() => setSwitcher(false)}
      />
      <FileSwitcher
        open={comparing !== null}
        compare
        files={all}
        recent={recent}
        currentId={comparing?.id ?? null}
        onOpen={(id) => {
          const second = store.files?.get(id);
          if (comparing && second) setDialog({ kind: "compare", first: comparing, second });
          setComparing(null);
        }}
        onClose={() => setComparing(null)}
      />
      {dialog?.kind === "compare" && (
        <CompareDialog
          first={dialog.first}
          second={dialog.second}
          onOpen={(id) => (setDialog(null), openFile(id))}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "new-file" && (
        <PathDialog
          title={tx("configsUi.configs.newFile")}
          label={tx("configsUi.configs.pathAndName")}
          initial={dialog.path ?? (dialog.folder ? `${dialog.folder}/` : "")}
          confirm={tx("configsUi.configs.create")}
          folders={folders}
          templates={templatesOf(all)}
          initialTemplate={dialog.template}
          onSubmit={async (path, template) => {
            if (taken().has(path)) throw new Error(tx("configsUi.configs.aFileWithThatPath"));
            await createFile(path, template);
          }}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "new-folder" && (
        <PathDialog
          title={tx("configsUi.configs.newFolder")}
          label={tx("configsUi.configs.pathOfTheFolder")}
          initial={dialog.folder ? `${dialog.folder}/` : ""}
          confirm={tx("configsUi.configs.create")}
          folders={folders}
          onSubmit={(path) => createFolder(path)}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "move-file" && (
        <PathDialog
          title={tx("configsUi.configs.renameOrMove")}
          label={tx("configsUi.configs.newPath")}
          initial={dialog.file.path}
          confirm={tx("configsUi.configs.move")}
          folders={folders}
          onSubmit={(path) => moveFile(dialog.file, path)}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "copy-file" && (
        <PathDialog
          title={tx("configsUi.configs.makeACopy")}
          label={tx("configsUi.configs.pathOfTheCopy")}
          initial={uniquePath(taken(), dialog.file.path)}
          confirm={tx("configsUi.configs.makeACopy")}
          folders={folders}
          onSubmit={(path) => copyFile(dialog.file, path)}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "move-folder" && (
        <PathDialog
          title={tx("configsUi.configs.renameOrMoveFolder")}
          label={tx("configsUi.configs.newPathOfTheFolder")}
          initial={dialog.path}
          confirm={tx("configsUi.configs.move")}
          folders={folders}
          onSubmit={(path) => moveFolder(dialog.path, path)}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "versions" && (
        <VersionsDialog
          file={store.files.get(dialog.file.id) ?? dialog.file}
          load={store.versions}
          onRestore={restoreVersion}
          onCopy={(text) => void copyText(text)}
          onClose={() => setDialog(null)}
        />
      )}
      {dialog?.kind === "import" && (
        <ImportDialog plan={dialog.plan} target={dialog.target} onRun={() => runImport(dialog.plan, dialog.target)} onClose={() => setDialog(null)} />
      )}
      {dialog?.kind === "conflict" && (
        <Modal title={tx("configsUi.configs.differenceWithTheVersionOn")} open wide onClose={() => setDialog(null)}>
          <p className="muted small">
            {tx("configsUi.configs.redIsInVersion")} {dialog.theirs.revision} {tx("configsUi.configs.onTheServer")}{relative(dialog.theirs.updated_at)} {tx("configsUi.configs.savedGreenInYourChanges")}
          </p>
          <DiffView before={dialog.theirs.body} after={dialog.mine} label={tx("configsUi.configs.differenceBetweenTheServerAnd")} />
        </Modal>
      )}
    </div>
  );
}

