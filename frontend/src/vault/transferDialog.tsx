// Webkluis: exporteren met bijlagen en importeren (backlog 207, plugin kluis-export), ook uit een CSV
// van je browser of een andere wachtwoordmanager (backlog 256). Dit venster laadt apart (import()),
// zodat fflate en de importlogica niet in de eerste download van Mijn kluis zitten.

import { useMemo, useState, type FormEvent } from "react";
import { api } from "../api/client";
import { ErrorBox, Modal } from "../components/ui";
import { formatNumber } from "../format";
import { useT, type Vars } from "../i18n";
import { fetchAttachment, uploadAttachment } from "./attachmentFiles";
import type { UserKey } from "./crypto";
import {
  BROWSER_FORMATS,
  CSV_LABELS,
  FOLDER_NAMES,
  decodeCsv,
  duplicateEntries,
  readCsv,
  withoutDuplicates,
  type CsvFormat,
} from "./csvImport";
import { download } from "./exportKit";
import type { FolderView, ItemView, RawCipher } from "./items";
import {
  attachmentStats,
  buildExport,
  exportableItems,
  openImport,
  planImport,
  readImportFile,
  runImport,
  type ExportFormat,
  type ExportResult,
  type ImportFile,
  type ImportPlan,
  type ImportReport,
} from "./transfer";
import { useWebVault } from "./webSession";

const today = () => new Date().toISOString().slice(0, 10);

function sizeText(bytes: number): string {
  if (bytes < 1024 * 1024) return `${formatNumber(Math.max(1, Math.round(bytes / 1024)))} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${formatNumber(Math.round(bytes / 1024 / 102.4) / 10)} MB`;
  return `${formatNumber(Math.round(bytes / 1024 / 1024 / 102.4) / 10)} GB`;
}

type Translate = (key: string, vars?: Vars) => string;

/** "3 items", "1 bijlage": het getal in de notatie van de taal, het woord in enkel- of meervoud. */
const counted = (t: Translate, what: "items" | "attachments" | "folders" | "newFolders", n: number) =>
  t(`transfer.n.${what}`, { count: n, n: formatNumber(n) });

interface Progress {
  done: number;
  total: number;
}

function ProgressView({ label, p }: { label: string; p: Progress | null }) {
  const t = useT();
  if (!p) return null;
  return (
    <div className="info-box small" role="status">
      <div>{t("transfer.progress", { label, done: formatNumber(p.done), total: formatNumber(p.total) })}</div>
      <progress value={p.done} max={p.total || 1} aria-label={t("transfer.progressLabel")} style={{ width: "100%" }} />
    </div>
  );
}

export default function TransferDialog({
  mode,
  items,
  folders,
  userKey,
  onClose,
  onImported,
}: {
  mode: "export" | "import";
  items: ItemView[];
  folders: FolderView[];
  userKey: UserKey;
  onClose: () => void;
  onImported: () => void;
}) {
  const t = useT();
  return mode === "export" ? (
    <Modal title={t("transfer.exportTitle")} open onClose={onClose}>
      <ExportForm items={items} folders={folders} userKey={userKey} onClose={onClose} />
    </Modal>
  ) : (
    <Modal title={t("transfer.importTitle")} open onClose={onClose}>
      <ImportForm items={items} folders={folders} userKey={userKey} onClose={onClose} onImported={onImported} />
    </Modal>
  );
}

function ExportForm({
  items,
  folders,
  userKey,
  onClose,
}: {
  items: ItemView[];
  folders: FolderView[];
  userKey: UserKey;
  onClose: () => void;
}) {
  const t = useT();
  const vault = useWebVault();
  const live = useMemo(() => exportableItems(items), [items]);
  const stats = useMemo(() => attachmentStats(live), [live]);
  const [format, setFormat] = useState<ExportFormat>("zip");
  const [protect, setProtect] = useState(true);
  const [master, setMaster] = useState("");
  const [pw, setPw] = useState("");
  const [pw2, setPw2] = useState("");
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<ExportResult | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (protect && pw !== pw2) return setError(new Error(t("transfer.export.mismatch")));
    if (protect && pw === master) return setError(new Error(t("transfer.export.notMaster")));
    setBusy(true);
    try {
      if (!(await vault.verifyMasterPassword(master))) throw new Error(t("transfer.export.wrongMaster"));
      const res = await buildExport(items, folders, {
        format,
        password: protect ? pw : "",
        today: today(),
        fetchFile: (item, att) => fetchAttachment(vault, item, att, userKey),
        onProgress: (done, total) => {
          vault.touch();
          setProgress({ done, total });
        },
      });
      download(res.fileName, res.data, res.type);
      // Auditlog en ntfy (backlog 136): enkel aantallen en of het versleuteld is.
      api
        .post("/api/v1/me/vault/report", { format, items: res.items, attachments: res.attachments, encrypted: res.encrypted })
        .catch(() => undefined);
      setResult(res);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
      setProgress(null);
      setMaster("");
    }
  };

  if (result)
    return (
      <div className="form">
        <p>
          {t(format === "zip" ? "transfer.export.doneWithFiles" : "transfer.export.done", {
            items: counted(t, "items", result.items),
            attachments: counted(t, "attachments", result.attachments),
          })}{" "}
          <code>{result.fileName}</code>
          {result.encrypted ? t("transfer.export.encrypted") : t("transfer.export.notEncrypted")}
        </p>
        {result.failed.length > 0 && (
          <div className="warn-box">
            {t("transfer.export.failed")}
            <ul className="warnings">
              {result.failed.map((f, i) => (
                <li key={i}>
                  {f.item}: {f.file} ({f.reason})
                </li>
              ))}
            </ul>
          </div>
        )}
        <p className="small muted">
          {result.encrypted ? t("transfer.export.keepApart") : t("transfer.export.readable")}
        </p>
        <div className="form-actions row">
          <button className="btn btn-primary" onClick={onClose}>
            {t("common.close")}
          </button>
        </div>
      </div>
    );

  return (
    <form className="form" onSubmit={(e) => void submit(e)}>
      <p className="small muted">{t("transfer.export.intro", { n: formatNumber(live.length) })}</p>
      <fieldset className="stack">
        <legend>{t("transfer.export.format")}</legend>
        <label className="check">
          <input type="radio" name="export-format" checked={format === "zip"} onChange={() => setFormat("zip")} />{" "}
          {t("transfer.export.zip", {
            attachments: counted(t, "attachments", stats.count),
            size: stats.bytes > 0 ? `, ${sizeText(stats.bytes)}` : "",
          })}
        </label>
        <label className="check">
          <input type="radio" name="export-format" checked={format === "json"} onChange={() => setFormat("json")} />{" "}
          {t("transfer.export.json")}
        </label>
      </fieldset>
      <label className="check">
        <input type="checkbox" checked={protect} onChange={(e) => setProtect(e.target.checked)} /> {t("transfer.export.protect")}
      </label>
      {protect ? (
        <>
          <label>
            {t("transfer.export.password")}
            <input type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} required />
          </label>
          <label>
            {t("transfer.export.again")}
            <input type="password" autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} required />
          </label>
        </>
      ) : (
        <div className="warn-box" role="note">
          {t("transfer.export.plainWarning")}
        </div>
      )}
      <label>
        {t("transfer.export.master")}
        <input type="password" autoComplete="current-password" value={master} onChange={(e) => setMaster(e.target.value)} required />
      </label>
      <ProgressView label={t("transfer.export.fetching")} p={progress} />
      <ErrorBox error={error} />
      <div className="form-actions row">
        <button type="button" className="btn" onClick={onClose}>
          {t("common.cancel")}
        </button>
        <button className="btn btn-primary" disabled={busy || !master || (protect && !pw)}>
          {busy ? t("common.busy") : t("transfer.export.submit")}
        </button>
      </div>
    </form>
  );
}

/** Een CSV (backlog 256): de tekst en wat VaultX erin herkende. */
interface CsvChoice {
  text: string;
  format: CsvFormat;
}

function ImportForm({
  items,
  folders,
  userKey,
  onClose,
  onImported,
}: {
  items: ItemView[];
  folders: FolderView[];
  userKey: UserKey;
  onClose: () => void;
  onImported: () => void;
}) {
  const t = useT();
  const vault = useWebVault();
  const [file, setFile] = useState<ImportFile | null>(null);
  const [pw, setPw] = useState("");
  const [jsonPlan, setPlan] = useState<ImportPlan | null>(null);
  const [csv, setCsv] = useState<CsvChoice | null>(null);
  // Een CSV van een browser heeft geen mappen: standaard alles samen in één map, om na te kijken.
  const [ownFolder, setOwnFolder] = useState(false);
  const [skipDupes, setSkipDupes] = useState(false);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [report, setReport] = useState<ImportReport | null>(null);

  const csvRead = useMemo(
    () => (csv ? readCsv(csv.text, ownFolder ? FOLDER_NAMES[csv.format] : "") : null),
    [csv, ownFolder],
  );
  const fullPlan = useMemo(() => (csvRead ? planImport(csvRead.json, null) : jsonPlan), [csvRead, jsonPlan]);
  const dupes = useMemo(() => (fullPlan ? duplicateEntries(fullPlan, items) : new Set<number>()), [fullPlan, items]);
  const plan = fullPlan && skipDupes && dupes.size ? withoutDuplicates(fullPlan, dupes) : fullPlan;

  const choose = async (f: File | undefined) => {
    setError(null);
    setFile(null);
    setPlan(null);
    setCsv(null);
    setPw("");
    if (!f) return;
    setBusy(true);
    try {
      const bytes = new Uint8Array(await f.arrayBuffer());
      if (/\.csv$/i.test(f.name) || f.type === "text/csv") {
        const text = decodeCsv(bytes);
        const { format } = readCsv(text);
        setOwnFolder(BROWSER_FORMATS.has(format));
        setSkipDupes(true);
        setCsv({ text, format });
        return;
      }
      setSkipDupes(false);
      const read = readImportFile(bytes);
      if (read.kind === "account") await openImport(read, "");
      setFile(read);
      if (read.kind === "plain") setPlan(planImport(read.json, read.files));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  const unlock = async (e: FormEvent) => {
    e.preventDefault();
    if (!file) return;
    setError(null);
    setBusy(true);
    try {
      setPlan(planImport(await openImport(file, pw), file.files));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  const start = async () => {
    if (!plan || (!file && !csv)) return;
    setError(null);
    setBusy(true);
    try {
      setReport(
        await runImport(plan, {
          api: {
            createFolder: async (name) => (await vault.request<{ id: string }>("POST", "/api/folders", { name })).id,
            importItems: async (body) => {
              await vault.request("POST", "/api/ciphers/import", body);
            },
            createItem: (body) => vault.request<RawCipher>("POST", "/api/ciphers", body),
            uploadFile: (item, fileName, data) => uploadAttachment(vault, item, userKey, fileName, data),
          },
          userKey,
          existingFolders: folders,
          files: file?.files ?? null,
          today: today(),
          onProgress: (done, total) => {
            vault.touch();
            setProgress({ done, total });
          },
        }),
      );
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
      setProgress(null);
      // Ook na een fout: wat al binnen is, moet in de lijst staan.
      onImported();
    }
  };

  if (report)
    return (
      <div className="form">
        <p>
          {t(report.folders > 0 ? "transfer.import.doneWithFolders" : "transfer.import.done", {
            items: counted(t, "items", report.items),
            folders: counted(t, "newFolders", report.folders),
            attachments: counted(t, "attachments", report.attachments),
          })}
        </p>
        {csv && (
          <div className="warn-box" role="note">
            {t("transfer.import.deleteCsv")}
            {BROWSER_FORMATS.has(csv.format) && ` ${t("transfer.import.browserCleanup")}`}
          </div>
        )}
        {report.failed.length > 0 && (
          <div className="warn-box">
            {t("transfer.import.failed")}
            <ul className="warnings">
              {report.failed.map((f, i) => (
                <li key={i}>
                  {f.name} ({f.reason})
                </li>
              ))}
            </ul>
          </div>
        )}
        <div className="form-actions row">
          <button className="btn btn-primary" onClick={onClose}>
            {t("common.close")}
          </button>
        </div>
      </div>
    );

  const files = plan ? plan.entries.reduce((n, e) => n + e.files.length, 0) : 0;
  const many = (key: string, n: number, vars: Vars = {}) => t(key, { ...vars, count: n, n: formatNumber(n) });
  const notes = plan
    ? [
        plan.uncertain.length > 0 && t("transfer.import.uncertain", { names: plan.uncertain.join(", ") }),
        plan.orphans.length > 0 && many("transfer.import.orphans", plan.orphans.length, { note: t("transfer.orphanNote.title") }),
        plan.skipped > 0 && many("transfer.import.unknownKind", plan.skipped),
        plan.missing > 0 && many("transfer.import.missing", plan.missing),
        csvRead !== null && csvRead.skipped > 0 && many("transfer.import.emptyRows", csvRead.skipped),
      ].filter((n): n is string => Boolean(n))
    : [];
  return (
    <div className="form">
      <p className="small muted">
        {t("transfer.import.introExport")} <code>.json</code> {t("transfer.import.introJson")} <code>.zip</code>{" "}
        {t("transfer.import.introZip")} <code>.csv</code> {t("transfer.import.introCsv")}
      </p>
      <label>
        {t("transfer.import.file")}
        <input
          type="file"
          accept=".json,.zip,.csv,application/json,application/zip,text/csv"
          disabled={busy}
          onChange={(e) => void choose(e.target.files?.[0])}
        />
      </label>
      {file?.kind === "password" && !plan && (
        <form className="form" onSubmit={(e) => void unlock(e)}>
          <label>
            {t("transfer.import.password")}
            <input type="password" autoComplete="off" autoFocus value={pw} onChange={(e) => setPw(e.target.value)} required />
          </label>
          <div className="form-actions row">
            <button className="btn" disabled={busy || !pw}>
              {busy ? t("transfer.import.opening") : t("transfer.import.open")}
            </button>
          </div>
        </form>
      )}
      {plan && fullPlan && (
        <div className="info-box small" role="status">
          {csv && <div>{t("transfer.import.csvFrom", { source: CSV_LABELS[csv.format] })}</div>}
          <div>
            {t(csv ? "transfer.import.contents" : "transfer.import.contentsWithFiles", {
              items: counted(t, "items", fullPlan.entries.length),
              folders: counted(t, "folders", fullPlan.folders.length),
              attachments: counted(t, "attachments", files + plan.orphans.length),
            })}
            {plan !== fullPlan && ` ${t("transfer.import.added", { items: counted(t, "items", plan.entries.length) })}`}
          </div>
          {notes.length > 0 && (
            <ul className="warnings">
              {notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {fullPlan && dupes.size > 0 && (
        <label className="check">
          <input type="checkbox" checked={skipDupes} disabled={busy} onChange={(e) => setSkipDupes(e.target.checked)} />{" "}
          {many("transfer.import.duplicates", dupes.size)}
        </label>
      )}
      {csv && (
        <label className="check">
          <input type="checkbox" checked={ownFolder} disabled={busy} onChange={(e) => setOwnFolder(e.target.checked)} />{" "}
          {t("transfer.import.ownFolder", { folder: FOLDER_NAMES[csv.format] })}
        </label>
      )}
      <ProgressView label={t("transfer.import.importing")} p={progress} />
      <ErrorBox error={error} />
      <div className="form-actions row">
        <button type="button" className="btn" onClick={onClose}>
          {t("common.cancel")}
        </button>
        <button className="btn btn-primary" disabled={busy || !plan || !plan.entries.length} onClick={() => void start()}>
          {busy && progress ? t("common.busy") : t("transfer.import.submit")}
        </button>
      </div>
    </div>
  );
}
