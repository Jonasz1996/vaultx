// In de media-viewer staat dit bestand in de plaats van ../i18n (zie scripts/build-viewer-md.mjs).
// De gewone i18n laadt elke taal apart met import.meta.glob en trekt React mee: in één IIFE-bestand
// zou dat alle talen en React bundelen (816 KiB in plaats van 130), en zonder loadAll() gaf t() dan
// de sleutels zelf ("notesUi.markdown...") in plaats van tekst. De viewer is Nederlandstalig
// (media_viewer.html, lang="nl"): enkel de teksten van Notities in het Nederlands, de rest valt terug
// op de sleutel zoals in de webinterface.
import nlNotes from "../i18n/locales/nl/notesUi.json";
import { NAMESPACES, setCurrent, t, type Vars } from "../i18n/core";

export * from "../i18n/core";

NAMESPACES.nl = { ...NAMESPACES.nl, notesUi: nlNotes };
setCurrent("nl");

export function setLocale(): void {
  /* de viewer blijft Nederlands */
}

export function useT(): (key: string, vars?: Vars) => string {
  return t;
}

export function loadNamespaces(): Promise<void> {
  return Promise.resolve();
}
