// Meertaligheid (i18n). Elke taal is één bestand in ./locales/<code>.json; een taal toevoegen =
// zo'n bestand toevoegen, niets anders (de lijst van talen leest dit bestand zelf in). Engels (en)
// is de bron: een sleutel die in een andere taal ontbreekt, valt terug op het Engels.
//
// Keuze van de taal: wat de gebruiker koos (Mijn account, opgeslagen op de server en in deze
// browser) > de standaardtaal van de installatie (Instellingen > Integraties > Taal) > en.
//
// Gebruik: const t = useT(); t("about.title"), t("about.nodes", { count: 3 }). Een waarde is tekst
// met {naam}-plaatshouders, of een object { one, other, ... } voor meervoud (Intl.PluralRules).

import { useSyncExternalStore } from "react";

export type Messages = { [key: string]: string | Messages };
export type Vars = Record<string, string | number>;

// Geen enkele taal zit in de eerste download: elke taal is een eigen bestand dat laadt als het nodig
// is (loadLocale). main.tsx wacht vóór de eerste render op de gekozen taal; Engels (de terugval)
// laadt daarna op de achtergrond. Zo maken nieuwe teksten of talen de eerste download niet groter;
// `npm run budget` bewaakt de grootte van elk taalbestand apart. De naam in de keuzelijst komt van
// de browser zelf (Intl.DisplayNames), anders _name.

const loaders = import.meta.glob<Messages>("./locales/*.json", { import: "default" });
const codeOf = (path: string) => path.replace(/^.*\/(.+)\.json$/, "$1");

export const SOURCE = "en";
/** De talen die al geladen zijn. */
export const LOCALES: Record<string, Messages> = {};
const NAMES: Record<string, string> = Object.fromEntries(
  Object.keys(loaders).map((path) => [codeOf(path), nameOf(codeOf(path))]),
);

/** De eigen naam van een taal ("Nederlands", "English"). */
function nameOf(code: string): string {
  try {
    const name = new Intl.DisplayNames([code], { type: "language" }).of(code);
    if (name && name !== code) return name.charAt(0).toLocaleUpperCase(code) + name.slice(1);
  } catch {
    /* oude browser */
  }
  return String(LOCALES[code]?._name ?? code);
}
const LOADERS: Record<string, () => Promise<Messages>> = Object.fromEntries(
  Object.entries(loaders).map(([path, load]) => [codeOf(path), load]),
);
const STORAGE = "vaultx.locale";

/** Laad een taal (één keer); daarna kan ze getoond worden. Onbekend of mislukt: blijft Engels. */
export async function loadLocale(code: string): Promise<void> {
  if (LOCALES[code] || !LOADERS[code]) return;
  try {
    LOCALES[code] = await LOADERS[code]();
  } catch {
    /* netwerkfout: de tekst valt terug op het Engels */
  }
}

/** Alle talen laden (tests en de controle die talen gelijk houdt). */
export async function loadAll(): Promise<void> {
  await Promise.all(Object.keys(LOADERS).map(loadLocale));
}

/** De talen voor een keuzelijst: code en eigen naam ("English", "Nederlands"), alfabetisch. */
export function available(): { code: string; name: string }[] {
  return Object.keys(NAMES)
    .map((code) => ({ code, name: NAMES[code] }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** De beste taal die er is voor een code ("nl-BE" -> "nl"), of null. */
export function supported(code: string | null | undefined): string | null {
  if (!code) return null;
  if (NAMES[code]) return code;
  const base = code.split("-")[0];
  return NAMES[base] ? base : null;
}

function stored(): string | null {
  try {
    return supported(localStorage.getItem(STORAGE));
  } catch {
    return null;
  }
}

let current = stored() ?? SOURCE;
const listeners = new Set<() => void>();

export function locale(): string {
  return current;
}

let wanted = current;

function show(code: string): void {
  if (code === current) return;
  current = code;
  if (typeof document !== "undefined") document.documentElement.lang = code;
  for (const l of listeners) l();
}

/** Toon een taal zodra ze geladen is; een latere keuze wint van een trage download. */
function apply(code: string): void {
  wanted = code;
  if (LOCALES[code]) {
    show(code);
    return;
  }
  void loadLocale(code).then(() => {
    if (wanted === code) show(LOCALES[code] ? code : SOURCE);
  });
}

/** Voor de eerste render: laad de taal die deze browser laatst koos (main.tsx wacht hierop). */
export async function ready(): Promise<void> {
  await loadLocale(current);
  if (!LOCALES[current]) {
    current = SOURCE;
    await loadLocale(SOURCE);
  }
  if (typeof document !== "undefined") document.documentElement.lang = current;
  // De terugval voor een sleutel die (nog) ontbreekt; hoeft niet op de eerste render te wachten.
  if (current !== SOURCE) void loadLocale(SOURCE).then(() => listeners.forEach((l) => l()));
}

/** Een pagina zonder login (een gepubliceerde notitie): de taal van de browser, tenzij deze browser al een
 *  keuze onthield. */
export function setVisitorLocale(browser: string | null | undefined): void {
  if (!stored()) apply(supported(browser) ?? SOURCE);
}

/** Kies de taal: de keuze van de gebruiker (onthouden in deze browser), anders de standaard. */
export function setLocale(user: string | null | undefined, fallback?: string | null): void {
  const chosen = supported(user);
  try {
    if (chosen) localStorage.setItem(STORAGE, chosen);
    else if (user === null) localStorage.removeItem(STORAGE);
  } catch {
    /* privémodus: enkel voor deze pagina */
  }
  apply(chosen ?? supported(fallback) ?? SOURCE);
}

/** Op de loginpagina: wat deze browser laatst koos, anders de standaardtaal van de installatie. */
export function setDefaultLocale(fallback: string | null | undefined): void {
  apply(stored() ?? supported(fallback) ?? SOURCE);
}

function lookup(messages: Messages | undefined, key: string): string | Messages | undefined {
  let node: string | Messages | undefined = messages;
  for (const part of key.split(".")) {
    if (node === undefined || typeof node === "string") return undefined;
    node = node[part];
  }
  return node;
}

function pick(value: string | Messages, code: string, vars?: Vars): string | undefined {
  if (typeof value === "string") return value;
  const count = vars?.count;
  if (typeof count !== "number") return typeof value.other === "string" ? value.other : undefined;
  const exact = value[`=${count}`];
  if (typeof exact === "string") return exact;
  const form = new Intl.PluralRules(code).select(count);
  const v = value[form] ?? value.other;
  return typeof v === "string" ? v : undefined;
}

/** Vertaal in een bepaalde taal (tests, of buiten React). */
export function translate(code: string, key: string, vars?: Vars): string {
  for (const c of [code, SOURCE]) {
    const v = lookup(LOCALES[c], key);
    const text = v === undefined ? undefined : pick(v, c, vars);
    if (text !== undefined) {
      return vars ? text.replace(/\{(\w+)\}/g, (m, k: string) => (k in vars ? String(vars[k]) : m)) : text;
    }
  }
  return key;
}

export function t(key: string, vars?: Vars): string {
  return translate(current, key, vars);
}

function subscribe(cb: () => void): () => void {
  listeners.add(cb);
  return () => listeners.delete(cb);
}

/** In een component: rendert opnieuw als de taal verandert. */
export function useT(): (key: string, vars?: Vars) => string {
  const code = useSyncExternalStore(subscribe, locale, locale);
  return (key, vars) => translate(code, key, vars);
}

export function useLocale(): string {
  return useSyncExternalStore(subscribe, locale, locale);
}

/** Alle sleutels van een vertaalbestand ("about.title", ...), voor de test die talen gelijk houdt. */
export function keys(messages: Messages, prefix = ""): string[] {
  return Object.entries(messages).flatMap(([k, v]) => {
    const path = prefix ? `${prefix}.${k}` : k;
    if (typeof v === "string") return [path];
    const plural = Object.keys(v).every((x) => /^(=\d+|zero|one|two|few|many|other)$/.test(x));
    return plural ? [path] : keys(v, path);
  });
}
