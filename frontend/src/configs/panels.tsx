// Configs-kluis (backlog 122): de onderdelen van de pagina Configs (pages/Configs.tsx): de boom,
// een bestand bekijken en bewerken, een map, de prullenbak en de vensters (pad, versies, import).

import { memo, useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type FormEvent, type ReactNode } from "react";
import { QuickPicker, type PickerOption } from "../components/QuickPicker";
import { Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { formatDate, relative } from "../format";
import { CodeEditor, CodeView, DiffView } from "./code";
import {
  LANGUAGES,
  baseName,
  byteLength,
  cleanPath,
  dirName,
  docOf,
  fileSwitcherItems,
  fillTemplate,
  isJinja,
  isTemplate,
  languageName,
  languageOf,
  lineCount,
  sizeLabel,
  templateFields,
  type ConfigFile,
  type TreeFolder,
} from "./model";
import type { ConfigVersion } from "./store";
import { readInput, readZip, type ImportPlan, type Incoming } from "./transfer";

/** Een bestand in de editor: de tekst en de revisie waarop ze gebaseerd is. */
export interface Draft {
  id: string;
  body: string;
  lang: string;
  /** Revisie waarop de wijziging gebaseerd is. */
  base: number;
}

const DRAG_TYPE = "application/x-vaultx-config";

function countFiles(t: TreeFolder): number {
  return t.files.length + t.folders.reduce((n, f) => n + countFiles(f), 0);
}

export const ConfigTree = memo(function ConfigTree({
  tree,
  collapsed,
  selectedFolder,
  fileId,
  onFolder,
  onFile,
  onDrop,
}: {
  tree: TreeFolder;
  collapsed: Set<string>;
  selectedFolder: string | null;
  fileId: string | null;
  onFolder: (path: string) => void;
  onFile: (id: string) => void;
  onDrop: (id: string, folder: string) => void;
}) {
  const [over, setOver] = useState<string | null>(null);
  const dropProps = (folder: string) => ({
    onDragOver: (e: DragEvent) => {
      if (!e.dataTransfer.types.includes(DRAG_TYPE)) return;
      e.preventDefault();
      setOver(folder);
    },
    onDragLeave: () => setOver((o) => (o === folder ? null : o)),
    onDrop: (e: DragEvent) => {
      e.preventDefault();
      setOver(null);
      const id = e.dataTransfer.getData(DRAG_TYPE);
      if (id) onDrop(id, folder);
    },
  });
  const renderFolder = (t: TreeFolder, depth: number): ReactNode => (
    <>
      {t.folders.map((sub) => {
        const open = !collapsed.has(sub.path);
        return (
          <li key={`d:${sub.path}`}>
            <button
              className={`tree-item tree-folder${selectedFolder === sub.path ? " active" : ""}${over === sub.path ? " drop" : ""}`}
              style={{ paddingLeft: 8 + depth * 14 }}
              aria-expanded={open}
              onClick={() => onFolder(sub.path)}
              {...dropProps(sub.path)}
            >
              <span className="tree-caret" aria-hidden="true">
                {open ? "▾" : "▸"}
              </span>
              {sub.name}
            </button>
            {open && <ul>{renderFolder(sub, depth + 1)}</ul>}
          </li>
        );
      })}
      {t.files.map((f) => (
        <li key={f.id}>
          <button
            className={`tree-item${f.id === fileId ? " active" : ""}`}
            style={{ paddingLeft: 22 + depth * 14 }}
            draggable
            onDragStart={(e) => e.dataTransfer.setData(DRAG_TYPE, f.id)}
            onClick={() => onFile(f.id)}
            title={f.path}
          >
            <span className="configs-name">{baseName(f.path)}</span>
          </button>
        </li>
      ))}
    </>
  );
  return (
    <div className="tree configs-tree">
      <ul>
        <li>
          <button
            className={`tree-item tree-folder${selectedFolder === "" ? " active" : ""}${over === "" ? " drop" : ""}`}
            onClick={() => onFolder("")}
            {...dropProps("")}
          >
            Alle configs
          </button>
          <ul>{renderFolder(tree, 0)}</ul>
        </li>
      </ul>
    </div>
  );
});

function Crumbs({ path, onFolder, current }: { path: string; onFolder: (path: string) => void; current?: boolean }) {
  const parts = path ? path.split("/") : [];
  return (
    <nav className="configs-crumbs small" aria-label="Map">
      <button className="link-btn" onClick={() => onFolder("")} aria-current={current && !parts.length ? "page" : undefined}>
        Alle configs
      </button>
      {parts.map((p, i) => (
        <span key={i} className="configs-crumb">
          <span className="muted" aria-hidden="true">
            /
          </span>
          <button
            className="link-btn"
            onClick={() => onFolder(parts.slice(0, i + 1).join("/"))}
            aria-current={current && i === parts.length - 1 ? "page" : undefined}
          >
            {p}
          </button>
        </span>
      ))}
    </nav>
  );
}

export function RecoveredDraft({
  draft,
  file,
  onResume,
  onDiscard,
}: {
  draft: Draft & { at: string };
  file: ConfigFile | null;
  onResume: (f: ConfigFile) => void;
  onDiscard: () => void;
}) {
  return (
    <div className="warn-box small configs-recovered" role="status">
      <span>
        {file ? (
          <>
            Niet-bewaarde wijzigingen aan <b>{file.path}</b> van {relative(draft.at)}.
          </>
        ) : (
          <>Niet-bewaarde wijzigingen aan een bestand dat niet meer bestaat.</>
        )}
      </span>
      {file && (
        <button className="btn" onClick={() => onResume(file)}>
          Verder bewerken
        </button>
      )}
      <button className="btn btn-ghost" onClick={onDiscard}>
        Weggooien
      </button>
    </div>
  );
}

export function FileView({
  file,
  draft,
  dirty,
  line,
  menuOpen,
  busy,
  conflict,
  onMenu,
  onFolder,
  onLine,
  onEdit,
  onDraft,
  onSave,
  onClose,
  onCopy,
  onDownload,
  onVersions,
  onMove,
  onDuplicate,
  onFromTemplate,
  onCompare,
  onTrash,
  onRestore,
  onShowConflict,
  onDropMine,
}: {
  file: ConfigFile;
  draft: Draft | null;
  dirty: boolean;
  line: number | null;
  menuOpen: boolean;
  busy: boolean;
  conflict: ConfigFile | null;
  onMenu: (open: boolean) => void;
  onFolder: (path: string) => void;
  onLine: (line: number) => void;
  onEdit: () => void;
  onDraft: (change: Partial<Draft>) => void;
  onSave: (overwrite?: boolean) => void;
  onClose: () => void;
  onCopy: () => void;
  onDownload: () => void;
  onVersions: () => void;
  onMove: () => void;
  onDuplicate: () => void;
  /** Enkel bij een template: nieuw bestand met dit template al gekozen (backlog 139). */
  onFromTemplate?: () => void;
  /** Enkel als er nog een ander bestand is: dit bestand naast een ander leggen (backlog 161). */
  onCompare?: () => void;
  onTrash: () => void;
  onRestore: () => void;
  onShowConflict: (theirs: ConfigFile) => void;
  onDropMine: (theirs: ConfigFile) => void;
}) {
  const name = baseName(file.path);
  const body = draft ? draft.body : file.body;
  const chosen = draft ? draft.lang : file.lang;
  const lang = languageOf(file.path, body, chosen);
  const bytes = useMemo(() => byteLength(body), [body]);
  const lines = useMemo(() => lineCount(body), [body]);
  return (
    <div className="configs-file">
      <Crumbs path={dirName(file.path)} onFolder={onFolder} />
      <div className="configs-title-row">
        <h1 className="configs-title">{name}</h1>
        {file.deleted_at ? (
          <div className="configs-actions">
            <button className="btn" onClick={onRestore}>
              Terugzetten
            </button>
          </div>
        ) : draft ? (
          <div className="configs-actions">
            <label className="configs-lang">
              <span className="muted small">Taal</span>
              <select value={draft.lang} onChange={(e) => onDraft({ lang: e.target.value })}>
                {LANGUAGES.map(([code, label]) => (
                  <option key={code} value={code}>
                    {code ? label : `Automatisch (${languageName(languageOf(file.path, body, ""))})`}
                  </option>
                ))}
              </select>
            </label>
            <span className={`save-state${dirty ? " save-dirty" : ""}`}>{dirty ? "Niet bewaard" : "Bewaard"}</span>
            <button className="btn btn-primary" onClick={() => onSave()} disabled={busy || !dirty}>
              Bewaren
            </button>
            <button className="btn" onClick={onClose}>
              {dirty ? "Annuleren" : "Sluiten"}
            </button>
          </div>
        ) : (
          <div className="configs-actions">
            <button className="btn btn-primary" onClick={onEdit}>
              Bewerken
            </button>
            <button className="btn" onClick={onCopy}>
              Kopiëren
            </button>
            <button className="btn" onClick={onDownload}>
              Downloaden
            </button>
            <button className="btn" onClick={onVersions}>
              Versies
            </button>
            <div className="menu-wrap">
              <button className="btn btn-ghost" onClick={() => onMenu(!menuOpen)} aria-label="Meer acties voor dit bestand" aria-expanded={menuOpen}>
                ⋯
              </button>
              {menuOpen && (
                <div className="menu menu-right" onKeyDown={(e) => e.key === "Escape" && onMenu(false)}>
                  {onCompare && (
                    <button className="menu-item" onClick={onCompare}>
                      Vergelijk met ander bestand…
                    </button>
                  )}
                  {onFromTemplate && isTemplate(file.path) && (
                    <button className="menu-item" onClick={onFromTemplate}>
                      Nieuw bestand uit dit template…
                    </button>
                  )}
                  <button className="menu-item" onClick={onMove}>
                    Hernoemen of verplaatsen…
                  </button>
                  <button className="menu-item" onClick={onDuplicate}>
                    Kopie maken…
                  </button>
                  <button className="menu-item btn-danger-text" onClick={onTrash}>
                    Naar de prullenbak
                  </button>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
      <p className="muted small configs-meta">
        {languageName(lang)} · {lines} {lines === 1 ? "regel" : "regels"} · {sizeLabel(bytes)} · versie {file.revision} · bewaard{" "}
        <span title={formatDate(file.updated_at)}>{relative(file.updated_at)}</span>
        {file.deleted_at && <> · in de prullenbak sinds {relative(file.deleted_at)}</>}
      </p>
      {conflict && draft && (
        <div className="warn-box small configs-conflict" role="alert">
          <p>
            Dit bestand werd intussen elders bewaard (versie {conflict.revision}, {relative(conflict.updated_at)}). Je wijzigingen staan nog
            in de editor.
          </p>
          <div className="row">
            <button className="btn" onClick={() => onShowConflict(conflict)}>
              Verschil bekijken
            </button>
            <button className="btn" onClick={() => onSave(true)}>
              Toch mijn versie bewaren
            </button>
            <button className="btn btn-ghost" onClick={() => onDropMine(conflict)}>
              Mijn wijzigingen weggooien
            </button>
          </div>
          <p className="muted">Ook als je jouw versie bewaart, blijft de andere bij de versies staan.</p>
        </div>
      )}
      {draft ? (
        <>
          <CodeEditor value={draft.body} lang={lang} onChange={(v) => onDraft({ body: v })} onSave={() => onSave()} label={`Inhoud van ${name}`} />
          <p className="muted small configs-hint">
            Tab springt in, Shift+Tab terug; Esc en dan Tab verlaat het tekstvak. Ctrl+S bewaart. Elke bewaring blijft als versie bewaard.
          </p>
        </>
      ) : (
        <CodeView body={file.body} lang={lang} line={line} onLine={onLine} label={`Inhoud van ${name}`} />
      )}
    </div>
  );
}

export function FolderView({
  path,
  node,
  empty,
  onFolder,
  onFile,
  onNewFile,
  onNewFolder,
  onMove,
  onExport,
  onTrash,
  onImport,
}: {
  path: string;
  node: TreeFolder | null;
  empty: boolean;
  onFolder: (path: string) => void;
  onFile: (id: string) => void;
  onNewFile: () => void;
  onNewFolder: () => void;
  onMove: () => void;
  onExport: () => void;
  onTrash: () => void;
  onImport: (source: Promise<Incoming[]>) => void;
}) {
  if (!node) return <Empty>Deze map bestaat niet (meer).</Empty>;
  return (
    <div className="configs-folder">
      {path && <Crumbs path={dirName(path)} onFolder={onFolder} />}
      <div className="configs-title-row">
        <h1 className="configs-title">{path ? baseName(path) : "Alle configs"}</h1>
        <div className="configs-actions">
          {path && (
            <>
              <button className="btn" onClick={onNewFile}>
                + Bestand hier
              </button>
              <button className="btn" onClick={onNewFolder}>
                + Submap
              </button>
              <button className="btn" onClick={onMove}>
                Hernoemen of verplaatsen…
              </button>
            </>
          )}
          {!empty && (
            <button className="btn" onClick={onExport}>
              {path ? "Map exporteren (zip)" : "Alles exporteren (zip)"}
            </button>
          )}
          {path && (
            <button className="btn btn-ghost btn-danger-text" onClick={onTrash}>
              Map naar de prullenbak
            </button>
          )}
        </div>
      </div>
      {empty && !path ? (
        <div className="configs-welcome">
          <p>
            Bewaar hier je configs, scripts, txt-bestanden en templates: <code>nginx/sites/vaultx.conf</code>, <code>docker/compose.yml</code>,{" "}
            <code>scripts/backup.sh</code>. Alles wordt in je browser versleuteld met je kluissleutel; de server ziet geen namen en geen inhoud.
          </p>
          <p>Elke keer dat je een bestand bewaart, blijft de vorige versie bewaard (de laatste 50) en kan je ze vergelijken of terugzetten.</p>
          <div className="row">
            <button className="btn btn-primary" onClick={onNewFile}>
              Eerste bestand maken
            </button>
            <label className="btn">
              Map importeren…
              <input
                type="file"
                multiple
                hidden
                ref={(el) => el?.setAttribute("webkitdirectory", "")}
                onChange={(e) => e.target.files && onImport(readInput(e.target.files))}
              />
            </label>
            <label className="btn">
              Zip importeren…
              <input
                type="file"
                accept=".zip,application/zip"
                hidden
                onChange={(e) => {
                  const z = e.target.files?.[0];
                  if (z) onImport(z.arrayBuffer().then((b) => readZip(new Uint8Array(b))));
                }}
              />
            </label>
          </div>
        </div>
      ) : !node.folders.length && !node.files.length ? (
        <Empty>Deze map is leeg.</Empty>
      ) : (
        <table className="configs-table">
          <thead>
            <tr>
              <th>Naam</th>
              <th>Taal</th>
              <th className="right">Grootte</th>
              <th>Gewijzigd</th>
            </tr>
          </thead>
          <tbody>
            {node.folders.map((f) => (
              <tr key={`d:${f.path}`}>
                <td>
                  <button className="link-btn" onClick={() => onFolder(f.path)}>
                    📁 {f.name}
                  </button>
                </td>
                <td className="muted">Map</td>
                <td className="right muted">
                  {countFiles(f)} {countFiles(f) === 1 ? "bestand" : "bestanden"}
                </td>
                <td />
              </tr>
            ))}
            {node.files.map((f) => (
              <tr key={f.id}>
                <td>
                  <button className="link-btn" onClick={() => onFile(f.id)}>
                    {baseName(f.path)}
                  </button>
                </td>
                <td className="muted">{languageName(languageOf(f.path, f.body, f.lang))}</td>
                <td className="right muted nowrap">{sizeLabel(byteLength(f.body))}</td>
                <td className="muted nowrap" title={formatDate(f.updated_at)}>
                  {relative(f.updated_at)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export function TrashView({ files, onRestore, onRemove }: { files: ConfigFile[]; onRestore: (f: ConfigFile) => void; onRemove: (items: ConfigFile[]) => void }) {
  const trashed = files.filter((f) => f.deleted_at).sort((a, b) => (b.deleted_at ?? "").localeCompare(a.deleted_at ?? ""));
  return (
    <div className="trash">
      <div className="configs-title-row">
        <h1 className="configs-title">Prullenbak</h1>
        {trashed.length > 0 && (
          <div className="configs-actions">
            <button className="btn btn-danger" onClick={() => onRemove(trashed)}>
              Prullenbak leegmaken
            </button>
          </div>
        )}
      </div>
      {!trashed.length ? (
        <Empty>De prullenbak is leeg.</Empty>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Pad</th>
              <th>Verwijderd</th>
              <th>
                <span className="sr-only">Acties</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {trashed.map((f) => (
              <tr key={f.id}>
                <td className="mono">
                  {f.kind === "folder" ? "📁 " : ""}
                  {f.path}
                </td>
                <td title={formatDate(f.deleted_at)}>{relative(f.deleted_at)}</td>
                <td className="right nowrap">
                  <button className="btn btn-ghost" onClick={() => onRestore(f)}>
                    Terugzetten
                  </button>
                  <button className="btn btn-ghost btn-danger-text" onClick={() => onRemove([f])}>
                    Definitief verwijderen
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

/** De standaardwaarden van de invulvelden van een template. */
const defaults = (t: ConfigFile | null) => new Map(t ? templateFields(t.body).map((f) => [f.name, f.def]) : []);

export function PathDialog({
  title,
  label,
  initial,
  confirm: confirmLabel,
  folders,
  templates,
  initialTemplate,
  onSubmit,
  onClose,
}: {
  title: string;
  label: string;
  initial: string;
  confirm: string;
  folders: string[];
  templates?: ConfigFile[];
  /** Id van het template dat al gekozen is, met zijn invulvelden meteen in beeld (backlog 139). */
  initialTemplate?: string;
  /** Met een template: de inhoud (invulvelden al ingevuld) en de taal. */
  onSubmit: (path: string, template: { body: string; lang: string } | null) => Promise<void>;
  onClose: () => void;
}) {
  const [value, setValue] = useState(initial);
  const start = templates?.find((t) => t.id === initialTemplate) ?? null;
  const [template, setTemplate] = useState(start?.id ?? "");
  // Invulvelden ({{naam}}, {{naam|standaard}}) van het gekozen template (backlog 129).
  // In een Jinja-bestand is {{ x | filter }} geen invulveld: daar standaard niets invullen.
  const [fill, setFill] = useState(() => !start || !isJinja(start.path));
  const [values, setValues] = useState<Map<string, string>>(() => defaults(start));
  const chosen = templates?.find((t) => t.id === template) ?? null;
  const fields = useMemo(() => (chosen ? templateFields(chosen.body) : []), [chosen]);
  const pickTemplate = (id: string) => {
    const t = templates?.find((x) => x.id === id) ?? null;
    setTemplate(id);
    setValues(defaults(t));
    setFill(!t || !isJinja(t.path));
  };
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const el = input.current;
    if (!el) return;
    // Bij hernoemen de naam zonder extensie selecteren, anders de cursor achteraan.
    const name = initial.slice(initial.lastIndexOf("/") + 1);
    const dot = name.lastIndexOf(".");
    const start = initial.length - name.length;
    el.focus();
    if (name) el.setSelectionRange(start, dot > 0 ? start + dot : initial.length);
    else el.setSelectionRange(initial.length, initial.length);
  }, [initial]);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const body = chosen && fill ? fillTemplate(chosen.body, values) : (chosen?.body ?? "");
      await onSubmit(cleanPath(value), chosen ? { body, lang: chosen.lang } : null);
      onClose();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal title={title} open onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <label className="field">
          <span>{label}</span>
          <input ref={input} className="mono" value={value} onChange={(e) => setValue(e.target.value)} list="configs-folders" spellCheck={false} autoComplete="off" />
        </label>
        <datalist id="configs-folders">
          {folders.map((f) => (
            <option key={f} value={`${f}/`} />
          ))}
        </datalist>
        {templates && templates.length > 0 && (
          <label className="field">
            <span>Beginnen met</span>
            <select value={template} onChange={(e) => pickTemplate(e.target.value)}>
              <option value="">Een leeg bestand</option>
              {templates.map((t) => (
                <option key={t.id} value={t.id}>
                  Template {t.path}
                </option>
              ))}
            </select>
          </label>
        )}
        {chosen && fields.length > 0 && (
          <fieldset className="form-group">
            <legend>Invulvelden</legend>
            <label className="check">
              <input type="checkbox" checked={fill} onChange={(e) => setFill(e.target.checked)} />
              {fields.length === 1 ? "Het invulveld invullen" : `De ${fields.length} invulvelden invullen`}
            </label>
            {fill &&
              fields.map((f) => (
                <label key={f.name} className="field">
                  <span className="mono">{f.name}</span>
                  <input
                    className="mono"
                    value={values.get(f.name) ?? ""}
                    onChange={(e) => {
                      const v = e.target.value;
                      setValues((m) => new Map(m).set(f.name, v));
                    }}
                    spellCheck={false}
                    autoComplete="off"
                  />
                </label>
              ))}
            <small className="muted">
              {fill
                ? "Een leeg veld laat {{" + fields[0].name + "}} gewoon staan."
                : "Het template komt ongewijzigd in het nieuwe bestand, met de {{…}} erin."}
            </small>
          </fieldset>
        )}
        <p className="muted small">Mappen scheid je met /, bijvoorbeeld nginx/sites/vaultx.conf. Een map die nog niet bestaat, komt er vanzelf.</p>
        <ErrorBox error={error} />
        <div className="form-actions">
          <button type="button" className="btn" onClick={onClose}>
            Annuleren
          </button>
          <button className="btn btn-primary" disabled={busy || !value.trim()}>
            {confirmLabel}
          </button>
        </div>
      </form>
    </Modal>
  );
}

type Compare = "changes" | "now" | "other" | "text";

export function VersionsDialog({
  file,
  load,
  onRestore,
  onCopy,
  onClose,
}: {
  file: ConfigFile;
  load: (id: string) => Promise<ConfigVersion[]>;
  onRestore: (f: ConfigFile, v: ConfigVersion) => Promise<void>;
  onCopy: (text: string) => void;
  onClose: () => void;
}) {
  const [versions, setVersions] = useState<ConfigVersion[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [selected, setSelected] = useState(0);
  const [compare, setCompare] = useState<Compare>("changes");
  // Vergelijk met… (backlog 151): de andere kant, als revisie. Blijft staan als je in de lijst
  // een andere versie kiest, zodat je meerdere versies met eenzelfde versie kunt vergelijken.
  const [other, setOther] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const revision = file.revision;
  useEffect(() => {
    setVersions(null);
    setSelected(0);
    load(file.id).then(setVersions, setError);
  }, [file.id, revision, load]);
  // 0 = de huidige versie, daarna de bewaarde versies (nieuwste eerst).
  const entries = useMemo(
    () => [{ revision: file.revision, saved_at: file.updated_at, doc: docOf(file) }, ...(versions ?? [])],
    [file, versions],
  );
  const cur = entries[selected];
  const prev = entries[selected + 1];
  // Zonder keuze: de vorige versie, of bij de oudste de eerstvolgende.
  const otherEntry = entries.find((e) => e.revision === other && e !== cur) ?? prev ?? entries[selected - 1];
  // Altijd van oud naar nieuw, wat je ook als eerste koos.
  const [older, newer] = otherEntry && cur && otherEntry.revision > cur.revision ? [cur, otherEntry] : [otherEntry, cur];
  const newerName = newer === entries[0] ? "nu" : `versie ${newer?.revision}`;
  const lang = cur ? languageOf(cur.doc.path, cur.doc.body, cur.doc.lang) : "";
  return (
    <Modal title={`Versies van ${baseName(file.path)}`} open wide onClose={onClose}>
      <ErrorBox error={error} />
      {!versions ? (
        <Loading />
      ) : (
        <div className="history configs-history">
          <ul className="history-list" aria-label="Versies">
            {entries.map((v, i) => (
              <li key={v.revision}>
                <button className={i === selected ? "active" : undefined} onClick={() => setSelected(i)} aria-current={i === selected ? "true" : undefined}>
                  <span>{i === 0 ? "Huidige versie" : formatDate(v.saved_at)}</span>
                  <span className="muted small">
                    versie {v.revision}
                    {i === 0 ? ` · ${relative(v.saved_at)}` : ""}
                    {v.doc.path !== file.path ? ` · was ${v.doc.path}` : ""}
                  </span>
                </button>
              </li>
            ))}
          </ul>
          <div className="history-preview">
            {!versions.length && (
              <p className="muted small">
                Nog geen eerdere versies. Elke keer dat je dit bestand bewaart, blijft de vorige versie hier staan (de laatste 50).
              </p>
            )}
            {cur && (
              <>
                <div className="seg" role="group" aria-label="Weergave">
                  <button className={compare === "changes" ? "active" : undefined} aria-pressed={compare === "changes"} onClick={() => setCompare("changes")}>
                    Wijzigingen in deze versie
                  </button>
                  {selected > 0 && (
                    <button className={compare === "now" ? "active" : undefined} aria-pressed={compare === "now"} onClick={() => setCompare("now")}>
                      Verschil met nu
                    </button>
                  )}
                  {entries.length > 2 && (
                    <button className={compare === "other" ? "active" : undefined} aria-pressed={compare === "other"} onClick={() => setCompare("other")}>
                      Vergelijk met…
                    </button>
                  )}
                  <button className={compare === "text" ? "active" : undefined} aria-pressed={compare === "text"} onClick={() => setCompare("text")}>
                    Volledige tekst
                  </button>
                </div>
                {compare === "text" ? (
                  <CodeView body={cur.doc.body} lang={lang} label={`Versie ${cur.revision}`} />
                ) : compare === "other" && entries.length > 2 && older && newer ? (
                  <>
                    <label className="configs-lang">
                      <span className="muted small">Vergelijk versie {cur.revision} met</span>
                      <select value={otherEntry?.revision} onChange={(e) => setOther(Number(e.target.value))}>
                        {entries.map((v, i) =>
                          v === cur ? null : (
                            <option key={v.revision} value={v.revision}>
                              {i === 0 ? `de huidige versie (versie ${v.revision})` : `versie ${v.revision} · ${formatDate(v.saved_at)}`}
                            </option>
                          ),
                        )}
                      </select>
                    </label>
                    <p className="muted small">
                      Rood staat enkel in versie {older.revision}, groen enkel in {newer === entries[0] ? "de huidige versie" : `versie ${newer.revision}`}.
                      {older.doc.path !== newer.doc.path ? ` Het pad veranderde van ${older.doc.path} naar ${newer.doc.path}.` : ""}
                    </p>
                    <DiffView
                      before={older.doc.body}
                      after={newer.doc.body}
                      label={`Verschil tussen versie ${older.revision} en ${newerName}`}
                    />
                  </>
                ) : compare === "now" && selected > 0 ? (
                  <>
                    <p className="muted small">Rood staat enkel in versie {cur.revision}, groen enkel in de huidige versie.</p>
                    <DiffView before={cur.doc.body} after={file.body} label={`Verschil tussen versie ${cur.revision} en nu`} />
                  </>
                ) : prev ? (
                  <>
                    <p className="muted small">
                      Wat er veranderde ten opzichte van versie {prev.revision}
                      {prev.doc.path !== cur.doc.path ? ` (pad was ${prev.doc.path})` : ""}.
                    </p>
                    <DiffView before={prev.doc.body} after={cur.doc.body} label={`Wijzigingen in versie ${cur.revision}`} />
                  </>
                ) : (
                  <p className="muted small">Dit is de oudste bewaarde versie; kies Volledige tekst om ze te zien.</p>
                )}
                <div className="form-actions">
                  <button className="btn" onClick={() => onCopy(cur.doc.body)}>
                    Tekst kopiëren
                  </button>
                  {selected > 0 && (
                    <button
                      className="btn btn-primary"
                      disabled={busy || cur.doc.body === file.body}
                      onClick={() => {
                        setBusy(true);
                        setError(null);
                        onRestore(file, cur as ConfigVersion).then(onClose, (e) => (setError(e), setBusy(false)));
                      }}
                    >
                      Deze versie terugzetten
                    </button>
                  )}
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}

/** Snelkiezer (Ctrl+O, backlog 144): een bestand openen op naam of pad, recent geopend eerst. */
export function FileSwitcher({
  open,
  files,
  recent,
  currentId,
  compare = false,
  onOpen,
  onClose,
}: {
  open: boolean;
  files: ConfigFile[];
  /** Recent geopende id's (op dit toestel), nieuwste eerst. */
  recent: string[];
  currentId: string | null;
  /** Kiezen om mee te vergelijken (backlog 161): het huidige bestand staat er nooit in. */
  compare?: boolean;
  onOpen: (id: string) => void;
  onClose: () => void;
}) {
  const options = useCallback(
    (q: string): PickerOption[] =>
      fileSwitcherItems(files, q, recent, currentId)
        .filter(({ file }) => !compare || file.id !== currentId)
        .map(({ file, recent: r }) => ({
          key: file.id,
          label: baseName(file.path),
          hint: [dirName(file.path), r ? "recent geopend" : ""].filter(Boolean).join(" · ") || undefined,
        })),
    [files, recent, currentId, compare],
  );
  return (
    <QuickPicker
      title={compare ? "Vergelijken met" : "Bestand openen"}
      open={open}
      inputLabel="Bestand zoeken op naam of pad"
      listLabel="Bestanden"
      placeholder={compare ? "Typ een naam of pad… (Enter vergelijkt)" : "Typ een naam of pad… (Enter opent)"}
      options={options}
      empty={(q) =>
        q.trim()
          ? "Geen bestand gevonden."
          : files.some((f) => f.kind === "file" && !f.deleted_at)
            ? "Geen andere bestanden."
            : "Nog geen bestanden."
      }
      footer={
        compare
          ? "Kies het bestand om naast dit bestand te leggen. Recent geopende bestanden (op dit toestel) staan bovenaan."
          : "Sneltoets: Ctrl+O (⌘ op Mac). Recent geopende bestanden (op dit toestel) staan bovenaan; Ctrl+K zoekt ook in de inhoud."
      }
      onPick={(o) => onOpen(o.key)}
      onClose={onClose}
    />
  );
}

/**
 * Twee bestanden naast elkaar (backlog 161), bv. de nginx-config van twee hosts: rood staat enkel in
 * het eerste, groen enkel in het tweede. *Omwisselen* draait de richting om.
 */
export function CompareDialog({
  first,
  second,
  onOpen,
  onClose,
}: {
  first: ConfigFile;
  second: ConfigFile;
  onOpen: (id: string) => void;
  onClose: () => void;
}) {
  const [swapped, setSwapped] = useState(false);
  const [a, b] = swapped ? [second, first] : [first, second];
  return (
    <Modal title={`${baseName(first.path)} en ${baseName(second.path)} vergelijken`} open wide onClose={onClose}>
      <p className="muted small">
        Rood staat enkel in <span className="mono">{a.path}</span>, groen enkel in <span className="mono">{b.path}</span>.
      </p>
      <DiffView before={a.body} after={b.body} label={`Verschil tussen ${a.path} en ${b.path}`} />
      <div className="form-actions">
        <button className="btn" onClick={() => setSwapped((x) => !x)}>
          Omwisselen
        </button>
        <button className="btn" onClick={() => onOpen(second.id)}>
          {baseName(second.path)} openen
        </button>
      </div>
    </Modal>
  );
}

/** Hoeveel bij te werken bestanden het importvenster toont (de rest telt wel mee). */
const DIFF_LIST_MAX = 200;

/** Eén bestand dat een import zou bijwerken: pad en regels, het verschil pas als je het openklapt. */
function ImportDiff({ file, body }: { file: ConfigFile; body: string }) {
  const [open, setOpen] = useState(false);
  return (
    <li>
      <details onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary>
          <span className="mono">{file.path}</span>{" "}
          <span className="muted small">
            {lineCount(file.body)} → {lineCount(body)} regels
          </span>
        </summary>
        {open && <DiffView before={file.body} after={body} label={`Verschil in ${file.path}`} />}
      </details>
    </li>
  );
}

export function ImportDialog({ plan, target, onRun, onClose }: { plan: ImportPlan; target: string; onRun: () => Promise<void>; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const work = plan.create.length + plan.update.length;
  return (
    <Modal title="Importeren" open wide={plan.update.length > 0} onClose={onClose}>
      <p>
        Naar <b>{target || "Alle configs"}</b>:
      </p>
      <ul className="configs-plan">
        {plan.create.length > 0 && (
          <li>
            <b>{plan.create.length}</b> {plan.create.length === 1 ? "nieuw bestand" : "nieuwe bestanden"}
          </li>
        )}
        {plan.update.length > 0 && (
          <li>
            <b>{plan.update.length}</b> {plan.update.length === 1 ? "bestaand bestand" : "bestaande bestanden"} met een andere inhoud:{" "}
            {plan.update.length === 1 ? "wordt" : "worden"} bijgewerkt, de vorige versie blijft bewaard
          </li>
        )}
        {plan.same > 0 && <li>{plan.same} ongewijzigd</li>}
        {plan.ignored > 0 && <li className="muted">{plan.ignored} uit .git, node_modules of systeembestanden: overgeslagen</li>}
      </ul>
      {plan.update.length > 0 && (
        // Backlog 140: wat er per bestand verandert, voor je op Importeren klikt.
        <details className="configs-import-diff">
          <summary>Verschil per bestand bekijken</summary>
          <ul className="configs-diff-list">
            {plan.update.slice(0, DIFF_LIST_MAX).map((u) => (
              <ImportDiff key={u.file.id} file={u.file} body={u.body} />
            ))}
          </ul>
          {plan.update.length > DIFF_LIST_MAX && (
            <p className="muted small">En nog {plan.update.length - DIFF_LIST_MAX} andere bestanden.</p>
          )}
        </details>
      )}
      {plan.skipped.length > 0 && (
        <details>
          <summary>{plan.skipped.length} niet geïmporteerd</summary>
          <ul className="small configs-skipped">
            {plan.skipped.slice(0, 200).map((s, i) => (
              <li key={i}>
                <span className="mono">{s.path}</span>: {s.reason}
              </li>
            ))}
          </ul>
        </details>
      )}
      <ErrorBox error={error} />
      <div className="form-actions">
        <button className="btn" onClick={onClose}>
          Annuleren
        </button>
        <button
          className="btn btn-primary"
          disabled={busy || !work}
          onClick={() => {
            setBusy(true);
            onRun().then(onClose, (e) => (setError(e), setBusy(false)));
          }}
        >
          {busy ? "Importeren…" : work ? `${work} importeren` : "Niets te importeren"}
        </button>
      </div>
    </Modal>
  );
}
