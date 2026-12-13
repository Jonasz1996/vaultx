// Kalender bij de dagnotitie (backlog 239, plugin dagnotitie), zoals de plugin Calendar van Obsidian: een
// maand met een stip op elke dag die een dagnotitie heeft. Welke notitie bij een dag hoort, rekent
// dailyTarget uit met dezelfde instellingen als "Vandaag" (.obsidian/daily-notes.json).

import { type DailySettings, dailyTarget } from "./daily";

export const MONTHS = "januari februari maart april mei juni juli augustus september oktober november december".split(" ");
/** Maandag eerst, zoals in België en Nederland. */
export const WEEKDAYS = "maandag dinsdag woensdag donderdag vrijdag zaterdag zondag".split(" ");
export const WEEKDAYS_MIN = "ma di wo do vr za zo".split(" ");

export const dayOnly = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate());
export const sameDay = (a: Date, b: Date) =>
  a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
export const sameMonth = (a: Date, b: Date) => a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth();
/** Sleutel van een dag: YYYY-MM-DD in de tijdzone van de browser. */
export const dayKey = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Maandag = 0 ... zondag = 6. */
const weekdayIndex = (d: Date) => (d.getDay() + 6) % 7;

/** Een maand verder of terug; de 31e wordt de laatste dag van een kortere maand (zoals een datumkiezer). */
export function addMonths(d: Date, n: number): Date {
  const target = new Date(d.getFullYear(), d.getMonth() + n, 1);
  const last = new Date(target.getFullYear(), target.getMonth() + 1, 0).getDate();
  return new Date(target.getFullYear(), target.getMonth(), Math.min(d.getDate(), last));
}

/** De weken (maandag tot zondag) die de maand van `month` raken: 4 tot 6 rijen van 7 dagen. */
export function monthGrid(month: Date): Date[][] {
  const first = new Date(month.getFullYear(), month.getMonth(), 1);
  const days = new Date(month.getFullYear(), month.getMonth() + 1, 0).getDate();
  const offset = weekdayIndex(first);
  const cells = Math.ceil((offset + days) / 7) * 7;
  const weeks: Date[][] = [];
  for (let i = 0; i < cells; i++) {
    if (i % 7 === 0) weeks.push([]);
    weeks[weeks.length - 1].push(new Date(first.getFullYear(), first.getMonth(), 1 - offset + i));
  }
  return weeks;
}

/** De dagen in het raster met een dagnotitie (dayKey), met `paths` de notities als map/titel in kleine letters. */
export function daysWithNote(grid: Date[][], settings: DailySettings, paths: ReadonlySet<string>): Set<string> {
  const out = new Set<string>();
  for (const week of grid)
    for (const day of week) if (paths.has(dailyTarget(settings, day).path.toLowerCase())) out.add(dayKey(day));
  return out;
}

/** Waar de focus heen gaat met een toets in het raster (zoals de datumkiezer van WAI-ARIA), of null. */
export function moveDay(day: Date, key: string): Date | null {
  const plus = (n: number) => new Date(day.getFullYear(), day.getMonth(), day.getDate() + n);
  switch (key) {
    case "ArrowLeft":
      return plus(-1);
    case "ArrowRight":
      return plus(1);
    case "ArrowUp":
      return plus(-7);
    case "ArrowDown":
      return plus(7);
    case "Home":
      return plus(-weekdayIndex(day));
    case "End":
      return plus(6 - weekdayIndex(day));
    case "PageUp":
      return addMonths(day, -1);
    case "PageDown":
      return addMonths(day, 1);
    default:
      return null;
  }
}

/** Een dag voluit, bv. "woensdag 9 december 2026". */
export const dayName = (day: Date) =>
  `${WEEKDAYS[weekdayIndex(day)]} ${day.getDate()} ${MONTHS[day.getMonth()]} ${day.getFullYear()}`;

/** Wat een schermlezer bij een dag zegt, bv. "woensdag 9 december 2026, dagnotitie". */
export const dayLabel = (day: Date, hasNote: boolean) =>
  `${dayName(day)}, ${hasNote ? "dagnotitie" : "nog geen dagnotitie"}`;
