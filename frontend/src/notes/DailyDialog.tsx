// Notities > ⋯ > Dagnotitie instellen (backlog 229, plugin dagnotitie): de instellingen van de kernplugin
// Daily notes van Obsidian, bewaard in hetzelfde bestand (.obsidian/daily-notes.json, versleuteld zoals elke
// bijlage). Met VaultX Sync en "ook .obsidian synchroniseren" gebruikt Obsidian dezelfde instellingen.

import { type FormEvent, useEffect, useId, useState } from "react";
import { ErrorBox, Modal } from "../components/ui";
import { DEFAULT_FORMAT, type DailySettings, SETTINGS_FILE, dailyTarget } from "./daily";
import { t } from "../i18n";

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
    <Modal title={t("notesUi.dailyDialog.setUpDailyNote")} open={open} onClose={onClose} onClosed={onClosed}>
      <p className="small muted">
        {t("notesUi.dailyDialog.like")} <em>Daily notes</em> in Obsidian: <strong>{t("notesUi.dailyDialog.today")}</strong> {t("notesUi.dailyDialog.opensTodaySNoteOr")} <code>{SETTINGS_FILE}</code>{t("notesUi.dailyDialog.obsidianSFileIfVaultx")} <code>.obsidian</code>{t("notesUi.dailyDialog.obsidianAndVaultxUseThe")}
      </p>
      {source === "broken" && (
        <div className="warn-box small">
          <p>
            <code>{SETTINGS_FILE}</code> {t("notesUi.dailyDialog.isNotValidJsonVaultx")}
          </p>
        </div>
      )}
      <form className="stack" onSubmit={submit}>
        <label className="field">
          {t("notesUi.dailyDialog.folderForNewDailyNotes")}
          <input
            value={draft.folder}
            list={folderList}
            placeholder={t("notesUi.dailyDialog.theRootFolderOfThe")}
            onChange={(e) => set({ folder: e.target.value })}
          />
          <datalist id={folderList}>
            {folders.map((f) => (
              <option key={f} value={f} />
            ))}
          </datalist>
        </label>
        <label className="field">
          {t("notesUi.dailyDialog.formatOfTheName")}
          <input
            value={draft.format}
            placeholder={DEFAULT_FORMAT}
            spellCheck={false}
            aria-describedby={formatHelp}
            onChange={(e) => set({ format: e.target.value })}
          />
        </label>
        <p className="small muted" id={formatHelp}>
          {t("notesUi.dailyDialog.asInObsidianMomentJs")} <code>YYYY-MM-DD</code> of <code>YYYY/MM/YYYY-MM-DD</code> {t("notesUi.dailyDialog.aCreatesSubfoldersToday")} <code>{preview}</code>
        </p>
        <label className="field">
          {t("notesUi.dailyDialog.languageOfDayAndMonth")}
          <select value={draft.locale} onChange={(e) => set({ locale: e.target.value === "nl" ? "nl" : "en" })}>
            <option value="en">{t("notesUi.dailyDialog.englishLikeObsidianByDefault")}</option>
            <option value="nl">{t("notesUi.dailyDialog.dutchObsidianInDutch")}</option>
          </select>
        </label>
        <label className="field">
          {t("notesUi.dailyDialog.template")}
          <input
            value={draft.template}
            list={templateList}
            placeholder={t("notesUi.dailyDialog.noTemplate")}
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
          {t("notesUi.dailyDialog.pathOfANoteE")} <code>{t("notesUi.dailyDialog.templatesDailyNote")}</code>{t("notesUi.dailyDialog.theTemplateKnows")} <code>{"{{date}}"}</code>,{" "}
          <code>{"{{title}}"}</code>, <code>{"{{time}}"}</code>, <code>{"{{date:dddd D MMMM}}"}</code>,{" "}
          <code>{"{{yesterday}}"}</code> en <code>{"{{tomorrow}}"}</code>{t("notesUi.dailyDialog.likeObsidian")}
        </p>
        <label className="check">
          <input type="checkbox" checked={draft.autorun} onChange={(e) => set({ autorun: e.target.checked })} /> {t("notesUi.dailyDialog.openTheDailyNoteWhen")}
        </label>
        <ErrorBox error={error} />
        <div className="form-actions">
          <button className="btn btn-primary" disabled={busy}>
            {busy ? t("notesUi.dailyDialog.saving") : t("notesUi.dailyDialog.save")}
          </button>
          <button type="button" className="btn" onClick={onClose}>
            {t("notesUi.dailyDialog.cancel")}
          </button>
        </div>
      </form>
    </Modal>
  );
}
