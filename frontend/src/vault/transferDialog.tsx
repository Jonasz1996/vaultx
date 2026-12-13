// Webkluis: exporteren met bijlagen en importeren (backlog 207, plugin kluis-export), ook uit een CSV
// van je browser of een andere wachtwoordmanager (backlog 256). Dit venster laadt apart (import()),
// zodat fflate en de importlogica niet in de eerste download van Mijn kluis zitten.

import { useMemo, useState, type FormEvent } from "react";
import { api } from "../api/client";
import { ErrorBox, Modal } from "../components/ui";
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
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  if (bytes < 1024 * 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB`;
  return `${(bytes / 1024 / 1024 / 1024).toFixed(1).replace(".", ",")} GB`;
}

const plural = (n: number, one: string, many: string) => `${n.toLocaleString("nl-BE")} ${n === 1 ? one : many}`;

interface Progress {
  done: number;
  total: number;
}

function ProgressView({ label, p }: { label: string; p: Progress | null }) {
  if (!p) return null;
  return (
    <div className="info-box small" role="status">
      <div>
        {label} {p.done.toLocaleString("nl-BE")} van {p.total.toLocaleString("nl-BE")}…
      </div>
      <progress value={p.done} max={p.total || 1} aria-label="Voortgang" style={{ width: "100%" }} />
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
  return mode === "export" ? (
    <Modal title="Kluis exporteren" open onClose={onClose}>
      <ExportForm items={items} folders={folders} userKey={userKey} onClose={onClose} />
    </Modal>
  ) : (
    <Modal title="Importeren in je kluis" open onClose={onClose}>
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
    if (protect && pw !== pw2) return setError(new Error("De twee exportwachtwoorden verschillen."));
    if (protect && pw === master) return setError(new Error("Kies voor de export een ander wachtwoord dan je master password."));
    setBusy(true);
    try {
      if (!(await vault.verifyMasterPassword(master))) throw new Error("Verkeerd master password.");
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
          Klaar: {plural(result.items, "item", "items")}
          {format === "zip" && <> en {plural(result.attachments, "bijlage", "bijlagen")}</>} in <code>{result.fileName}</code>
          {result.encrypted ? ", versleuteld met je exportwachtwoord." : ", niet versleuteld."}
        </p>
        {result.failed.length > 0 && (
          <div className="warn-box">
            Niet gelukt, dus niet in de export:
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
          {result.encrypted
            ? "Bewaar het wachtwoord apart van het bestand. Importeren kan in VaultX (Importeren…) of als data.json in Bitwarden."
            : "Iedereen die dit bestand heeft, kan al je wachtwoorden lezen. Verwijder het uit je map Downloads zodra je het niet meer nodig hebt."}
        </p>
        <div className="form-actions row">
          <button className="btn btn-primary" onClick={onClose}>
            Sluiten
          </button>
        </div>
      </div>
    );

  return (
    <form className="form" onSubmit={(e) => void submit(e)}>
      <p className="small muted">
        Je persoonlijke items ({live.length.toLocaleString("nl-BE")}, zonder prullenbak en gedeelde kluizen) in het formaat
        van Bitwarden. Alles gebeurt in deze browser; de server ziet niets onversleuteld.
      </p>
      <fieldset className="stack">
        <legend>Formaat</legend>
        <label className="check">
          <input type="radio" name="export-format" checked={format === "zip"} onChange={() => setFormat("zip")} /> .zip met
          bijlagen ({plural(stats.count, "bijlage", "bijlagen")}
          {stats.bytes > 0 && `, ${sizeText(stats.bytes)}`})
        </label>
        <label className="check">
          <input type="radio" name="export-format" checked={format === "json"} onChange={() => setFormat("json")} /> .json,
          enkel de items
        </label>
      </fieldset>
      <label className="check">
        <input type="checkbox" checked={protect} onChange={(e) => setProtect(e.target.checked)} /> Met een wachtwoord
        versleutelen (aangeraden)
      </label>
      {protect ? (
        <>
          <label>
            Wachtwoord voor de export
            <input type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} required />
          </label>
          <label>
            Nog eens
            <input type="password" autoComplete="new-password" value={pw2} onChange={(e) => setPw2(e.target.value)} required />
          </label>
        </>
      ) : (
        <div className="warn-box" role="note">
          Zonder wachtwoord staat alles leesbaar in het bestand: wachtwoorden, notities en bijlagen. Kies dit enkel om
          meteen ergens anders te importeren, en verwijder het bestand daarna.
        </div>
      )}
      <label>
        Master password (ter bevestiging)
        <input type="password" autoComplete="current-password" value={master} onChange={(e) => setMaster(e.target.value)} required />
      </label>
      <ProgressView label="Bijlagen ophalen:" p={progress} />
      <ErrorBox error={error} />
      <div className="form-actions row">
        <button type="button" className="btn" onClick={onClose}>
          Annuleren
        </button>
        <button className="btn btn-primary" disabled={busy || !master || (protect && !pw)}>
          {busy ? "Bezig…" : "Exporteren"}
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
          Klaar: {plural(report.items, "item", "items")}
          {report.folders > 0 && <>, {plural(report.folders, "nieuwe map", "nieuwe mappen")}</>} en{" "}
          {plural(report.attachments, "bijlage", "bijlagen")} geïmporteerd.
        </p>
        {csv && (
          <div className="warn-box" role="note">
            Verwijder het CSV-bestand nu: alle wachtwoorden staan er leesbaar in.
            {BROWSER_FORMATS.has(csv.format) &&
              " Haal ze daarna ook uit je browser weg en zet het opslaan van wachtwoorden daar uit; VaultX Invuller of de Bitwarden-extensie vult voortaan in."}
          </div>
        )}
        {report.failed.length > 0 && (
          <div className="warn-box">
            Niet gelukt:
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
            Sluiten
          </button>
        </div>
      </div>
    );

  const files = plan ? plan.entries.reduce((n, e) => n + e.files.length, 0) : 0;
  const notes = plan
    ? [
        plan.uncertain.length > 0 &&
          `Bijlagen gekozen op naam bij items die even heten; controleer ze na de import: ${plan.uncertain.join(", ")}.`,
        plan.orphans.length > 0 &&
          `${plural(plan.orphans.length, "bijlage hoort", "bijlagen horen")} bij geen item; ze komen samen in de notitie "Bijlagen zonder item".`,
        plan.skipped > 0 &&
          `${plural(plan.skipped, "item van een onbekend soort wordt", "items van een onbekend soort worden")} overgeslagen.`,
        plan.missing > 0 && `${plural(plan.missing, "bijlage staat", "bijlagen staan")} in data.json maar niet in de zip.`,
        csvRead !== null &&
          csvRead.skipped > 0 &&
          `${plural(csvRead.skipped, "regel zonder login of notitie wordt", "regels zonder login of notitie worden")} overgeslagen.`,
      ].filter((n): n is string => Boolean(n))
    : [];
  return (
    <div className="form">
      <p className="small muted">
        Een export van VaultX of Bitwarden: <code>.json</code> (met of zonder wachtwoord) of <code>.zip</code> met
        bijlagen. Of een <code>.csv</code> met wachtwoorden uit Edge, Chrome, Firefox, Safari, Bitwarden, KeePassXC,
        KeePass, 1Password, LastPass of Proton Pass: alles gebeurt in je browser. De items komen erbij in je persoonlijke
        kluis; bestaande items blijven staan.
      </p>
      <label>
        Bestand (.json, .zip of .csv)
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
            Wachtwoord van de export
            <input type="password" autoComplete="off" autoFocus value={pw} onChange={(e) => setPw(e.target.value)} required />
          </label>
          <div className="form-actions row">
            <button className="btn" disabled={busy || !pw}>
              {busy ? "Openen…" : "Openen"}
            </button>
          </div>
        </form>
      )}
      {plan && fullPlan && (
        <div className="info-box small" role="status">
          {csv && <div>CSV van {CSV_LABELS[csv.format]}.</div>}
          <div>
            In dit bestand: {plural(fullPlan.entries.length, "item", "items")},{" "}
            {plural(fullPlan.folders.length, "map", "mappen")}
            {csv ? "" : <> en {plural(files + plan.orphans.length, "bijlage", "bijlagen")}</>}.
            {plan !== fullPlan && <> Er komen {plural(plan.entries.length, "item", "items")} bij.</>}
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
          {plural(dupes.size, "item staat", "items staan")} al in je kluis of twee keer in het bestand (zelfde site,
          gebruikersnaam en wachtwoord): overslaan
        </label>
      )}
      {csv && (
        <label className="check">
          <input type="checkbox" checked={ownFolder} disabled={busy} onChange={(e) => setOwnFolder(e.target.checked)} />{" "}
          Wat geen map heeft, in de map &quot;{FOLDER_NAMES[csv.format]}&quot; zetten
        </label>
      )}
      <ProgressView label="Importeren:" p={progress} />
      <ErrorBox error={error} />
      <div className="form-actions row">
        <button type="button" className="btn" onClick={onClose}>
          Annuleren
        </button>
        <button className="btn btn-primary" disabled={busy || !plan || !plan.entries.length} onClick={() => void start()}>
          {busy && progress ? "Bezig…" : "Importeren"}
        </button>
      </div>
    </div>
  );
}
