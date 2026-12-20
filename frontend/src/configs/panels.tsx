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
import { t as tx } from "../i18n";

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
            {tx("configsUi.panels.allConfigs")}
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
    <nav className="configs-crumbs small" aria-label={tx("configsUi.panels.folder")}>
      <button className="link-btn" onClick={() => onFolder("")} aria-current={current && !parts.length ? "page" : undefined}>
        {tx("configsUi.panels.allConfigs")}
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
            {tx("configsUi.panels.unsavedChangesTo")} <b>{file.path}</b> {tx("configsUi.panels.from")} {relative(draft.at)}.
          </>
        ) : (
          <>{tx("configsUi.panels.unsavedChangesToAFile")}</>
        )}
      </span>
      {file && (
        <button className="btn" onClick={() => onResume(file)}>
          {tx("configsUi.panels.continueEditing")}
        </button>
      )}
      <button className="btn btn-ghost" onClick={onDiscard}>
        {tx("configsUi.panels.discard")}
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
              <span className="muted small">{tx("configsUi.panels.language")}</span>
              <select value={draft.lang} onChange={(e) => onDraft({ lang: e.target.value })}>
                {LANGUAGES.map(([code]) => (
                  <option key={code} value={code}>
                    {code ? languageName(code) : tx("configsUi.panels.automaticV", { v: languageName(languageOf(file.path, body, "")) })}
                  </option>
                ))}
              </select>
            </label>
            <span className={`save-state${dirty ? " save-dirty" : ""}`}>{dirty ? tx("configsUi.panels.notSaved") : tx("configsUi.panels.saved")}</span>
            <button className="btn btn-primary" onClick={() => onSave()} disabled={busy || !dirty}>
              {tx("configsUi.panels.save")}
            </button>
            <button className="btn" onClick={onClose}>
              {dirty ? tx("configsUi.panels.cancel") : tx("configsUi.panels.close")}
            </button>
          </div>
        ) : (
          <div className="configs-actions">
            <button className="btn btn-primary" onClick={onEdit}>
              {tx("configsUi.panels.edit")}
            </button>
            <button className="btn" onClick={onCopy}>
              {tx("configsUi.panels.copy")}
            </button>
            <button className="btn" onClick={onDownload}>
              {tx("configsUi.panels.download")}
            </button>
            <button className="btn" onClick={onVersions}>
              {tx("configsUi.panels.versions")}
            </button>
            <div className="menu-wrap">
              <button className="btn btn-ghost" onClick={() => onMenu(!menuOpen)} aria-label={tx("configsUi.panels.moreActionsForThisFile")} aria-expanded={menuOpen}>
                ⋯
              </button>
              {menuOpen && (
                <div className="menu menu-right" onKeyDown={(e) => e.key === "Escape" && onMenu(false)}>
                  {onCompare && (
                    <button className="menu-item" onClick={onCompare}>
                      {tx("configsUi.panels.compareWithAnotherFile")}
                    </button>
                  )}
                  {onFromTemplate && isTemplate(file.path) && (
                    <button className="menu-item" onClick={onFromTemplate}>
                      {tx("configsUi.panels.newFileFromThisTemplate")}
                    </button>
                  )}
                  <button className="menu-item" onClick={onMove}>
                    {tx("configsUi.panels.renameOrMove")}
                  </button>
                  <button className="menu-item" onClick={onDuplicate}>
                    {tx("configsUi.panels.makeACopy")}
                  </button>
                  <button className="menu-item btn-danger-text" onClick={onTrash}>
                    {tx("configsUi.panels.toTheTrash")}
                  </button>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
      <p className="muted small configs-meta">
        {languageName(lang)} · {lines} {lines === 1 ? tx("configsUi.panels.line") : tx("configsUi.panels.lines")} · {sizeLabel(bytes)} · {tx("configsUi.panels.versionN", { n: file.revision })} {tx("configsUi.panels.saved2")}{" "}
        <span title={formatDate(file.updated_at)}>{relative(file.updated_at)}</span>
        {file.deleted_at && <> {tx("configsUi.panels.inTheTrashSince")} {relative(file.deleted_at)}</>}
      </p>
      {conflict && draft && (
        <div className="warn-box small configs-conflict" role="alert">
          <p>
            {tx("configsUi.panels.thisFileWasSavedElsewhere")} {conflict.revision}, {relative(conflict.updated_at)}{tx("configsUi.panels.yourChangesAreStillIn")}
          </p>
          <div className="row">
            <button className="btn" onClick={() => onShowConflict(conflict)}>
              {tx("configsUi.panels.viewDifference")}
            </button>
            <button className="btn" onClick={() => onSave(true)}>
              {tx("configsUi.panels.saveMyVersionAnyway")}
            </button>
            <button className="btn btn-ghost" onClick={() => onDropMine(conflict)}>
              {tx("configsUi.panels.discardMyChanges")}
            </button>
          </div>
          <p className="muted">{tx("configsUi.panels.evenIfYouSaveYour")}</p>
        </div>
      )}
      {draft ? (
        <>
          <CodeEditor value={draft.body} lang={lang} onChange={(v) => onDraft({ body: v })} onSave={() => onSave()} label={tx("configsUi.panels.contentsOfName", { name })} />
          <p className="muted small configs-hint">
            {tx("configsUi.panels.tabIndentsShiftTabBack")}
          </p>
        </>
      ) : (
        <CodeView body={file.body} lang={lang} line={line} onLine={onLine} label={tx("configsUi.panels.contentsOfName", { name })} />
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
  if (!node) return <Empty>{tx("configsUi.panels.thisFolderDoesnTExist")}</Empty>;
  return (
    <div className="configs-folder">
      {path && <Crumbs path={dirName(path)} onFolder={onFolder} />}
      <div className="configs-title-row">
        <h1 className="configs-title">{path ? baseName(path) : tx("configsUi.panels.allConfigs")}</h1>
        <div className="configs-actions">
          {path && (
            <>
              <button className="btn" onClick={onNewFile}>
                {tx("configsUi.panels.fileHere")}
              </button>
              <button className="btn" onClick={onNewFolder}>
                + {tx("configsUi.panels.subfolder")}
              </button>
              <button className="btn" onClick={onMove}>
                {tx("configsUi.panels.renameOrMove")}
              </button>
            </>
          )}
          {!empty && (
            <button className="btn" onClick={onExport}>
              {path ? tx("configsUi.panels.exportFolderZip") : tx("configsUi.panels.exportEverythingZip")}
            </button>
          )}
          {path && (
            <button className="btn btn-ghost btn-danger-text" onClick={onTrash}>
              {tx("configsUi.panels.folderToTheTrash")}
            </button>
          )}
        </div>
      </div>
      {empty && !path ? (
        <div className="configs-welcome">
          <p>
            {tx("configsUi.panels.keepYourConfigsScriptsTxt")} <code>nginx/sites/vaultx.conf</code>, <code>docker/compose.yml</code>,{" "}
            <code>scripts/backup.sh</code>{tx("configsUi.panels.everythingIsEncryptedInYour")}
          </p>
          <p>{tx("configsUi.panels.everyTimeYouSaveA")}</p>
          <div className="row">
            <button className="btn btn-primary" onClick={onNewFile}>
              {tx("configsUi.panels.createFirstFile")}
            </button>
            <label className="btn">
              {tx("configsUi.panels.importFolder")}
              <input
                type="file"
                multiple
                hidden
                ref={(el) => el?.setAttribute("webkitdirectory", "")}
                onChange={(e) => e.target.files && onImport(readInput(e.target.files))}
              />
            </label>
            <label className="btn">
              {tx("configsUi.panels.importZip")}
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
        <Empty>{tx("configsUi.panels.thisFolderIsEmpty")}</Empty>
      ) : (
        <table className="configs-table">
          <thead>
            <tr>
              <th>{tx("configsUi.panels.name")}</th>
              <th>{tx("configsUi.panels.language")}</th>
              <th className="right">{tx("configsUi.panels.size")}</th>
              <th>{tx("configsUi.panels.modified")}</th>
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
                <td className="muted">{tx("configsUi.panels.folder")}</td>
                <td className="right muted">
                  {countFiles(f)} {countFiles(f) === 1 ? tx("configsUi.panels.file") : tx("configsUi.panels.files")}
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
        <h1 className="configs-title">{tx("configsUi.panels.trash")}</h1>
        {trashed.length > 0 && (
          <div className="configs-actions">
            <button className="btn btn-danger" onClick={() => onRemove(trashed)}>
              {tx("configsUi.panels.emptyTrash")}
            </button>
          </div>
        )}
      </div>
      {!trashed.length ? (
        <Empty>{tx("configsUi.panels.theTrashIsEmpty")}</Empty>
      ) : (
        <table>
          <thead>
            <tr>
              <th>{tx("configsUi.panels.path")}</th>
              <th>{tx("configsUi.panels.deleted")}</th>
              <th>
                <span className="sr-only">{tx("configsUi.panels.actions")}</span>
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
                    {tx("configsUi.panels.deletePermanently")}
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
            <span>{tx("configsUi.panels.startWith")}</span>
            <select value={template} onChange={(e) => pickTemplate(e.target.value)}>
              <option value="">{tx("configsUi.panels.anEmptyFile")}</option>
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
            <legend>{tx("configsUi.panels.fields")}</legend>
            <label className="check">
              <input type="checkbox" checked={fill} onChange={(e) => setFill(e.target.checked)} />
              {fields.length === 1 ? tx("configsUi.panels.fillInTheField") : tx("configsUi.panels.fillInTheFieldscountFields", { fieldsCount: fields.length })}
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
                ? tx("configsUi.panels.anEmptyFieldLeaves") + fields[0].name + tx("configsUi.panels.asItIs")
                : tx("configsUi.panels.theTemplateGoesIntoThe")}
            </small>
          </fieldset>
        )}
        <p className="muted small">{tx("configsUi.panels.youSeparateFoldersWithFor")}</p>
        <ErrorBox error={error} />
        <div className="form-actions">
          <button type="button" className="btn" onClick={onClose}>
            {tx("configsUi.panels.cancel")}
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
  const newerName = newer === entries[0] ? tx("configsUi.panels.now") : tx("configsUi.panels.versionN", { n: newer?.revision ?? "" });
  const lang = cur ? languageOf(cur.doc.path, cur.doc.body, cur.doc.lang) : "";
  return (
    <Modal title={tx("configsUi.panels.versionsOfV", { v: baseName(file.path) })} open wide onClose={onClose}>
      <ErrorBox error={error} />
      {!versions ? (
        <Loading />
      ) : (
        <div className="history configs-history">
          <ul className="history-list" aria-label={tx("configsUi.panels.versions")}>
            {entries.map((v, i) => (
              <li key={v.revision}>
                <button className={i === selected ? "active" : undefined} onClick={() => setSelected(i)} aria-current={i === selected ? "true" : undefined}>
                  <span>{i === 0 ? tx("configsUi.panels.currentVersion") : formatDate(v.saved_at)}</span>
                  <span className="muted small">
                    {tx("configsUi.panels.versionN", { n: v.revision })}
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
                {tx("configsUi.panels.noEarlierVersionsYetEvery")}
              </p>
            )}
            {cur && (
              <>
                <div className="seg" role="group" aria-label={tx("configsUi.panels.view")}>
                  <button className={compare === "changes" ? "active" : undefined} aria-pressed={compare === "changes"} onClick={() => setCompare("changes")}>
                    {tx("configsUi.panels.changesInThisVersion")}
                  </button>
                  {selected > 0 && (
                    <button className={compare === "now" ? "active" : undefined} aria-pressed={compare === "now"} onClick={() => setCompare("now")}>
                      {tx("configsUi.panels.differenceWithNow")}
                    </button>
                  )}
                  {entries.length > 2 && (
                    <button className={compare === "other" ? "active" : undefined} aria-pressed={compare === "other"} onClick={() => setCompare("other")}>
                      {tx("configsUi.panels.compareWith")}
                    </button>
                  )}
                  <button className={compare === "text" ? "active" : undefined} aria-pressed={compare === "text"} onClick={() => setCompare("text")}>
                    {tx("configsUi.panels.fullText")}
                  </button>
                </div>
                {compare === "text" ? (
                  <CodeView body={cur.doc.body} lang={lang} label={tx("configsUi.panels.versionCap", { n: cur.revision })} />
                ) : compare === "other" && entries.length > 2 && older && newer ? (
                  <>
                    <label className="configs-lang">
                      <span className="muted small">{tx("configsUi.panels.compareVersion")} {cur.revision} {tx("configsUi.panels.with")}</span>
                      <select value={otherEntry?.revision} onChange={(e) => setOther(Number(e.target.value))}>
                        {entries.map((v, i) =>
                          v === cur ? null : (
                            <option key={v.revision} value={v.revision}>
                              {i === 0 ? tx("configsUi.panels.theCurrentVersionVersionRevision", { revision: v.revision }) : `${tx("configsUi.panels.versionN", { n: v.revision })} · ${formatDate(v.saved_at)}`}
                            </option>
                          ),
                        )}
                      </select>
                    </label>
                    <p className="muted small">
                      {tx("configsUi.panels.redIsOnlyInVersion")} {older.revision}{tx("configsUi.panels.greenOnlyIn")} {newer === entries[0] ? tx("configsUi.panels.theCurrentVersion") : tx("configsUi.panels.versionN", { n: newer.revision })}.
                      {older.doc.path !== newer.doc.path ? tx("configsUi.panels.thePathChangedFromPath", { path: older.doc.path, path2: newer.doc.path }) : ""}
                    </p>
                    <DiffView
                      before={older.doc.body}
                      after={newer.doc.body}
                      label={tx("configsUi.panels.differenceBetweenVersionRevisionAnd", { revision: older.revision, newerName })}
                    />
                  </>
                ) : compare === "now" && selected > 0 ? (
                  <>
                    <p className="muted small">{tx("configsUi.panels.redIsOnlyInVersion")} {cur.revision}{tx("configsUi.panels.greenOnlyInTheCurrent")}</p>
                    <DiffView before={cur.doc.body} after={file.body} label={tx("configsUi.panels.differenceBetweenVersionRevisionAnd2", { revision: cur.revision })} />
                  </>
                ) : prev ? (
                  <>
                    <p className="muted small">
                      {tx("configsUi.panels.whatChangedComparedToVersion")} {prev.revision}
                      {prev.doc.path !== cur.doc.path ? tx("configsUi.panels.pathWasPath", { path: prev.doc.path }) : ""}.
                    </p>
                    <DiffView before={prev.doc.body} after={cur.doc.body} label={tx("configsUi.panels.changesInVersionRevision", { revision: cur.revision })} />
                  </>
                ) : (
                  <p className="muted small">{tx("configsUi.panels.thisIsTheOldestSaved")}</p>
                )}
                <div className="form-actions">
                  <button className="btn" onClick={() => onCopy(cur.doc.body)}>
                    {tx("configsUi.panels.copyText")}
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
                      {tx("configsUi.panels.restoreThisVersion")}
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
          hint: [dirName(file.path), r ? tx("configsUi.panels.recentlyOpened") : ""].filter(Boolean).join(" · ") || undefined,
        })),
    [files, recent, currentId, compare],
  );
  return (
    <QuickPicker
      title={compare ? tx("configsUi.panels.compareWith2") : tx("configsUi.panels.openFile")}
      open={open}
      inputLabel={tx("configsUi.panels.searchFileByNameOr")}
      listLabel={tx("configsUi.panels.files2")}
      placeholder={compare ? tx("configsUi.panels.typeANameOrPath") : tx("configsUi.panels.typeANameOrPath2")}
      options={options}
      empty={(q) =>
        q.trim()
          ? tx("configsUi.panels.noFileFound")
          : files.some((f) => f.kind === "file" && !f.deleted_at)
            ? tx("configsUi.panels.noOtherFiles")
            : tx("configsUi.panels.noFilesYet")
      }
      footer={
        compare
          ? tx("configsUi.panels.chooseTheFileToPut")
          : tx("configsUi.panels.shortcutCtrlOOnMac")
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
    <Modal title={tx("configsUi.panels.compareVAndV2", { v: baseName(first.path), v2: baseName(second.path) })} open wide onClose={onClose}>
      <p className="muted small">
        {tx("configsUi.panels.redIsOnlyIn")} <span className="mono">{a.path}</span>{tx("configsUi.panels.greenOnlyIn")} <span className="mono">{b.path}</span>.
      </p>
      <DiffView before={a.body} after={b.body} label={tx("configsUi.panels.differenceBetweenPathAndPath2", { path: a.path, path2: b.path })} />
      <div className="form-actions">
        <button className="btn" onClick={() => setSwapped((x) => !x)}>
          {tx("configsUi.panels.swap")}
        </button>
        <button className="btn" onClick={() => onOpen(second.id)}>
          {baseName(second.path)} {tx("configsUi.panels.open")}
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
            {lineCount(file.body)} → {lineCount(body)} {tx("configsUi.panels.lines")}
          </span>
        </summary>
        {open && <DiffView before={file.body} after={body} label={tx("configsUi.panels.differenceInPath", { path: file.path })} />}
      </details>
    </li>
  );
}

export function ImportDialog({ plan, target, onRun, onClose }: { plan: ImportPlan; target: string; onRun: () => Promise<void>; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const work = plan.create.length + plan.update.length;
  return (
    <Modal title={tx("configsUi.panels.import")} open wide={plan.update.length > 0} onClose={onClose}>
      <p>
        {tx("configsUi.panels.to")} <b>{target || tx("configsUi.panels.allConfigs")}</b>:
      </p>
      <ul className="configs-plan">
        {plan.create.length > 0 && (
          <li>
            <b>{plan.create.length}</b> {plan.create.length === 1 ? tx("configsUi.panels.newFile") : tx("configsUi.panels.newFiles")}
          </li>
        )}
        {plan.update.length > 0 && (
          <li>
            <b>{plan.update.length}</b> {plan.update.length === 1 ? tx("configsUi.panels.existingFile") : tx("configsUi.panels.existingFiles")} {tx("configsUi.panels.withDifferentContents")}{" "}
            {plan.update.length === 1 ? tx("configsUi.panels.is") : tx("configsUi.panels.are")} {tx("configsUi.panels.updatedThePreviousVersionIs")}
          </li>
        )}
        {plan.same > 0 && <li>{plan.same} {tx("configsUi.panels.unchanged")}</li>}
        {plan.ignored > 0 && <li className="muted">{plan.ignored} {tx("configsUi.panels.fromGitNodeModulesOr")}</li>}
      </ul>
      {plan.update.length > 0 && (
        // Backlog 140: wat er per bestand verandert, voor je op Importeren klikt.
        <details className="configs-import-diff">
          <summary>{tx("configsUi.panels.viewDifferencePerFile")}</summary>
          <ul className="configs-diff-list">
            {plan.update.slice(0, DIFF_LIST_MAX).map((u) => (
              <ImportDiff key={u.file.id} file={u.file} body={u.body} />
            ))}
          </ul>
          {plan.update.length > DIFF_LIST_MAX && (
            <p className="muted small">{tx("configsUi.panels.and")} {plan.update.length - DIFF_LIST_MAX} {tx("configsUi.panels.otherFiles")}</p>
          )}
        </details>
      )}
      {plan.skipped.length > 0 && (
        <details>
          <summary>{plan.skipped.length} {tx("configsUi.panels.notImported")}</summary>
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
          {tx("configsUi.panels.cancel")}
        </button>
        <button
          className="btn btn-primary"
          disabled={busy || !work}
          onClick={() => {
            setBusy(true);
            onRun().then(onClose, (e) => (setError(e), setBusy(false)));
          }}
        >
          {busy ? tx("configsUi.panels.importing") : work ? tx("configsUi.panels.importWork", { work }) : tx("configsUi.panels.nothingToImport")}
        </button>
      </div>
    </Modal>
  );
}
