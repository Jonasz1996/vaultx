// Notities > ⋯ > Dagnotitie instellen (backlog 229, plugin dagnotitie): de instellingen van de kernplugin
// Daily notes van Obsidian, bewaard in hetzelfde bestand (.obsidian/daily-notes.json, versleuteld zoals elke
// bijlage). Met VaultX Sync en "ook .obsidian synchroniseren" gebruikt Obsidian dezelfde instellingen.

import { type FormEvent, useEffect, useId, useState } from "react";
import { ErrorBox, Modal } from "../components/ui";
import { DEFAULT_FORMAT, type DailySettings, SETTINGS_FILE, dailyTarget } from "./daily";

export type DailySource = "file" | "vaultx" | "broken";

export function DailyDialog({
  open,
  onClose,
  onClosed,
  settings,
  source,
  folders,
  notePaths,
  onSave,
}: {
  open: boolean;
  onClose: () => void;
  /** Na het sluiten: de focus terug naar de knop die het menu opende (het menu-item bestaat dan niet meer). */
  onClosed?: () => void;
  settings: DailySettings;
  source: DailySource;
  folders: string[];
  /** Paden van notities (map/titel) voor de keuzelijst van sjablonen. */
  notePaths: string[];
  onSave: (s: DailySettings) => Promise<void>;
}) {
  const [draft, setDraft] = useState(settings);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const folderList = useId();
  const templateList = useId();
  const formatHelp = useId();

  useEffect(() => {
    if (open) {
      setDraft(settings);
      setError(null);
    }
  }, [open, settings]);

  const preview = dailyTarget(draft, new Date()).path;
  const set = (patch: Partial<DailySettings>) => setDraft((d) => ({ ...d, ...patch }));

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    onSave(draft)
      .then(onClose)
      .catch(setError)
      .finally(() => setBusy(false));
  };

  return (
    <Modal title="Dagnotitie instellen" open={open} onClose={onClose} onClosed={onClosed}>
      <p className="small muted">
        Zoals <em>Daily notes</em> in Obsidian: <strong>Vandaag</strong> opent de notitie van vandaag of maakt ze met het
        sjabloon. VaultX bewaart deze instellingen versleuteld in <code>{SETTINGS_FILE}</code>, het bestand van Obsidian.
        Synchroniseert VaultX Sync ook <code>.obsidian</code>, dan gebruiken Obsidian en VaultX dezelfde instellingen.
      </p>
      {source === "broken" && (
        <div className="warn-box small">
          <p>
            <code>{SETTINGS_FILE}</code> is geen geldige JSON. VaultX gebruikt zijn standaard; opslaan overschrijft het
            bestand.
          </p>
        </div>
      )}
      <form className="stack" onSubmit={submit}>
        <label className="field">
          Map voor nieuwe dagnotities
          <input
            value={draft.folder}
            list={folderList}
            placeholder="(de hoofdmap van de kluis)"
            onChange={(e) => set({ folder: e.target.value })}
          />
          <datalist id={folderList}>
            {folders.map((f) => (
              <option key={f} value={f} />
            ))}
          </datalist>
        </label>
        <label className="field">
          Formaat van de naam
          <input
            value={draft.format}
            placeholder={DEFAULT_FORMAT}
            spellCheck={false}
            aria-describedby={formatHelp}
            onChange={(e) => set({ format: e.target.value })}
          />
        </label>
        <p className="small muted" id={formatHelp}>
          Zoals in Obsidian (moment.js), bv. <code>YYYY-MM-DD</code> of <code>YYYY/MM/YYYY-MM-DD</code> (een / maakt
          submappen). Vandaag: <code>{preview}</code>
        </p>
        <label className="field">
          Taal van dag- en maandnamen
          <select value={draft.locale} onChange={(e) => set({ locale: e.target.value === "nl" ? "nl" : "en" })}>
            <option value="en">Engels (zoals Obsidian standaard)</option>
            <option value="nl">Nederlands (Obsidian in het Nederlands)</option>
          </select>
        </label>
        <label className="field">
          Sjabloon
          <input
            value={draft.template}
            list={templateList}
            placeholder="(geen sjabloon)"
            spellCheck={false}
            onChange={(e) => set({ template: e.target.value })}
          />
          <datalist id={templateList}>
            {notePaths.map((p) => (
              <option key={p} value={p} />
            ))}
          </datalist>
        </label>
        <p className="small muted">
          Pad van een notitie, bv. <code>Sjablonen/Dagnotitie</code>. Het sjabloon kent <code>{"{{date}}"}</code>,{" "}
          <code>{"{{title}}"}</code>, <code>{"{{time}}"}</code>, <code>{"{{date:dddd D MMMM}}"}</code>,{" "}
          <code>{"{{yesterday}}"}</code> en <code>{"{{tomorrow}}"}</code>, zoals Obsidian.
        </p>
        <label className="check">
          <input type="checkbox" checked={draft.autorun} onChange={(e) => set({ autorun: e.target.checked })} /> De
          dagnotitie openen bij het openen van Notities
        </label>
        <ErrorBox error={error} />
        <div className="form-actions">
          <button className="btn btn-primary" disabled={busy}>
            {busy ? "Opslaan…" : "Opslaan"}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            Annuleren
          </button>
        </div>
      </form>
    </Modal>
  );
}
