// Dagnotitie (backlog 229, plugin dagnotitie): dezelfde instellingen als de kernplugin Daily notes van
// Obsidian, in hetzelfde bestand (.obsidian/daily-notes.json: folder, format, template, autorun). Zo maken
// VaultX, VaultX Sync en Obsidian dezelfde notitie van vandaag. Het formaat is dat van moment.js (wat
// Obsidian gebruikt); een / in het formaat maakt submappen, zoals in Obsidian.

import { DAILY_FOLDER, cleanFolder, cleanTitle } from "./model";

export const SETTINGS_FILE = ".obsidian/daily-notes.json";
export const DEFAULT_FORMAT = "YYYY-MM-DD";

export type DailyLocale = "en" | "nl";

export interface DailySettings {
  /** Map voor nieuwe dagnotities; "" = de hoofdmap van de kluis. */
  folder: string;
  /** Formaat van de naam (moment.js), standaard YYYY-MM-DD. */
  format: string;
  /** Pad van het sjabloon zonder .md; "" = geen sjabloon. */
  template: string;
  /** Obsidian: "Open daily note on startup". VaultX: bij het openen van Notities. */
  autorun: boolean;
  /** Taal van dag- en maandnamen in het formaat. Obsidian volgt de taal van de app (standaard Engels). */
  locale: DailyLocale;
}

/** Wat Obsidian aanneemt voor een sleutel die ontbreekt. */
export const OBSIDIAN_DEFAULTS: DailySettings = { folder: "", format: DEFAULT_FORMAT, template: "", autorun: false, locale: "en" };

/** Zonder instellingenbestand: zoals VaultX het deed vóór de plugin (map Dagboek, sjabloon Sjablonen/Dagnotitie). */
export const VAULTX_DEFAULTS: DailySettings = { ...OBSIDIAN_DEFAULTS, folder: DAILY_FOLDER };

const trimSlashes = (s: string) => s.trim().replace(/^\/+|\/+$/g, "");

/** De instellingen uit .obsidian/daily-notes.json; null als het geen JSON-object is. */
export function parseSettings(text: string): DailySettings | null {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    return null;
  }
  if (!data || typeof data !== "object" || Array.isArray(data)) return null;
  const o = data as Record<string, unknown>;
  const str = (v: unknown) => (typeof v === "string" ? v : "");
  return {
    folder: cleanFolder(trimSlashes(str(o.folder))),
    format: str(o.format).trim() || DEFAULT_FORMAT,
    template: trimSlashes(str(o.template)).replace(/\.md$/i, ""),
    autorun: o.autorun === true,
    locale: o.vaultxLocale === "nl" ? "nl" : "en",
  };
}

/** Het bestand zoals Obsidian het schrijft; vaultxLocale enkel als het niet de standaard is (Obsidian laat
 * sleutels die het niet kent staan). */
export function serializeSettings(s: DailySettings): string {
  const out: Record<string, unknown> = {
    folder: cleanFolder(s.folder),
    format: s.format.trim() || DEFAULT_FORMAT,
    template: trimSlashes(s.template).replace(/\.md$/i, ""),
    autorun: s.autorun,
  };
  if (s.locale !== "en") out.vaultxLocale = s.locale;
  return `${JSON.stringify(out, null, 2)}\n`;
}

// ---------------------------------------------------------------- datums zoals moment.js

interface LocaleData {
  months: string[];
  monthsShort: (month: number, format: string) => string;
  weekdays: string[];
  weekdaysShort: string[];
  weekdaysMin: string[];
  ordinal: (n: number) => string;
  /** Eerste dag van de week (0 = zondag) en de dag van januari die altijd in week 1 valt (moment: doy). */
  dow: number;
  doy: number;
}

const EN_MONTHS = "January February March April May June July August September October November December".split(" ");
const NL_MONTHS = "januari februari maart april mei juni juli augustus september oktober november december".split(" ");
const NL_SHORT_DOTS = "jan. feb. mrt. apr. mei jun. jul. aug. sep. okt. nov. dec.".split(" ");
const NL_SHORT = "jan feb mrt apr mei jun jul aug sep okt nov dec".split(" ");

const LOCALES: Record<DailyLocale, LocaleData> = {
  en: {
    months: EN_MONTHS,
    monthsShort: (m) => EN_MONTHS[m].slice(0, 3),
    weekdays: "Sunday Monday Tuesday Wednesday Thursday Friday Saturday".split(" "),
    weekdaysShort: "Sun Mon Tue Wed Thu Fri Sat".split(" "),
    weekdaysMin: "Su Mo Tu We Th Fr Sa".split(" "),
    ordinal: (n) => {
      const b = n % 10;
      const suffix = Math.floor((n % 100) / 10) === 1 ? "th" : b === 1 ? "st" : b === 2 ? "nd" : b === 3 ? "rd" : "th";
      return `${n}${suffix}`;
    },
    dow: 0,
    doy: 6,
  },
  nl: {
    months: NL_MONTHS,
    // Zoals moment: zonder punt tussen streepjes (9-dec-2026), anders met (9 dec. 2026).
    monthsShort: (m, format) => (/-MMM-/.test(format) ? NL_SHORT[m] : NL_SHORT_DOTS[m]),
    weekdays: "zondag maandag dinsdag woensdag donderdag vrijdag zaterdag".split(" "),
    weekdaysShort: "zo. ma. di. wo. do. vr. za.".split(" "),
    weekdaysMin: "zo ma di wo do vr za".split(" "),
    ordinal: (n) => `${n}${n === 1 || n === 8 || n >= 20 ? "ste" : "de"}`,
    dow: 1,
    doy: 4,
  },
};

const pad = (n: number, len = 2) => String(Math.abs(n)).padStart(len, "0");

function dayOfYear(d: Date): number {
  const start = Date.UTC(d.getFullYear(), 0, 1);
  const day = Date.UTC(d.getFullYear(), d.getMonth(), d.getDate());
  return Math.round((day - start) / 86_400_000) + 1;
}

const daysInYear = (y: number) => ((y % 4 === 0 && y % 100 !== 0) || y % 400 === 0 ? 366 : 365);

/** moment.js firstWeekOffset: hoeveel dagen week 1 vóór (negatief) of na 1 januari begint. */
function firstWeekOffset(year: number, dow: number, doy: number): number {
  const fwd = 7 + dow - doy;
  const fwdlw = (7 + new Date(Date.UTC(year, 0, fwd)).getUTCDay() - dow) % 7;
  return -fwdlw + fwd - 1;
}

function weeksInYear(year: number, dow: number, doy: number): number {
  return (daysInYear(year) - firstWeekOffset(year, dow, doy) + firstWeekOffset(year + 1, dow, doy)) / 7;
}

/** Weeknummer en weekjaar (ISO met dow 1/doy 4), zoals moment.js weekOfYear. */
export function weekOfYear(d: Date, dow: number, doy: number): { week: number; year: number } {
  const year = d.getFullYear();
  const week = Math.floor((dayOfYear(d) - firstWeekOffset(year, dow, doy) - 1) / 7) + 1;
  if (week < 1) return { week: week + weeksInYear(year - 1, dow, doy), year: year - 1 };
  if (week > weeksInYear(year, dow, doy)) return { week: week - weeksInYear(year, dow, doy), year: year + 1 };
  return { week, year };
}

const TOKENS =
  /\[([^\]]*)\]|YYYY|YY|Qo|Q|MMMM|MMM|MM|Mo|M|DDDD|DDDo|DDD|DD|Do|D|dddd|ddd|dd|do|d|E|e|WW|Wo|W|ww|wo|w|GGGG|GG|gggg|gg|HH|H|hh|h|kk|k|mm|m|ss|s|A|a|X|x/g;

/** Een datum in een moment.js-formaat (de tokens die in namen van notities voorkomen). */
export function formatDate(d: Date, format: string, locale: DailyLocale = "en"): string {
  const L = LOCALES[locale];
  const iso = () => weekOfYear(d, 1, 4);
  const loc = () => weekOfYear(d, L.dow, L.doy);
  const hours12 = d.getHours() % 12 || 12;
  return format.replace(TOKENS, (tok: string, literal: string | undefined) => {
    if (literal !== undefined) return literal;
    switch (tok) {
      case "YYYY":
        return pad(d.getFullYear(), 4);
      case "YY":
        return pad(d.getFullYear() % 100);
      case "Q":
        return String(Math.floor(d.getMonth() / 3) + 1);
      case "Qo":
        return L.ordinal(Math.floor(d.getMonth() / 3) + 1);
      case "MMMM":
        return L.months[d.getMonth()];
      case "MMM":
        return L.monthsShort(d.getMonth(), format);
      case "MM":
        return pad(d.getMonth() + 1);
      case "Mo":
        return L.ordinal(d.getMonth() + 1);
      case "M":
        return String(d.getMonth() + 1);
      case "DDDD":
        return pad(dayOfYear(d), 3);
      case "DDDo":
        return L.ordinal(dayOfYear(d));
      case "DDD":
        return String(dayOfYear(d));
      case "DD":
        return pad(d.getDate());
      case "Do":
        return L.ordinal(d.getDate());
      case "D":
        return String(d.getDate());
      case "dddd":
        return L.weekdays[d.getDay()];
      case "ddd":
        return L.weekdaysShort[d.getDay()];
      case "dd":
        return L.weekdaysMin[d.getDay()];
      case "do":
        return L.ordinal(d.getDay());
      case "d":
        return String(d.getDay());
      case "E":
        return String(d.getDay() || 7);
      case "e":
        return String((d.getDay() - L.dow + 7) % 7);
      case "WW":
        return pad(iso().week);
      case "Wo":
        return L.ordinal(iso().week);
      case "W":
        return String(iso().week);
      case "ww":
        return pad(loc().week);
      case "wo":
        return L.ordinal(loc().week);
      case "w":
        return String(loc().week);
      case "GGGG":
        return pad(iso().year, 4);
      case "GG":
        return pad(iso().year % 100);
      case "gggg":
        return pad(loc().year, 4);
      case "gg":
        return pad(loc().year % 100);
      case "HH":
        return pad(d.getHours());
      case "H":
        return String(d.getHours());
      case "hh":
        return pad(hours12);
      case "h":
        return String(hours12);
      case "kk":
        return pad(d.getHours() || 24);
      case "k":
        return String(d.getHours() || 24);
      case "mm":
        return pad(d.getMinutes());
      case "m":
        return String(d.getMinutes());
      case "ss":
        return pad(d.getSeconds());
      case "s":
        return String(d.getSeconds());
      case "A":
        return d.getHours() < 12 ? "AM" : "PM";
      case "a":
        return d.getHours() < 12 ? "am" : "pm";
      case "X":
        return String(Math.floor(d.getTime() / 1000));
      case "x":
        return String(d.getTime());
      default:
        return tok;
    }
  });
}

/** Een datum plus n eenheden, zoals moment.js add(): y, Q/q, M (maand), w, d, h, m (minuut), s. */
export function shiftDate(d: Date, n: number, unit: string): Date {
  const out = new Date(d);
  if (unit === "M") out.setMonth(out.getMonth() + n);
  else if (unit === "m") out.setMinutes(out.getMinutes() + n);
  else
    switch (unit.toLowerCase()) {
      case "y":
        out.setFullYear(out.getFullYear() + n);
        break;
      case "q":
        out.setMonth(out.getMonth() + 3 * n);
        break;
      case "w":
        out.setDate(out.getDate() + 7 * n);
        break;
      case "d":
        out.setDate(out.getDate() + n);
        break;
      case "h":
        out.setHours(out.getHours() + n);
        break;
      case "s":
        out.setSeconds(out.getSeconds() + n);
        break;
    }
  return out;
}

// ---------------------------------------------------------------- de notitie van vandaag

export interface DailyTarget {
  folder: string;
  title: string;
  /** map/titel, zoals VaultX en Obsidian (zonder .md) een notitie aanwijzen. */
  path: string;
}

/** Waar de dagnotitie van een dag staat: de map uit de instellingen plus de mappen uit het formaat. */
export function dailyTarget(s: DailySettings, day: Date): DailyTarget {
  const parts = formatDate(day, s.format || DEFAULT_FORMAT, s.locale)
    .split("/")
    .map((p) => p.trim())
    .filter(Boolean);
  const title = cleanTitle(parts.pop() ?? "") || formatDate(day, DEFAULT_FORMAT);
  const folder = cleanFolder([s.folder, ...parts].join("/"));
  return { folder, title, path: folder ? `${folder}/${title}` : title };
}

/**
 * Het sjabloon invullen zoals de Daily notes van Obsidian: {{date}} en {{title}} (de naam van de notitie),
 * {{time}} (HH:mm), {{date:formaat}}, {{time:formaat}}, {{date+1d:formaat}} (y, Q, M, w, d, h, m, s),
 * {{yesterday}} en {{tomorrow}}.
 */
export function applyDailyTemplate(template: string, s: DailySettings, day: Date, now = new Date()): string {
  const format = s.format || DEFAULT_FORMAT;
  const at = new Date(day);
  at.setHours(now.getHours(), now.getMinutes(), now.getSeconds(), 0);
  const name = formatDate(day, format, s.locale);
  const title = dailyTarget(s, day).title;
  return template.replace(
    /\{\{\s*(date|time|title|yesterday|tomorrow)\s*(?:([+-]\d+)\s*([yqMmwdhs]))?\s*(?::([^}]*?))?\s*\}\}/gi,
    (all: string, what: string, delta: string | undefined, unit: string | undefined, fmt: string | undefined) => {
      const kind = what.toLowerCase();
      if (kind === "title") return delta || fmt !== undefined ? all : title;
      if (kind === "yesterday") return formatDate(shiftDate(day, -1, "d"), format, s.locale);
      if (kind === "tomorrow") return formatDate(shiftDate(day, 1, "d"), format, s.locale);
      const when = delta && unit ? shiftDate(at, Number.parseInt(delta, 10), unit) : at;
      if (fmt !== undefined && fmt.trim()) return formatDate(when, fmt.trim(), s.locale);
      if (kind === "time") return formatDate(when, "HH:mm", s.locale);
      return delta ? formatDate(when, format, s.locale) : name;
    },
  );
}
