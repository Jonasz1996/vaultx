// Versies van een notitie vergelijken (backlog 158), zoals in de Configs-kluis: de huidige versie
// bovenaan, dan de bewaarde (nieuwste eerst), en altijd van oud naar nieuw vergelijken.

import { textOf, type Note, type NoteDoc } from "./model";
import type { NoteVersion } from "./store";
import { t } from "../i18n";

export interface VersionEntry {
  revision: number;
  saved_at: string;
  doc: Pick<NoteDoc, "title" | "body" | "kind">;
  /** De bewaarde versie (om terug te zetten); undefined voor de huidige. */
  version?: NoteVersion;
}

/** De huidige versie (index 0), dan de bewaarde versies, nieuwste eerst. */
export function versionEntries(note: Note, versions: NoteVersion[]): VersionEntry[] {
  const saved = [...versions].sort((a, b) => b.revision - a.revision);
  return [
    { revision: note.revision, saved_at: note.updated_at, doc: note },
    ...saved.map((v) => ({ revision: v.revision, saved_at: v.saved_at, doc: v, version: v })),
  ];
}

/** De tekst die vergeleken wordt (bij een canvas de tekst van de kaarten). */
export function versionText(e: VersionEntry): string {
  return textOf(e.doc);
}

/** Zelfde titel en tekst: terugzetten verandert niets. */
export function sameContent(a: VersionEntry, b: VersionEntry): boolean {
  return a.doc.title === b.doc.title && (a.doc.kind ?? "") === (b.doc.kind ?? "") && a.doc.body === b.doc.body;
}

/**
 * De andere kant voor *Vergelijk met…*: de gekozen revisie als die bestaat en niet de gekozen versie
 * zelf is, anders de vorige versie, of bij de oudste de eerstvolgende.
 */
export function otherEntry(entries: VersionEntry[], selected: number, other: number | null): VersionEntry | undefined {
  const cur = entries[selected];
  return entries.find((e) => e.revision === other && e !== cur) ?? entries[selected + 1] ?? entries[selected - 1];
}

/** Twee versies van oud naar nieuw, in welke volgorde je ze ook koos. */
export function ordered(a: VersionEntry, b: VersionEntry): [VersionEntry, VersionEntry] {
  return a.revision > b.revision ? [b, a] : [a, b];
}

/** "Titel was ..." als de titel tussen twee versies veranderde, anders "". */
export function titleChange(older: VersionEntry, newer: VersionEntry): string {
  return older.doc.title !== newer.doc.title ? t("notesUi.versions.theTitleChangedFromTitle", { title: older.doc.title, title2: newer.doc.title }) : "";
}
