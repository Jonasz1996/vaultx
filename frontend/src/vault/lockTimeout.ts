// Na hoeveel minuten zonder activiteit de kluis in deze browser weer vergrendelt (backlog 266): de
// webkluis, Notities en de Configs-kluis. Per browser (localStorage), zoals de time-out van de kluis in
// Bitwarden: een gedeelde computer kan korter staan dan je eigen laptop. Enkel deze vaste keuzes, dus
// een andere waarde in localStorage wordt nooit "nooit": dan geldt de standaard.
import { useSyncExternalStore } from "react";

export const LOCK_CHOICES = [1, 5, 15, 30, 60, 240] as const;
export const DEFAULT_LOCK_MINUTES = 15;
const STORAGE_KEY = "vaultx.lockMinutes";
const EVENT = "vaultx-lock-minutes";

const allowed = (n: number) => (LOCK_CHOICES as readonly number[]).includes(n);

/** De gekozen tijd in minuten; leest elke keer opnieuw, dus een wijziging geldt meteen. */
export function lockMinutes(): number {
  try {
    const n = Number(localStorage.getItem(STORAGE_KEY));
    return allowed(n) ? n : DEFAULT_LOCK_MINUTES;
  } catch {
    return DEFAULT_LOCK_MINUTES;
  }
}

export function setLockMinutes(minutes: number): void {
  if (!allowed(minutes)) return;
  try {
    if (minutes === DEFAULT_LOCK_MINUTES) localStorage.removeItem(STORAGE_KEY);
    else localStorage.setItem(STORAGE_KEY, String(minutes));
  } catch {
    /* privévenster zonder opslag: de standaard blijft gelden */
  }
  window.dispatchEvent(new Event(EVENT));
}

function subscribe(onChange: () => void): () => void {
  // Ook een ander tabblad van dezelfde browser dat de keuze wijzigt (storage-event).
  const onStorage = (e: StorageEvent) => {
    if (e.key === STORAGE_KEY || e.key === null) onChange();
  };
  window.addEventListener(EVENT, onChange);
  window.addEventListener("storage", onStorage);
  return () => {
    window.removeEventListener(EVENT, onChange);
    window.removeEventListener("storage", onStorage);
  };
}

/** "5 minuten" / "5 minutes", "4 uur" / "4 hours": in de taal van de gebruiker. */
export function lockLabel(t: (key: string, vars?: Record<string, string | number>) => string, minutes: number): string {
  return minutes % 60 === 0 ? t("vault.lock.hours", { count: minutes / 60 }) : t("vault.lock.minutes", { count: minutes });
}

/** "1 minuut", "5 minuten", "4 uur": voor de pagina's die nog niet vertaald zijn. */
export function lockDurationNl(minutes: number): string {
  if (minutes % 60 === 0) return `${minutes / 60} uur`;
  return `${minutes} ${minutes === 1 ? "minuut" : "minuten"}`;
}

export function useLockMinutes(): number {
  return useSyncExternalStore(subscribe, lockMinutes, () => DEFAULT_LOCK_MINUTES);
}
