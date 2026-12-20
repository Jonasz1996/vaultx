// Links > leesbare kopie (backlog 205, plugin links-archief): per link de pagina bewaren als leesbare
// tekst (VaultX haalt ze op en houdt enkel het artikel over). De keuze om nieuwe links automatisch te
// bewaren staat in archiveSettings.tsx, de kopie zelf in readable.tsx (beide apart geladen, backlog 255).

import { useMutation } from "@tanstack/react-query";
import { ApiError, api } from "../api/client";
import type { LinkItem } from "../api/types";
import { ErrorBox } from "../components/ui";
import { formatDate } from "../format";
import { t } from "../i18n";

export const ARCHIVE_BASE = "/api/v1/links/archief";

/** Waarom een link (nog) geen kopie heeft, in één zin; leeg als er niets te melden is. */
export function archiveNote(link: Pick<LinkItem, "archive_status" | "archive_error">): string {
  if (link.archive_status === "mislukt") {
    return t("linksUi.archive.savingFailedV", { v: link.archive_error ? `: ${link.archive_error}` : "" });
  }
  if (link.archive_status === "wachtrij" && link.archive_error) {
    return t("linksUi.archive.previousAttemptFailedArchiveError", { archive_error: link.archive_error });
  }
  return "";
}

function message(err: unknown): string {
  if (err instanceof ApiError || err instanceof Error) return err.message;
  return t("linksUi.archive.savingDidnTWork");
}

/** Bewaren (of vernieuwen) van één link; geeft de bijgewerkte link terug. */
export function useSaveCopy(onSaved: (link: LinkItem) => void) {
  return useMutation({
    mutationFn: (link: LinkItem) => api.post<LinkItem>(`${ARCHIVE_BASE}/${link.id}`, {}),
    onSuccess: onSaved,
  });
}

/**
 * In een rij van Links: "Kopie bewaren" voor een link zonder leesbare kopie, of de stand als ze nog
 * wacht of mislukte (met de reden eronder).
 */
export function SaveCopyChip({ link, onSaved }: { link: LinkItem; onSaved: (link: LinkItem) => void }) {
  const save = useSaveCopy(onSaved);
  const note = archiveNote(link);
  const waiting = link.archive_status === "wachtrij";
  return (
    <>
      {waiting && !save.isPending ? (
        <span className="chip chip-archive" title={note || t("linksUi.archive.vaultxSavesThisPageIn")}>
          {t("linksUi.archive.saving")}
        </span>
      ) : (
        <button
          className={`chip ${link.archive_status === "mislukt" ? "chip-warn" : "chip-archive"}`}
          title={t("linksUi.archive.saveAReadableCopyOf")}
          disabled={save.isPending}
          onClick={() => save.mutate(link)}
        >
          {save.isPending ? t("linksUi.archive.saving2") : link.archive_status === "mislukt" ? t("linksUi.archive.saveAgain") : t("linksUi.archive.saveCopy")}
        </button>
      )}
      {save.error ? (
        <span className="small error-text link-note" role="alert">
          {message(save.error)}
        </span>
      ) : (
        note && <span className="small muted link-note">{note}</span>
      )}
    </>
  );
}

/** Onder de leesbare versie: wanneer bewaard, opnieuw bewaren of de kopie verwijderen. */
export function CopyActions({
  link,
  savedAt,
  truncated,
  onChanged,
}: {
  link: LinkItem;
  savedAt?: string;
  truncated?: boolean;
  onChanged: (link: LinkItem | null) => void;
}) {
  const save = useSaveCopy((l) => onChanged(l));
  const remove = useMutation({
    mutationFn: () => api.delete(`${ARCHIVE_BASE}/${link.id}`),
    onSuccess: () => onChanged(null),
  });
  const copy = link.archives.find((a) => a.kind === "readable");
  return (
    <div className="stack">
      {truncated && (
        <p className="small muted">{t("linksUi.archive.thePageWasBiggerThan")}</p>
      )}
      <div className="row wrap">
        <span className="small muted grow">
          {savedAt || copy ? t("linksUi.archive.savedOnDate", { date: formatDate(savedAt ?? copy?.created_at) }) : ""}
        </span>
        <button className="btn" disabled={save.isPending} onClick={() => save.mutate(link)}>
          {save.isPending ? t("linksUi.archive.saving2") : t("linksUi.archive.saveAgain")}
        </button>
        <button
          className="btn btn-ghost btn-danger-text"
          disabled={remove.isPending}
          onClick={() => {
            if (confirm(t("linksUi.archive.deleteTheReadableCopyThe"))) remove.mutate();
          }}
        >
          {t("linksUi.archive.deleteCopy")}
        </button>
      </div>
      <ErrorBox error={save.error ?? remove.error} />
    </div>
  );
}
