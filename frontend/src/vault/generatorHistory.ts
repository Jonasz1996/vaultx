// Geschiedenis van de generator (backlog 182), zoals Bitwarden: de laatste 100 wachtwoorden en
// wachtzinnen die de webkluis maakte, nieuwste eerst. Elk wachtwoord staat versleuteld met de user
// key (EncString, zoals de items) en enkel in deze browser (localStorage), per account. De datum
// staat er leesbaar bij, zoals bij Bitwarden. Nooit naar de server: wis je de browsergegevens, dan
// is de geschiedenis weg.

import { decryptText, encryptText, type UserKey } from "./crypto";

export const HISTORY_MAX = 100;
const PREFIX = "vaultx.webVault.generatorHistory.";

interface StoredEntry {
  /** EncString met het wachtwoord. */
  p: string;
  /** Wanneer gemaakt (ms sinds 1970). */
  d: number;
}

export interface HistoryEntry {
  password: string;
  date: number;
}

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function storageKey(email: string): string {
  return PREFIX + email.trim().toLowerCase();
}

function readStored(email: string): StoredEntry[] {
  try {
    const raw = JSON.parse(storage()?.getItem(storageKey(email)) ?? "null") as unknown;
    if (!Array.isArray(raw)) return [];
    return raw.filter(
      (e): e is StoredEntry =>
        !!e && typeof e === "object" && typeof (e as StoredEntry).p === "string" && Number.isFinite((e as StoredEntry).d),
    );
  } catch {
    return [];
  }
}

function writeStored(email: string, entries: StoredEntry[]): void {
  try {
    storage()?.setItem(storageKey(email), JSON.stringify(entries));
  } catch {
    // Geen opslag (privévenster, vol): dan geen geschiedenis, de generator werkt gewoon.
  }
}

// Eén voor één toevoegen: twee snelle toevoegingen lezen anders dezelfde lijst en de eerste gaat verloren.
let queue: Promise<unknown> = Promise.resolve();

/** Zet een gemaakt wachtwoord vooraan. Hetzelfde wachtwoord twee keer na elkaar telt één keer. */
export function addToHistory(email: string, key: UserKey, password: string, now = Date.now()): Promise<void> {
  const run = queue.then(async () => {
    if (!password) return;
    const entries = readStored(email);
    if (entries.length) {
      const newest = await decryptText(entries[0].p, key).catch(() => null);
      if (newest === password) return;
    }
    const p = await encryptText(password, key);
    writeStored(email, [{ p, d: now }, ...entries].slice(0, HISTORY_MAX));
  });
  queue = run.catch(() => undefined);
  return run;
}

/** De geschiedenis, nieuwste eerst. Wat niet meer open gaat (een vorige sleutel van de kluis, na
 * een reset) telt als `unreadable` en blijft staan tot *Wissen* of tot het achteraan wegvalt. */
export async function loadHistory(email: string, key: UserKey): Promise<{ entries: HistoryEntry[]; unreadable: number }> {
  await queue;
  const entries: HistoryEntry[] = [];
  let unreadable = 0;
  for (const e of readStored(email)) {
    try {
      entries.push({ password: await decryptText(e.p, key), date: e.d });
    } catch {
      unreadable += 1;
    }
  }
  return { entries, unreadable };
}

export async function clearHistory(email: string): Promise<void> {
  await queue;
  try {
    storage()?.removeItem(storageKey(email));
  } catch {
    // Geen opslag: er stond dan ook niets.
  }
}
