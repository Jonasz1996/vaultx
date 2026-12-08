// Verloopoverzicht (plugin verloopoverzicht): vervaldata van kluisitems, berekend in deze browser.
// Een item verloopt via het eigen veld `vx:verloopt` (bv. 2027-03-31 of 31/03/2027) of als kaart
// (vervalmaand en -jaar). Naar de server gaat enkel het id van het item, de datum en waar ze vandaan
// komt: naam en inhoud blijven end-to-end versleuteld.

import { useEffect } from "react";
import { api } from "../api/client";
import type { ItemView } from "./items";

export const EXPIRY_FIELD = "vx:verloopt";

export interface ExpiryMark {
  cipher_id: string;
  /** JJJJ-MM-DD */
  expires_on: string;
  source: "veld" | "kaart";
}

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

function lastDayOfMonth(year: number, month: number): number {
  return new Date(Date.UTC(year, month, 0)).getUTCDate();
}

function isoDate(year: number, month: number, day: number): string | null {
  if (year < 1900 || year > 2999 || month < 1 || month > 12) return null;
  if (day < 1 || day > lastDayOfMonth(year, month)) return null;
  return `${year}-${pad(month)}-${pad(day)}`;
}

function fullYear(text: string): number {
  const y = Number(text);
  return text.length === 2 ? 2000 + y : y;
}

/**
 * Een datum uit het veld vx:verloopt, als JJJJ-MM-DD, of null als het geen datum is. Aanvaardt
 * 2027-03-31, 31/03/2027, 31-03-2027, 31.03.2027 (ook met een jaar van twee cijfers) en 03/2027 of
 * 2027-03 (dan het einde van die maand).
 */
export function parseExpiry(value: string): string | null {
  const v = value.trim();
  let m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(v);
  if (m) return isoDate(Number(m[1]), Number(m[2]), Number(m[3]));
  m = /^(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})$/.exec(v);
  if (m) return isoDate(fullYear(m[3]), Number(m[2]), Number(m[1]));
  m = /^(\d{1,2})[/.-](\d{4}|\d{2})$/.exec(v) ?? null;
  if (m) {
    const year = fullYear(m[2]);
    const month = Number(m[1]);
    return month >= 1 && month <= 12 ? isoDate(year, month, lastDayOfMonth(year, month)) : null;
  }
  m = /^(\d{4})-(\d{1,2})$/.exec(v);
  if (m) {
    const year = Number(m[1]);
    const month = Number(m[2]);
    return month >= 1 && month <= 12 ? isoDate(year, month, lastDayOfMonth(year, month)) : null;
  }
  return null;
}

/** Een kaart verloopt op de laatste dag van haar vervalmaand. */
export function cardExpiry(expMonth: string, expYear: string): string | null {
  const month = Number(expMonth.trim());
  const yearText = expYear.trim();
  if (!Number.isInteger(month) || !/^(\d{2}|\d{4})$/.test(yearText)) return null;
  const year = fullYear(yearText);
  if (month < 1 || month > 12) return null;
  return isoDate(year, month, lastDayOfMonth(year, month));
}

/** Per item (niet in de prullenbak) de vroegste vervaldatum uit het veld of de kaart. */
export function expiryMarks(items: ItemView[]): ExpiryMark[] {
  const out: ExpiryMark[] = [];
  for (const item of items) {
    if (item.deletedDate) continue;
    const found: ExpiryMark[] = [];
    for (const f of item.fields) {
      if (f.name.trim().toLowerCase() !== EXPIRY_FIELD) continue;
      const on = parseExpiry(f.value ?? "");
      if (on) found.push({ cipher_id: item.id, expires_on: on, source: "veld" });
    }
    if (Number(item.type) === 3) {
      const on = cardExpiry(item.card.expMonth ?? "", item.card.expYear ?? "");
      if (on) found.push({ cipher_id: item.id, expires_on: on, source: "kaart" });
    }
    found.sort((a, b) => a.expires_on.localeCompare(b.expires_on));
    if (found[0]) out.push(found[0]);
  }
  out.sort((a, b) => a.cipher_id.localeCompare(b.cipher_id));
  return out;
}

const SENT_KEY = "vaultx.verloop.marks";

/**
 * Na het laden van de kluis de vervaldata doorgeven, enkel als ze veranderd zijn sinds de vorige
 * keer in dit tabblad. Een fout (bv. plugin net uitgezet) is niet erg: de volgende keer opnieuw.
 */
export function useExpiryMarksSync(items: ItemView[] | undefined, onSaved?: () => void): void {
  useEffect(() => {
    if (!items) return;
    const marks = expiryMarks(items);
    const body = JSON.stringify(marks);
    let sent: string | null = null;
    try {
      sent = window.sessionStorage.getItem(SENT_KEY);
    } catch {
      sent = null;
    }
    if (sent === body) return;
    api
      .put<{ saved: number }>("/api/v1/verloop/kluis", { items: marks })
      .then(() => {
        try {
          window.sessionStorage.setItem(SENT_KEY, body);
        } catch {
          // geen sessionStorage: dan de volgende keer gewoon opnieuw
        }
        onSaved?.();
      })
      .catch(() => undefined);
    // onSaved hoort niet in de afhankelijkheden: enkel nieuwe items tellen.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [items]);
}
