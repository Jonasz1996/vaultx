import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { api } from "../api/client";
import { usePluginOn } from "../api/hooks";
import type { Application, VaultStatus } from "../api/types";
import { ErrorBox, Loading } from "../components/ui";
import { VaultNotEnrolled, VaultUnlock } from "../components/VaultUnlock";
import { CanvasView } from "../notes/Canvas";
import { serializeCanvas } from "../notes/canvas";
import { useDiagrams } from "../notes/diagrams";
import { useExtras } from "../notes/extras";
import { Editor, type EditorHandle, type Suggestion } from "../notes/Editor";
import { baseName, isImage, mimeOf, useNoteFiles, type NoteFile } from "../notes/files";
import { GraphView } from "../notes/Graph";
import { download, exportZip, planImport, type ImportPlan } from "../notes/importExport";
import { renderNote, type AppRef, type RenderContext } from "../notes/markdown";
import { applyDailyTemplate, dailyTarget, parseSettings, serializeSettings, SETTINGS_FILE, VAULTX_DEFAULTS, type DailySettings } from "../notes/daily";
import { DailyDialog, type DailySource } from "../notes/DailyDialog";
import { DailyCalendar } from "../notes/DailyCalendar";
import {
  TEMPLATE_FOLDER,
  applyTemplate,
  buildIndex,
  cleanFolder,
  cleanTitle,
  docOf,
  emptyDoc,
  isoDate,
  notePath,
  isCanvas,
  isExcalidraw,
  isKanban,
  renameInDoc,
  slug,
  splitFrontmatter,
  taskLines,
  uniqueTitle,
  type Backlink,
  type Heading,
  type Note,
  type NoteDoc,
  type NoteIndex,
} from "../notes/model";
import {
  AttachmentList,
  FileTree,
  HistoryModal,
  MetaPanel,
  PropertiesTable,
  QuickSwitcher,
  SearchResults,
  TagList,
  TrashView,
} from "../notes/panels";
import { useVaultKey } from "../notes/session";
import { pushRecent } from "../notes/recent";
import { reportNotes, useNotesStore, type NoteVersion } from "../notes/store";
import type { BaseOptions, BaseResult } from "../notes/bases";
import type { DrawingKind, DrawingResult } from "../notes/excalidraw";
import { runDataview, type LiveBody } from "../notes/dataview";
import { allTasks, appendTask, locateTask, parseTaskRef, runQuery, taskLine, toggleTaskAt, type Task } from "../notes/tasks";
import { TasksView } from "../notes/TasksView";
import { ObsidianDialog } from "../notes/ObsidianDialog";
import { parseTypes, typesFileWith, TYPES_FILE, type PropertyType, type PropertyTypes } from "../notes/propertyTypes";
import type { UserKey } from "../vault/crypto";

// Het Kanban-bord laadt pas als een notitie een bord is (plugin Kanban, backlog 191).
const KanbanBoard = lazy(() => import("../notes/Kanban"));
// De velden voor eigenschappen (plugin eigenschappen, backlog 250) met hun YAML-code laden apart.
const PropertiesEditor = lazy(() => import("../notes/PropertiesEditor"));
// Publiceren (plugin notities-publiceren, backlog 263) laadt pas als je het opent.
const PublishDialog = lazy(() => import("../notes/PublishDialog"));
const PublishedList = lazy(() => import("../notes/PublishDialog").then((m) => ({ default: m.PublishedList })));

type Mode = "edit" | "split" | "read";
type View = "note" | "graph" | "trash" | "tasks";

/** Hier komen taken die je in het takenoverzicht toevoegt (hoofdmap). */
const INBOX = "Taken";

const MODE_KEY = "vaultx.notes.mode";
// Kalender bij de dagnotitie open of dicht (backlog 239), per browser zoals de weergave.
const CALENDAR_KEY = "vaultx.notes.calendar";

type BasesEngine = (source: string, index: NoteIndex, opts: BaseOptions) => BaseResult;

/** Als het stuk met de Bases-engine niet laadt (bv. net een nieuwe versie uitgerold). */
type DrawEngine = (source: string, kind: DrawingKind, images: ReadonlyMap<string, string>) => DrawingResult;
const drawingUnavailable: DrawEngine = () => ({
  url: null,
  width: 0,
  height: 0,
  texts: [],
  notices: [],
  error: "de tekenmodule kon niet laden; herlaad de pagina",
});

const basesUnavailable: BasesEngine = () => ({
  error: "de weergave van bases kon niet laden; herlaad de pagina.",
  views: [],
  view: "",
  type: "",
  columns: [],
  groups: [],
  matched: 0,
  shown: 0,
  summaries: null,
  notices: [],
});

function storedCalendar(): boolean {
  try {
    return localStorage.getItem(CALENDAR_KEY) === "1";
  } catch {
    return false;
  }
}

function storedMode(): Mode {
  try {
    const m = localStorage.getItem(MODE_KEY);
    if (m === "edit" || m === "split" || m === "read") return m;
  } catch {
    /* geen opslag beschikbaar */
  }
  return "split";
}

const SUBTITLE = "Versleutelde Markdown-notities in je persoonlijke kluis.";

export function NotesPage() {
  const status = useQuery({ queryKey: ["vault"], queryFn: () => api.get<VaultStatus>("/api/v1/me/vault") });
  const { key } = useVaultKey();
  if (status.isLoading) return <Loading />;
  if (!status.data) return <ErrorBox error={status.error} />;
  if (!status.data.enrolled) return <VaultNotEnrolled title="Notities" subtitle={SUBTITLE} what="Notities" />;
  if (!key)
    return (
      <VaultUnlock
        status={status.data}
        title="Notities"
        subtitle={SUBTITLE}
        intro="Je notities zijn versleuteld met je kluissleutel. Je browser leidt die af uit je master password; VaultX ziet het wachtwoord en de inhoud van je notities nooit."
      />
    );
  return <Workspace userKey={key} />;
}

const WELCOME = `---
tags: [vaultx, handleiding]
aliases: [Handleiding notities]
---
# Welkom in je notities

Alles wat je hier schrijft, wordt **in je browser** versleuteld met je kluissleutel. VaultX bewaart enkel versleutelde tekst.

## Linken en terugvinden
- Link naar een andere notitie met [[Runbook Grafana]]; bestaat ze nog niet, dan maakt een klik haar aan.
- Een stuk van een notitie: [[Runbook Grafana#Herstarten]], of met een eigen tekst: [[Runbook Grafana|het runbook]].
- Een app uit de catalogus: [[app:Grafana]].
- Tags zoals #vaultx of geneste tags zoals #infra/proxmox. Klik erop om te zoeken.
- Ctrl+O opent de snelkiezer, de grafiek toont hoe alles samenhangt.

## Opmaak
==Markeren==, ~~doorhalen~~, \`code\` en tabellen werken zoals in Obsidian.

> [!tip] Callouts
> Gebruik > [!note], > [!warning], > [!danger] … Met > [!info]- klap je ze dicht.

- [x] Notities aanmaken
- [ ] Je Obsidian-kluis importeren (menu ⋯)

Een pincode of herstelcode? Zet ze tussen dubbele strepen: ||1234-5678||. Ze blijft wazig tot je erop klikt.

%%Dit is commentaar: je ziet het alleen tijdens het bewerken.%%
`;

/** Een nieuw bord zoals de Kanban-plugin het schrijft: drie kolommen, Klaar vinkt af. */
const KANBAN_NEW = `---

kanban-plugin: board

---

## Te doen



## Bezig



## Klaar

**Complete**



`;

const DAILY_DEFAULT = `# {{date}}

## Taken
- [ ]

## Notities
`;

function Workspace({ userKey }: { userKey: UserKey }) {
  const store = useNotesStore(userKey);
  const files = useNoteFiles(userKey);
  const diagrams = useDiagrams();
  const { lock } = useVaultKey();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const currentId = params.get("n");
  const [view, setView] = useState<View>("note");
  const [mode, setModeState] = useState<Mode>(storedMode);
  const [query, setQuery] = useState("");
  const [sideTab, setSideTab] = useState<"files" | "tags" | "attachments">("files");
  const [switcher, setSwitcher] = useState(false);
  const [history, setHistory] = useState(false);
  const [menu, setMenu] = useState(false);
  const [obsidian, setObsidian] = useState(false);
  const obsidianOn = usePluginOn("obsidian-sync");
  const dataviewOn = usePluginOn("dataview");
  const basesOn = usePluginOn("bases");
  const kanbanOn = usePluginOn("kanban");
  const excalidrawOn = usePluginOn("excalidraw");
  const dailyOn = usePluginOn("dagnotitie");
  const propsOn = usePluginOn("eigenschappen");
  const publishOn = usePluginOn("notities-publiceren");
  const [publishing, setPublishing] = useState(false);
  const [publishedList, setPublishedList] = useState(false);
  const [dailyDialog, setDailyDialog] = useState(false);
  const [calendar, setCalendarState] = useState(storedCalendar);
  const moreButton = useRef<HTMLButtonElement>(null);
  // Ook de tekenmodule laadt pas als een notitie een Excalidraw-tekening toont.
  const [drawEngine, setDrawEngine] = useState<DrawEngine | null>(null);
  // Een bord toont als bord, tenzij je voor deze notitie Bewerken, Naast elkaar of Lezen koos.
  const [markdownOf, setMarkdownOf] = useState<string | null>(null);
  // De Bases-engine laadt pas als een notitie een base toont: Notities zelf blijft even klein.
  const [basesEngine, setBasesEngine] = useState<BasesEngine | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [importPlan, setImportPlan] = useState<ImportPlan | null>(null);
  const [importing, setImporting] = useState<number | null>(null);

  const setCalendar = (open: boolean) => {
    setCalendarState(open);
    try {
      localStorage.setItem(CALENDAR_KEY, open ? "1" : "0");
    } catch {
      /* geen opslag beschikbaar */
    }
  };

  const setMode = (m: Mode) => {
    setModeState(m);
    try {
      localStorage.setItem(MODE_KEY, m);
    } catch {
      /* geen opslag beschikbaar */
    }
  };

  // Taken uit alle notities (met het concept van de open notitie); ```tasks-blokken lezen dit.
  const tasksRef = useRef<Task[]>([]);
  // Dataview `TASK` leest de open notitie ook uit het concept, zodat vinkjes de juiste regel raken.
  const liveBody = useRef<LiveBody | undefined>(undefined);
  const all = useMemo(() => (store.notes ? [...store.notes.values()] : []), [store.notes]);
  const index = useMemo(() => buildIndex(all), [all]);
  const current = currentId ? index.byId.get(currentId) ?? null : null;
  // Recent geopend (per toestel, enkel id's): de snelkiezer toont die eerst.
  const openedId = current?.id;
  useEffect(() => {
    if (openedId) pushRecent(openedId);
  }, [openedId]);

  const catalog = useQuery({ queryKey: ["catalog", "notes"], queryFn: () => api.get<Application[]>("/api/v1/catalog"), staleTime: 60_000 });
  const apps: AppRef[] = useMemo(
    () => (catalog.data ?? []).map((a) => ({ name: a.name, url: a.url, href: `/catalog/${a.organization_id}/${a.id}` })),
    [catalog.data],
  );
  const { find: findFile, dataUrl, request: requestFile, broken: brokenFile, loaded: filesLoaded } = files;
  const { get: getDiagram, request: requestDiagram, version: diagramsDrawn } = diagrams;
  const extrasReady = useExtras();
  const ctx: RenderContext = useMemo(
    () => ({
      index,
      apps,
      files: { find: findFile, dataUrl, request: requestFile, broken: brokenFile },
      diagrams: { get: getDiagram, request: requestDiagram },
      tasks: (source: string) => runQuery(tasksRef.current, source, isoDate()),
      dataview: dataviewOn ? (source: string) => runDataview(source, index, liveBody.current) : undefined,
      bases: basesOn
        ? (source: string, opts: { view?: string | null; self?: string }) => {
            if (!basesEngine) {
              void import("../notes/bases")
                .then((m) => setBasesEngine(() => m.runBase))
                .catch(() => setBasesEngine(() => basesUnavailable));
              return null;
            }
            return basesEngine(source, index, { view: opts.view ?? undefined, self: opts.self ? index.byId.get(opts.self) : null, live: liveBody.current });
          }
        : undefined,
      excalidraw: excalidrawOn
        ? (source: string, kind: DrawingKind, images: ReadonlyMap<string, string>) => {
            if (!drawEngine) {
              void import("../notes/excalidraw")
                .then((m) => setDrawEngine(() => m.renderDrawing))
                .catch(() => setDrawEngine(() => drawingUnavailable));
              return null;
            }
            return drawEngine(source, kind, images);
          }
        : undefined,
    }),
    // filesLoaded, diagramsDrawn en extrasReady staan er bewust: opnieuw renderen zodra een afbeelding,
    // diagram of wiskunde en code-kleuren klaar zijn.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- tellers die enkel een nieuwe weergave uitlokken
    [index, apps, findFile, dataUrl, requestFile, brokenFile, filesLoaded, getDiagram, requestDiagram, diagramsDrawn, extrasReady, dataviewOn, basesOn, basesEngine, excalidrawOn, drawEngine],
  );

  const flash = useCallback((msg: string) => {
    setToast(msg);
    window.setTimeout(() => setToast((t) => (t === msg ? null : t)), 4000);
  }, []);

  // Dagnotitie (plugin dagnotitie, backlog 229): de instellingen van Obsidian uit .obsidian/daily-notes.json,
  // versleuteld bij de bijlagen. Zonder dat bestand: zoals VaultX het altijd deed (map Dagboek).
  const dailyFile = files.files?.find((f) => f.name.toLowerCase() === SETTINGS_FILE) ?? null;
  const readFile = files.bytes;
  const dailyCfg = useQuery({
    queryKey: ["notes-daily-settings", dailyFile?.id ?? null],
    enabled: dailyOn && files.files !== null,
    staleTime: Infinity,
    gcTime: 0, // niet in het geheugen houden na vergrendelen
    queryFn: async (): Promise<{ settings: DailySettings; source: DailySource }> => {
      if (!dailyFile) return { settings: VAULTX_DEFAULTS, source: "vaultx" };
      const parsed = parseSettings(new TextDecoder().decode(await readFile(dailyFile.id)));
      return parsed ? { settings: parsed, source: "file" } : { settings: VAULTX_DEFAULTS, source: "broken" };
    },
  });

  // Eigenschappen (plugin eigenschappen, backlog 250): de types van Obsidian uit .obsidian/types.json,
  // versleuteld bij de bijlagen zoals de instellingen van de dagnotitie.
  const typesFile = files.files?.find((f) => f.name.toLowerCase() === TYPES_FILE) ?? null;
  const typesCfg = useQuery({
    queryKey: ["notes-property-types", typesFile?.id ?? null],
    enabled: propsOn && files.files !== null,
    staleTime: Infinity,
    gcTime: 0, // niet in het geheugen houden na vergrendelen
    queryFn: async (): Promise<string | null> => (typesFile ? new TextDecoder().decode(await readFile(typesFile.id)) : null),
    // Na het bewaren van een nieuw type: de vorige types tonen tot het nieuwe bestand gelezen is (geen
    // velden die even van soort wisselen).
    placeholderData: keepPreviousData,
  });
  // Types van eigenschappen die je hier net toevoegde: meteen juist, ook voor types.json bewaard is.
  const [addedTypes, setAddedTypes] = useState<PropertyTypes>(() => new Map());
  const propTypes = useMemo(() => {
    const types = parseTypes(typesCfg.data ?? null);
    for (const [key, type] of addedTypes) if (!types.has(key)) types.set(key, type);
    return types;
  }, [typesCfg.data, addedTypes]);
  const typesWritten = useRef<string | undefined>(undefined);
  const typesQueue = useRef(Promise.resolve());

  const openNote = useCallback(
    (id: string, heading?: string) => {
      setView("note");
      setParams((p) => {
        const next = new URLSearchParams(p);
        next.set("n", id);
        return next;
      });
      if (heading) pendingHeading.current = heading;
    },
    [setParams],
  );
  const pendingHeading = useRef<string | null>(null);

  // ------------------------------------------------------------ concept en automatisch bewaren

  const [draft, setDraft] = useState<NoteDoc | null>(null);
  const [saveState, setSaveState] = useState<"saved" | "dirty" | "saving" | "error">("saved");
  const [conflict, setConflict] = useState<{ mine: NoteDoc; theirs: Note } | null>(null);
  const draftRef = useRef<{ id: string; doc: NoteDoc; dirty: boolean } | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const titleAtFocus = useRef<{ title: string; path: string } | null>(null);
  const editor = useRef<EditorHandle>(null);

  // Vaste referentie, zodat flush (en de opruimfunctie die hem bij vergrendelen oproept)
  // niet bij elke render verandert.
  const storeRef = useRef(store);
  storeRef.current = store;

  const flush = useCallback(async () => {
    window.clearTimeout(timer.current);
    const d = draftRef.current;
    if (!d || !d.dirty) return;
    d.dirty = false;
    const doc = d.doc;
    setSaveState("saving");
    try {
      const res = await storeRef.current.save(d.id, doc);
      if (!res.ok) {
        setConflict({ mine: doc, theirs: res.current });
        setSaveState("error");
        return;
      }
      if (draftRef.current?.id === d.id && !draftRef.current.dirty) setSaveState("saved");
    } catch (e) {
      if (draftRef.current?.id === d.id) draftRef.current.dirty = true;
      setSaveState("error");
      setError(e);
    }
  }, []);

  const edit = useCallback(
    (patch: Partial<NoteDoc>) => {
      const d = draftRef.current;
      if (!d) return;
      d.doc = { ...d.doc, ...patch };
      d.dirty = true;
      setDraft(d.doc);
      setSaveState("dirty");
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => void flush(), 800);
    },
    [flush],
  );

  // Andere notitie geopend: eerst de vorige bewaren, dan het concept laden.
  useEffect(() => {
    const prev = draftRef.current;
    if (prev && prev.id !== currentId && prev.dirty) void flush();
    if (!current) {
      draftRef.current = null;
      setDraft(null);
      return;
    }
    if (draftRef.current?.id !== current.id) {
      draftRef.current = { id: current.id, doc: docOf(current), dirty: false };
      setDraft(docOf(current));
      setSaveState("saved");
      setConflict(null);
    }
    // `current` als geheel: een nieuw object voor dezelfde notitie (na opslaan of sync) laat alles staan.
  }, [currentId, current, flush]);

  // Bij vergrendelen of weggaan: wat nog niet bewaard is, toch bewaren.
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (draftRef.current?.dirty) e.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
      void flush();
    };
  }, [flush]);

  // ------------------------------------------------------------ acties

  const run = useCallback(
    async (fn: () => Promise<unknown>) => {
      setError(null);
      try {
        await fn();
      } catch (e) {
        setError(e);
      }
    },
    [],
  );

  const createNote = useCallback(
    async (title: string, folder = current?.folder ?? "", body = "", kind?: "canvas") => {
      const clean = cleanTitle(title) || "Naamloos";
      const n = await store.create(emptyDoc(uniqueTitle(index, clean, cleanFolder(folder)), folder, body, kind));
      openNote(n.id);
      return n;
    },
    [current?.folder, index, openNote, store],
  );

  const newNote = () =>
    run(async () => {
      await createNote("Naamloos");
      setMode(mode === "read" ? "split" : mode);
      setTimeout(() => {
        const t = document.querySelector<HTMLInputElement>(".note-title");
        t?.focus();
        t?.select();
      }, 50);
    });

  const newBoard = () =>
    run(async () => {
      setMenu(false);
      await createNote("Naamloos bord", undefined, KANBAN_NEW);
      setTimeout(() => {
        const t = document.querySelector<HTMLInputElement>(".note-title");
        t?.focus();
        t?.select();
      }, 50);
    });

  const newCanvas = () =>
    run(async () => {
      setMenu(false);
      await createNote("Naamloos canvas", undefined, serializeCanvas({ nodes: [], edges: [] }), "canvas");
      setTimeout(() => {
        const t = document.querySelector<HTMLInputElement>(".note-title");
        t?.focus();
        t?.select();
      }, 50);
    });

  const templates = index.notes.filter((n) => n.folder === TEMPLATE_FOLDER || n.folder.startsWith(`${TEMPLATE_FOLDER}/`));
  /** Keuzelijst voor het sjabloon van de dagnotitie: eerst de sjablonen, dan de rest (hoogstens 500). */
  const dailyNotePaths = () => {
    const first = new Set(templates.map((n) => n.id));
    return [...templates, ...index.notes.filter((n) => !first.has(n.id) && !n.kind)].slice(0, 500).map(notePath);
  };

  /**
   * De dagnotitie van een dag openen, of maken met het sjabloon (zoals Daily notes in Obsidian). "Vandaag" en
   * de kalender (backlog 239) delen dit: {{date}} is die dag, {{time}} het uur van nu (zoals Calendar).
   */
  const openDay = (day: Date) => {
    const cfg = dailyCfg.data;
    if (!cfg || !store.notes) return;
    run(async () => {
      const now = new Date();
      const s = cfg.settings;
      const target = dailyTarget(s, day);
      const wanted = target.path.toLowerCase();
      const existing = index.notes.find((n) => notePath(n).toLowerCase() === wanted);
      if (existing) return openNote(existing.id);
      let body = "";
      if (s.template) {
        const tpl = index.resolve(s.template);
        if (tpl) body = applyDailyTemplate(tpl.body, s, day, now);
        else flash(`Sjabloon "${s.template}" niet gevonden: de dagnotitie is leeg.`);
      } else if (cfg.source !== "file") {
        // Zonder instellingen van Obsidian, zoals altijd: Sjablonen/Dagnotitie als die bestaat.
        const tpl = templates.find((t) => t.title.toLowerCase() === "dagnotitie");
        body = applyDailyTemplate(tpl ? tpl.body : DAILY_DEFAULT, s, day, now);
      }
      await createNote(target.title, target.folder, body);
    });
  };
  const openToday = () => openDay(new Date());

  // De kalender zet een stip bij elke dag waarvan de notitie (map/titel) bestaat.
  const notePaths = useMemo(() => new Set(index.notes.map((n) => notePath(n).toLowerCase())), [index.notes]);

  /** Een nieuwe eigenschap waarvan Obsidian het type niet uit de waarde haalt: in types.json, zoals Obsidian.
   * Na elkaar (een tweede nieuwe eigenschap bouwt verder op wat de eerste schreef). */
  const recordType = (key: string, type: PropertyType) => {
    setAddedTypes((prev) => new Map(prev).set(key.toLowerCase(), type));
    if (!typesCfg.isSuccess) return; // nog niet gelezen: niets overschrijven
    const loaded = typesCfg.data;
    typesQueue.current = typesQueue.current.then(async () => {
      const base = typesWritten.current ?? loaded;
      const next = typesFileWith(base, key, type, parseTypes(base));
      if (next === null) return;
      try {
        for (const f of files.latest().filter((x) => x.name.toLowerCase() === TYPES_FILE)) await files.remove(f.id);
        await files.upload(new Blob([next], { type: "application/json" }), TYPES_FILE);
        typesWritten.current = next;
      } catch (e) {
        flash(`Type van ${key} niet bewaard: ${e instanceof Error ? e.message : String(e)}`);
      }
    });
  };

  const saveDaily = async (s: DailySettings) => {
    // Een bijlage verandert niet: het oude bestand weg, het nieuwe onder dezelfde naam (zoals VaultX Sync).
    for (const f of (files.files ?? []).filter((x) => x.name.toLowerCase() === SETTINGS_FILE)) await files.remove(f.id);
    await files.upload(new Blob([serializeSettings(s)], { type: "application/json" }), SETTINGS_FILE);
    flash("Dagnotitie ingesteld.");
  };

  // Obsidian: "Open daily note on startup". Eén keer per bezoek, enkel als er geen notitie open staat.
  const autorunDone = useRef(false);
  const dailyLoaded = dailyCfg.data;
  const notesLoaded = store.notes !== null;
  useEffect(() => {
    if (autorunDone.current || !dailyOn || !dailyLoaded || !notesLoaded) return;
    autorunDone.current = true;
    if (dailyLoaded.settings.autorun && !currentId) openToday();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- enkel zodra notities en instellingen er zijn
  }, [dailyOn, dailyLoaded, notesLoaded]);

  const welcome = () =>
    run(async () => {
      const n = await store.create(emptyDoc("Welkom", "", WELCOME));
      await store.create(
        emptyDoc(
          "Runbook Grafana",
          "Runbooks",
          `#runbook #infra\n\nGrafana draait achter NPM en Authentik, zie [[app:Grafana]].\n\n## Herstarten\n1. Log in op de host\n2. \`systemctl restart grafana-server\`\n\n> [!warning] Let op\n> Eerst [[Welkom]] lezen.\n`,
        ),
      );
      openNote(n.id);
      setMode("read");
    });

  const trashCurrent = () =>
    current &&
    run(async () => {
      await flush();
      await store.trash(current.id);
      setParams({});
      flash(`"${current.title}" staat in de prullenbak.`);
    });

  const moveNote = (id: string, folder: string) =>
    run(async () => {
      const n = index.byId.get(id);
      if (!n || n.folder === folder) return;
      if (draftRef.current?.id === id) return edit({ folder });
      await store.update(id, (d) => ({ ...d, folder }));
    });

  const togglePin = () => draft && edit({ pinned: !draft.pinned });

  /** Na een titelwijziging de links in andere notities bijwerken (zoals Obsidian). */
  const commitTitle = () =>
    run(async () => {
      const before = titleAtFocus.current;
      titleAtFocus.current = null;
      const d = draftRef.current;
      if (!before || !d || !current) return;
      let title = cleanTitle(d.doc.title) || "Naamloos";
      if (title.toLowerCase() !== before.title.toLowerCase()) {
        const others = { ...index, notes: index.notes.filter((n) => n.id !== current.id) };
        title = uniqueTitle(others, title, d.doc.folder);
      }
      if (title !== d.doc.title) edit({ title });
      if (title === before.title) return;
      await flush();
      const linking = new Set((index.backlinks.get(current.id) ?? []).map((b) => b.from.id));
      let changed = 0;
      for (const id of linking) {
        const newPath = notePath({ title, folder: d.doc.folder });
        if (await store.update(id, (doc) => renameInDoc(doc, before.title, before.path, title, newPath))) changed++;
      }
      if (changed) flash(`Links in ${changed} ${changed === 1 ? "notitie" : "notities"} bijgewerkt.`);
    });

  const linkMention = (b: Backlink) =>
    run(async () => {
      if (!current) return;
      const names = [current.title];
      const re = new RegExp(`(^|[^\\p{L}\\p{N}\\[])(${names.map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})(?![\\p{L}\\p{N}])`, "iu");
      if (isCanvas(b.from)) return flash("Vermeldingen in een canvas pas je in het canvas zelf aan.");
      await store.update(b.from.id, (d) => ({
        ...d,
        body: d.body.replace(re, (_m, pre: string, word: string) =>
          word === current.title ? `${pre}[[${current.title}]]` : `${pre}[[${current.title}|${word}]]`,
        ),
      }));
    });

  const restoreVersion = (v: NoteVersion) => {
    edit({ title: v.title, folder: v.folder, body: v.body });
    setHistory(false);
    flash(`Versie ${v.revision} teruggezet.`);
  };

  const resolveConflict = (keep: "mine" | "theirs") => {
    if (!conflict || !draftRef.current) return;
    if (keep === "theirs") {
      draftRef.current = { id: conflict.theirs.id, doc: docOf(conflict.theirs), dirty: false };
      setDraft(docOf(conflict.theirs));
      setSaveState("saved");
    } else edit(conflict.mine);
    setConflict(null);
  };

  const startImport = (list: FileList | null) =>
    list &&
    run(async () => {
      setMenu(false);
      setImportPlan(await planImport([...list], index, (files.files ?? []).map((f) => f.name), files.usage.max));
    });

  const doImport = () =>
    importPlan &&
    run(async () => {
      setImporting(0);
      try {
        let done = 0;
        for (const a of importPlan.attachments) {
          await files.upload(a.file, a.name);
          setImporting(++done);
        }
        const created = await store.importMany(importPlan.docs, (k) => setImporting(done + k));
        const n = importPlan.attachments.length;
        void reportNotes({ event: "import", notes: created.length, attachments: n, skipped: importPlan.skipped.length });
        flash(
          `${created.length} notities${n ? ` en ${n} ${n === 1 ? "bijlage" : "bijlagen"}` : ""} geïmporteerd.`,
        );
        setImportPlan(null);
      } finally {
        setImporting(null);
      }
    });

  const doExport = () => {
    setMenu(false);
    if (!confirm("De export is NIET versleuteld: iedereen met het zip-bestand kan je notities en bijlagen lezen. Doorgaan?")) return;
    void run(async () => {
      const attachments = [];
      for (const f of files.files ?? []) attachments.push({ name: f.name, data: await files.bytes(f.id) });
      download(exportZip(all, attachments));
      // Auditlog: enkel hoeveel notities en bijlagen, nooit titels of inhoud.
      void reportNotes({ event: "export", notes: all.filter((n) => !n.deleted_at).length, attachments: attachments.length });
    });
  };

  // ------------------------------------------------------------ bijlagen

  const [uploading, setUploading] = useState(0);

  /** Versleutelt en bewaart bestanden en zet er een ![[link]] naar op de cursor. */
  const attach = (list: File[]) =>
    void run(async () => {
      setUploading((n) => n + list.length);
      const links: string[] = [];
      try {
        for (const f of list) {
          // Een geplakte schermafbeelding heet gewoon "image.png": geef ze een naam zoals Obsidian.
          const name = /^image\.(png|jpe?g|gif|webp)$/i.test(f.name)
            ? `Geplakte afbeelding ${new Date().toISOString().replace(/\D/g, "").slice(0, 14)}.${f.name.split(".").pop()}`
            : f.name.replace(/[\\/[\]|#^]/g, "-");
          const saved = await files.upload(f, name);
          links.push(`![[${saved.name}]]`);
          setUploading((n) => n - 1);
        }
      } finally {
        setUploading(0);
        if (links.length) editor.current?.insert(links.join("\n"));
      }
    });

  const downloadFile = (f: NoteFile) =>
    void run(async () => download(new Blob([await files.bytes(f.id)], { type: mimeOf(f.name) }), baseName(f.name)));

  const deleteFile = (f: NoteFile, usedIn: Note[]) => {
    const where = usedIn.length ? `\nGebruikt in: ${usedIn.map((n) => n.title).join(", ")}.` : "";
    if (!confirm(`Bijlage "${f.name}" definitief verwijderen?${where}`)) return;
    void run(() => files.remove(f.id));
  };

  // ------------------------------------------------------------ sneltoetsen

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const mod = e.ctrlKey || e.metaKey;
      if (mod && (e.key === "o" || e.key === "k")) {
        e.preventDefault();
        setSwitcher(true);
      } else if (mod && e.key === "e" && current) {
        e.preventDefault();
        if (showBoard) setMarkdownOf(current.id);
        else setMode(mode === "read" ? "split" : "read");
      } else if (mod && e.key === "s") {
        e.preventDefault();
        void flush();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // ------------------------------------------------------------ voorbeeld

  const tasks = useMemo(
    () =>
      allTasks(
        index.notes
          .filter((n) => !isCanvas(n))
          .map((n) => (draft && n.id === currentId ? { ...n, body: draft.body } : n)),
      ),
    [index, draft, currentId],
  );
  tasksRef.current = tasks;
  liveBody.current = draft && currentId ? (n) => (n.id === currentId ? draft.body : n.body) : undefined;

  /** Vinkt een taak af vanuit een overzicht (```tasks, Dataview `TASK`, Taken), in haar eigen notitie. */
  const toggleTaskRef = (noteId: string, line: number, key: string) => {
    const today = isoDate();
    const toggled = (body: string) => {
      const at = locateTask(body, line, key);
      if (at >= 0) return toggleTaskAt(body, at, today);
      flash("Die taak is intussen gewijzigd. Kijk ze na in de notitie zelf.");
      return null;
    };
    if (noteId === currentId && draft) {
      const body = toggled(draft.body);
      return body === null ? undefined : edit({ body });
    }
    const n = store.notes?.get(noteId);
    if (!n) return;
    const body = toggled(n.body);
    if (body === null) return;
    void run(async () => {
      const res = await store.save(noteId, { ...docOf(n), body });
      if (!res.ok) flash("Die notitie werd net ergens anders gewijzigd. Probeer opnieuw.");
    });
  };

  const addTask = (text: string, opts: { due?: string; priority?: number; recurrence?: string }) =>
    run(async () => {
      const line = taskLine(text, opts);
      const inbox = index.notes.find((n) => n.folder === "" && n.title === INBOX && !isCanvas(n));
      if (inbox && inbox.id === currentId && draft) return edit({ body: appendTask(draft.body, line) });
      if (inbox) {
        const res = await store.save(inbox.id, { ...docOf(inbox), body: appendTask(inbox.body, line) });
        if (!res.ok) flash("De notitie Taken werd net ergens anders gewijzigd. Probeer opnieuw.");
        return;
      }
      await store.create(emptyDoc(INBOX, "", `# ${INBOX}\n\n${line}\n`));
    });

  // self: `this` in een base is de open notitie.
  const selfCtx = useMemo(() => (currentId ? { ...ctx, self: currentId } : ctx), [ctx, currentId]);
  const isBoard = kanbanOn && !!draft && !isCanvas(draft) && isKanban(draft.body);
  const showBoard = isBoard && markdownOf !== currentId;
  const rendered = useMemo(
    () => (draft && !isCanvas(draft) && !showBoard ? renderNote(draft.body, selfCtx) : null),
    [draft, selfCtx, showBoard],
  );
  // Wat Publiceren op de pagina zet: de weergave zoals in Lezen (ook als je het bord van een Kanban-notitie ziet).
  const publishHtml = useMemo(
    () =>
      publishing && draft && !isCanvas(draft)
        ? (rendered?.html ?? renderNote(draft.body, selfCtx).html)
        : null,
    [publishing, draft, rendered, selfCtx],
  );

  /** Van het bord naar de Markdown, met de cursor op een kaart. */
  const showLine = (line: number) => {
    if (!current) return;
    setMarkdownOf(current.id);
    if (mode === "read") setMode("split");
    setTimeout(() => editor.current?.scrollToLine(line), 50);
  };
  const previewRef = useRef<HTMLDivElement>(null);

  const scrollToHeading = useCallback((s: string) => {
    const el = previewRef.current?.querySelector(`[data-heading="${CSS.escape(s)}"]`);
    el?.scrollIntoView({ behavior: "smooth", block: "start" });
  }, []);

  useEffect(() => {
    if (pendingHeading.current && rendered) {
      const h = pendingHeading.current;
      pendingHeading.current = null;
      setTimeout(() => scrollToHeading(h), 50);
    }
  }, [rendered, scrollToHeading]);

  const onPreviewClick = (e: MouseEvent<HTMLDivElement>) => {
    const t = e.target as HTMLElement;
    const a = t.closest("a");
    if (a?.classList.contains("wikilink")) {
      e.preventDefault();
      if (a.dataset.app) {
        // Ruwe HTML in een (geïmporteerde) notitie kan zelf class/data-attributen zetten: enkel eigen paden volgen.
        const href = a.getAttribute("href") ?? "";
        return /^\/(?!\/)/.test(href) ? navigate(href) : undefined;
      }
      if (a.dataset.note) return openNote(a.dataset.note, a.dataset.heading);
      if (a.dataset.heading) return scrollToHeading(a.dataset.heading);
      if (a.dataset.new) void run(() => createNote(a.dataset.new!, "", ""));
      return;
    }
    if (t.classList.contains("code-copy")) {
      const code = t.parentElement?.querySelector("pre")?.textContent ?? "";
      void navigator.clipboard?.writeText(code).then(() => flash("Code gekopieerd."));
      return;
    }
    if (a?.classList.contains("file-link")) {
      e.preventDefault();
      const f = files.files?.find((x) => x.id === a.dataset.file);
      if (f) downloadFile(f);
      return;
    }
    if (a?.classList.contains("tag")) {
      e.preventDefault();
      setQuery(`#${a.dataset.tag}`);
      return;
    }
    if (t.classList.contains("secret")) {
      t.classList.toggle("revealed");
      return;
    }
    if (t instanceof HTMLInputElement && t.dataset.taskRef !== undefined) {
      e.preventDefault();
      const ref = parseTaskRef(t.dataset.taskRef);
      if (ref) toggleTaskRef(ref.noteId, ref.line, ref.key);
      return;
    }
    if (t instanceof HTMLInputElement && t.dataset.task !== undefined && draft) {
      const { offset } = splitFrontmatter(draft.body);
      const skipped = draft.body.slice(0, offset).split("\n").length - 1;
      const line = taskLines(draft.body.slice(offset))[Number(t.dataset.task)];
      if (line !== undefined) edit({ body: toggleTaskAt(draft.body, skipped + line, isoDate()) });
    }
  };

  const suggestions: Suggestion[] = useMemo(
    () => [
      ...index.notes.map((n) => ({ insert: n.title, label: n.title, hint: n.folder || undefined })),
      ...apps.map((a) => ({ insert: `app:${a.name}`, label: a.name, hint: "app uit de catalogus" })),
      ...(files.files ?? []).map((f) => ({ insert: f.name, label: f.name, hint: isImage(f.name) ? "afbeelding" : "bijlage" })),
    ],
    [index, apps, files.files],
  );

  // ------------------------------------------------------------ weergave

  if (store.loadError) return <ErrorBox error={store.loadError} />;
  if (!store.notes) return <Loading />;

  const pinned = index.notes.filter((n) => n.pinned);
  const trashCount = all.filter((n) => n.deleted_at).length;

  return (
    <div className="notes-app">
      <aside className="notes-side" aria-label="Notities zoeken en kiezen">
        <div className="notes-side-actions">
          <button className="btn btn-primary" onClick={newNote} title="Nieuwe notitie">
            + Nieuw
          </button>
          {dailyOn && (
            <button
              className="btn"
              onClick={openToday}
              disabled={!dailyCfg.data}
              title={dailyCfg.data ? `Dagnotitie van vandaag: ${dailyTarget(dailyCfg.data.settings, new Date()).path}` : "Dagnotitie van vandaag"}
            >
              Vandaag
            </button>
          )}
          {dailyOn && (
            <button
              className={`btn${calendar ? " selected" : ""}`}
              aria-expanded={calendar}
              aria-controls={calendar ? "notes-calendar" : undefined}
              onClick={() => setCalendar(!calendar)}
            >
              Kalender
            </button>
          )}
          <button className={`btn${view === "graph" ? " selected" : ""}`} onClick={() => setView(view === "graph" ? "note" : "graph")}>
            Grafiek
          </button>
          <button className={`btn${view === "tasks" ? " selected" : ""}`} onClick={() => setView(view === "tasks" ? "note" : "tasks")}>
            Taken
          </button>
          <div className="menu-wrap">
            <button ref={moreButton} className="btn btn-ghost" onClick={() => setMenu(!menu)} aria-label="Meer">
              ⋯
            </button>
            {menu && (
              <div className="menu" onMouseLeave={() => setMenu(false)}>
                <button className="menu-item" onClick={newCanvas}>
                  Nieuw canvas
                </button>
                {kanbanOn && (
                  <button className="menu-item" onClick={newBoard}>
                    Nieuw Kanban-bord
                  </button>
                )}
                <label className="menu-item">
                  Markdown-bestanden importeren
                  <input type="file" accept=".md,.markdown,.txt,.canvas" multiple hidden onChange={(e) => startImport(e.target.files)} />
                </label>
                <label className="menu-item">
                  Obsidian-kluis (map) importeren
                  <input
                    type="file"
                    multiple
                    hidden
                    ref={(el) => el?.setAttribute("webkitdirectory", "")}
                    onChange={(e) => startImport(e.target.files)}
                  />
                </label>
                <button className="menu-item" onClick={doExport}>
                  Exporteren als Obsidian-kluis (zip)
                </button>
                <button className="menu-item" onClick={() => (setMenu(false), setView("trash"))}>
                  Prullenbak{trashCount ? ` (${trashCount})` : ""}
                </button>
                <button className="menu-item" onClick={() => (setMenu(false), setSwitcher(true))}>
                  Snelkiezer <span className="muted small">Ctrl+O</span>
                </button>
                {obsidianOn && (
                  <button className="menu-item" onClick={() => (setMenu(false), setObsidian(true))}>
                    Obsidian (VaultX Sync)…
                  </button>
                )}
                {dailyOn && (
                  <button className="menu-item" onClick={() => (setMenu(false), setDailyDialog(true))}>
                    Dagnotitie instellen…
                  </button>
                )}
                {publishOn && (
                  <button className="menu-item" onClick={() => (setMenu(false), setPublishedList(true))}>
                    Gepubliceerde notities…
                  </button>
                )}
              </div>
            )}
            {publishOn && publishedList && (
              <Suspense fallback={null}>
                <PublishedList
                  onClose={() => setPublishedList(false)}
                  onOpen={(id) => {
                    setPublishedList(false);
                    openNote(id);
                  }}
                />
              </Suspense>
            )}
            <ObsidianDialog open={obsidian} onClose={() => setObsidian(false)} />
            {dailyOn && (
              <DailyDialog
                open={dailyDialog}
                onClose={() => setDailyDialog(false)}
                onClosed={() => moreButton.current?.focus()}
                settings={dailyCfg.data?.settings ?? VAULTX_DEFAULTS}
                source={dailyCfg.data?.source ?? "vaultx"}
                folders={index.folders}
                notePaths={dailyDialog ? dailyNotePaths() : []}
                onSave={saveDaily}
              />
            )}
          </div>
        </div>
        {dailyOn && calendar && dailyCfg.data && (
          <DailyCalendar
            id="notes-calendar"
            settings={dailyCfg.data.settings}
            paths={notePaths}
            activePath={current ? notePath(current).toLowerCase() : null}
            onOpen={openDay}
          />
        )}
        <input
          className="notes-search"
          type="search"
          placeholder="Zoeken… (#tag, map:x, -woord)"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        {query.trim() ? (
          <SearchResults index={index} query={query} currentId={currentId} onOpen={openNote} />
        ) : (
          <>
            {pinned.length > 0 && (
              <div className="side-group">
                <div className="side-label">Bladwijzers</div>
                <ul className="tree">
                  {pinned.map((n) => (
                    <li key={n.id}>
                      <button className={`tree-item${n.id === currentId ? " active" : ""}`} onClick={() => openNote(n.id)}>
                        ★ {n.title}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <div className="side-tabs">
              <button className={sideTab === "files" ? "active" : undefined} onClick={() => setSideTab("files")} title={`${index.notes.length} notities`}>
                Bestanden
              </button>
              <button className={sideTab === "tags" ? "active" : undefined} onClick={() => setSideTab("tags")} title={`${index.tags.size} tags`}>
                Tags
              </button>
              <button className={sideTab === "attachments" ? "active" : undefined} onClick={() => setSideTab("attachments")} title={`${files.files?.length ?? 0} bijlagen`}>
                Bijlagen
              </button>
            </div>
            {sideTab === "files" ? (
              <FileTree index={index} currentId={currentId} onOpen={openNote} onMove={moveNote} />
            ) : sideTab === "tags" ? (
              <TagList index={index} onTag={(t) => setQuery(`#${t}`)} />
            ) : (
              <AttachmentList
                files={files.files}
                usage={files.usage}
                index={index}
                allNotes={all}
                unreadable={store.unreadable}
                onInsert={current && mode !== "read" ? (f) => editor.current?.insert(`![[${f.name}]]`) : undefined}
                onDownload={downloadFile}
                onDelete={deleteFile}
                onRemove={(f) => files.remove(f.id)}
                onOpen={openNote}
              />
            )}
          </>
        )}
        <div className="notes-side-foot">
          <span className="muted small">🔒 End-to-end versleuteld</span>
          <button className="btn btn-ghost" onClick={() => (void flush().then(lock))}>
            Vergrendelen
          </button>
        </div>
      </aside>

      <section className="notes-main">
        {toast && <div className="toast">{toast}</div>}
        <ErrorBox error={error} />
        {store.unreadable > 0 && (
          <div className="warn-box small">{store.unreadable} notities konden niet ontsleuteld worden en worden niet getoond.</div>
        )}
        {view === "trash" ? (
          <TrashView
            notes={all}
            onRestore={(id) => void run(() => store.restore(id))}
            onDelete={(ids) => void run(async () => {
              for (const id of ids) await store.remove(id);
            })}
          />
        ) : view === "tasks" ? (
          <TasksView
            tasks={tasks}
            today={isoDate()}
            inbox={INBOX}
            onToggle={(t) => toggleTaskRef(t.noteId, t.line, t.key)}
            onOpen={openNote}
            onAdd={addTask}
          />
        ) : view === "graph" ? (
          <div className="graph-page">
            <h2>Grafiek</h2>
            <GraphView index={index} currentId={currentId} onOpen={openNote} onTag={(t) => setQuery(`#${t}`)} />
          </div>
        ) : !current || !draft ? (
          <EmptyState count={index.notes.length} onNew={newNote} onWelcome={welcome} onSwitch={() => setSwitcher(true)} />
        ) : (
          <>
            <div className="note-head">
              <div className="note-path">
                <input
                  className="note-folder"
                  list="note-folders"
                  value={draft.folder}
                  placeholder="(hoofdmap)"
                  aria-label="Map"
                  onChange={(e) => edit({ folder: e.target.value })}
                  onBlur={() => draft.folder !== cleanFolder(draft.folder) && edit({ folder: cleanFolder(draft.folder) })}
                />
                <datalist id="note-folders">
                  {index.folders.map((f) => (
                    <option key={f} value={f} />
                  ))}
                </datalist>
                <span className={`save-state save-${saveState}`}>
                  {{ saved: "Bewaard", dirty: "Gewijzigd", saving: "Bewaren…", error: "Niet bewaard" }[saveState]}
                </span>
                <div className="note-actions">
                  {!isCanvas(draft) && <div className="seg" role="group" aria-label="Weergave">
                    {isBoard && (
                      <button className={showBoard ? "active" : undefined} onClick={() => setMarkdownOf(null)}>
                        Bord
                      </button>
                    )}
                    {(["edit", "split", "read"] as Mode[]).map((m) => (
                      <button
                        key={m}
                        className={!showBoard && mode === m ? "active" : undefined}
                        onClick={() => {
                          setMode(m);
                          if (isBoard) setMarkdownOf(current.id);
                        }}
                      >
                        {{ edit: "Bewerken", split: "Naast elkaar", read: "Lezen" }[m]}
                      </button>
                    ))}
                  </div>}
                  <button className="btn btn-ghost" onClick={togglePin} title={draft.pinned ? "Bladwijzer weghalen" : "Bladwijzer"}>
                    {draft.pinned ? "★" : "☆"}
                  </button>
                  <button className="btn btn-ghost" onClick={() => (void flush(), setHistory(true))}>
                    Geschiedenis
                  </button>
                  {publishOn && !isCanvas(draft) && (
                    <button className="btn btn-ghost" onClick={() => (void flush(), setPublishing(true))}>
                      Publiceren
                    </button>
                  )}
                  <button className="btn btn-ghost btn-danger-text" onClick={trashCurrent}>
                    Verwijderen
                  </button>
                </div>
              </div>
              <div className="note-title-row">
                <input
                  className="note-title"
                  value={draft.title}
                  aria-label="Titel"
                  onFocus={() => (titleAtFocus.current = { title: current.title, path: notePath(current) })}
                  onChange={(e) => edit({ title: e.target.value })}
                  onBlur={commitTitle}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      (e.target as HTMLInputElement).blur();
                      editor.current?.focus();
                    }
                  }}
                />
              </div>
            </div>
            {conflict && (
              <div className="warn-box">
                Deze notitie is intussen op een ander tabblad of toestel gewijzigd.{" "}
                <button className="btn btn-ghost" onClick={() => resolveConflict("mine")}>
                  Mijn versie bewaren
                </button>
                <button className="btn btn-ghost" onClick={() => resolveConflict("theirs")}>
                  Andere versie laden
                </button>
              </div>
            )}
            {isCanvas(draft) ? (
              <CanvasView
                key={current.id}
                body={draft.body}
                onChange={(body) => edit({ body })}
                ctx={ctx}
                files={files.files ?? []}
                onContentClick={onPreviewClick}
                onOpen={openNote}
              />
            ) : showBoard ? (
              <Suspense fallback={<Loading />}>
                <KanbanBoard
                  key={current.id}
                  body={draft.body}
                  ctx={selfCtx}
                  onChange={(body) => edit({ body })}
                  onContentClick={onPreviewClick}
                  onMarkdown={showLine}
                />
              </Suspense>
            ) : (<>
            {mode !== "read" && (
              <div className="md-toolbar">
                <button onClick={() => editor.current?.wrap("**")} title="Vet (Ctrl+B)">
                  <b>B</b>
                </button>
                <button onClick={() => editor.current?.wrap("*")} title="Cursief (Ctrl+I)">
                  <i>I</i>
                </button>
                <button onClick={() => editor.current?.wrap("==")} title="Markeren">
                  <mark>M</mark>
                </button>
                <button onClick={() => editor.current?.wrap("[[", "]]")} title="Link naar notitie">
                  [[ ]]
                </button>
                <button onClick={() => editor.current?.insert("\n- [ ] ")} title="Taak">
                  ☐ Taak
                </button>
                <button onClick={() => editor.current?.insert("\n> [!note] Titel\n> ")} title="Callout">
                  Callout
                </button>
                <button onClick={() => editor.current?.wrap("||")} title="Geheim: wazig tot je klikt">
                  Geheim
                </button>
                <label className="md-toolbar-file" title="Bijlage toevoegen (of plak/sleep een bestand in de tekst)">
                  {uploading ? `Opladen… (${uploading})` : "Bijlage"}
                  <input
                    type="file"
                    multiple
                    hidden
                    onChange={(e) => {
                      const list = [...(e.target.files ?? [])];
                      e.target.value = "";
                      if (list.length) attach(list);
                    }}
                  />
                </label>
                {templates.length > 0 && (
                  <select
                    value=""
                    onChange={(e) => {
                      const t = templates.find((x) => x.id === e.target.value);
                      if (t) editor.current?.insert(applyTemplate(t.body, draft.title));
                    }}
                  >
                    <option value="">Sjabloon invoegen…</option>
                    {templates.map((t) => (
                      <option key={t.id} value={t.id}>
                        {t.title}
                      </option>
                    ))}
                  </select>
                )}
              </div>
            )}
            <div className={`note-body mode-${mode}`}>
              {mode !== "read" && (
                <Editor
                  ref={editor}
                  value={draft.body}
                  onChange={(body) => edit({ body })}
                  suggestions={suggestions}
                  onSaveNow={() => void flush()}
                  onFiles={attach}
                  placeholder="Schrijf in Markdown. [[ voor een link, # voor een tag. Plak of sleep een afbeelding om ze toe te voegen."
                />
              )}
              {mode !== "edit" && rendered && (
                <div className="preview" ref={previewRef}>
                  {propsOn ? (
                    <Suspense fallback={<PropertiesTable props={rendered.props} />}>
                      <PropertiesEditor
                        body={draft.body}
                        types={propTypes}
                        bodies={() => index.notes.map((n) => n.body)}
                        onChange={(body) => edit({ body })}
                        onNewType={recordType}
                      />
                    </Suspense>
                  ) : (
                    <PropertiesTable props={rendered.props} />
                  )}
                  {mode === "read" && <h1 className="preview-title">{draft.title}</h1>}
                  <div className="md" onClick={onPreviewClick} dangerouslySetInnerHTML={{ __html: rendered.html }} />
                </div>
              )}
            </div>
            </>)}
            {publishOn && publishing && (
              <Suspense fallback={null}>
                <PublishDialog
                  key={current.id}
                  noteId={current.id}
                  noteTitle={draft.title}
                  html={publishHtml}
                  onClose={() => setPublishing(false)}
                />
              </Suspense>
            )}
            <HistoryModal
              open={history}
              note={current}
              load={store.versions}
              ctx={ctx}
              onClose={() => setHistory(false)}
              onRestore={restoreVersion}
            />
          </>
        )}
      </section>

      {view === "note" && current && draft && (
        <MetaPanel
          index={index}
          note={current}
          draft={draft}
          drawing={excalidrawOn && !isCanvas(draft) && isExcalidraw(draft)}
          onOpen={openNote}
          onHeading={(h: Heading) =>
            showBoard ? showLine(h.line) : mode === "read" ? scrollToHeading(slug(h.text)) : editor.current?.scrollToLine(h.line)
          }
          onLinkMention={linkMention}
          onTag={(t) => setQuery(`#${t}`)}
        />
      )}

      <QuickSwitcher
        open={switcher}
        index={index}
        onClose={() => setSwitcher(false)}
        onOpen={openNote}
        onCreate={(title) => void run(() => createNote(title))}
        currentId={current?.id ?? null}
      />
      <ImportDialog plan={importPlan} progress={importing} onCancel={() => setImportPlan(null)} onConfirm={doImport} />
    </div>
  );
}

function EmptyState({ count, onNew, onWelcome, onSwitch }: { count: number; onNew: () => void; onWelcome: () => void; onSwitch: () => void }) {
  return (
    <div className="notes-empty">
      <h2>{count ? "Kies een notitie" : "Nog geen notities"}</h2>
      <p className="muted">
        Markdown-notities zoals in Obsidian: links tussen notities, backlinks, tags, een grafiek, dagnotities en
        sjablonen. Alles end-to-end versleuteld met je kluissleutel.
      </p>
      <div className="row wrap">
        <button className="btn btn-primary" onClick={onNew}>
          Nieuwe notitie
        </button>
        {count === 0 && (
          <button className="btn" onClick={onWelcome}>
            Voorbeeldnotities maken
          </button>
        )}
        {count > 0 && (
          <button className="btn" onClick={onSwitch}>
            Zoek een notitie (Ctrl+O)
          </button>
        )}
      </div>
      {count === 0 && <p className="muted small">Een Obsidian-kluis overzetten? Kies ⋯ en daarna "Obsidian-kluis (map) importeren".</p>}
    </div>
  );
}

function ImportDialog({
  plan,
  progress,
  onCancel,
  onConfirm,
}: {
  plan: ImportPlan | null;
  progress: number | null;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  if (!plan) return null;
  return (
    <div className="overlay">
      <div className="modal-card">
        <h2>Importeren</h2>
        <p>
          {plan.docs.length} {plan.docs.length === 1 ? "notitie" : "notities"}
          {plan.attachments.length > 0 && ` en ${plan.attachments.length} ${plan.attachments.length === 1 ? "bijlage" : "bijlagen"}`}{" "}
          worden in je browser versleuteld en toegevoegd.
        </p>
        {plan.skipped.length > 0 && (
          <details>
            <summary>{plan.skipped.length} bestanden overgeslagen</summary>
            <ul className="small">
              {plan.skipped.slice(0, 50).map((s) => (
                <li key={s.name}>
                  {s.name}: {s.reason}
                </li>
              ))}
            </ul>
          </details>
        )}
        <div className="form-actions" style={{ gap: 8 }}>
          <button className="btn" onClick={onCancel} disabled={progress !== null}>
            Annuleren
          </button>
          <button
            className="btn btn-primary"
            onClick={onConfirm}
            disabled={!(plan.docs.length + plan.attachments.length) || progress !== null}
          >
            {progress !== null ? `Bezig… ${progress}/${plan.docs.length + plan.attachments.length}` : "Importeren"}
          </button>
        </div>
      </div>
    </div>
  );
}
