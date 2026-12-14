// Meertaligheid (i18n). Elke taal is een bestand ./locales/<code>.json (wat elke pagina nodig heeft:
// menu, knoppen, login) plus per pagina een naamruimte ./locales/<code>/<naam>.json (bv. sso), die
// pas laadt met de pagina (loadNamespaces, zie page() in App.tsx). Een taal toevoegen = die
// bestanden toevoegen, niets anders. Engels (en) is de bron: een sleutel die in een andere taal
// ontbreekt, valt terug op het Engels. t("sso.title") zoekt eerst in de naamruimte sso, dan in het
// hoofdbestand.
//
// Keuze van de taal: wat de gebruiker koos (Mijn account, opgeslagen op de server en in deze
// browser) > de standaardtaal van de installatie (Instellingen > Integraties > Taal) > en.
//
// Gebruik: const t = useT(); t("about.title"), t("about.nodes", { count: 3 }). Een waarde is tekst
// met {naam}-plaatshouders, of een object { one, other, ... } voor meervoud (Intl.PluralRules).
//
// De geladen teksten, t() en labels() staan in core.ts, zonder Vite of React: vault/items.ts en
// vault/crypto.ts gebruiken die rechtstreeks, want ook de SSH-agent en de Obsidian-plugin importeren ze.

import { useEffect, useState, useSyncExternalStore } from "react";
import { LOCALES, NAMESPACES, SOURCE, listeners, locale, setCurrent, translate, type Messages, type Vars } from "./core";

export {
  LOCALES,
  NAMESPACES,
  SOURCE,
  described,
  keys,
  labels,
  locale,
  t,
  translate,
  type Messages,
  type Vars,
} from "./core";

// Geen enkele taal zit in de eerste download: elke taal is een eigen bestand dat laadt als het nodig
// is (loadLocale). main.tsx wacht vóór de eerste render op de gekozen taal; Engels (de terugval)
// laadt daarna op de achtergrond. Zo maken nieuwe teksten of talen de eerste download niet groter;
// `npm run budget` bewaakt de grootte van elk taalbestand apart. De naam in de keuzelijst komt van
// de browser zelf (Intl.DisplayNames), anders _name.

const loaders = import.meta.glob<Messages>("./locales/*.json", { import: "default" });
const codeOf = (path: string) => path.replace(/^.*\/(.+)\.json$/, "$1");
// "./locales/en/sso.json" -> "en/sso"
const nsLoaders = import.meta.glob<Messages>("./locales/*/*.json", { import: "default" });
const NS_LOADERS: Record<string, () => Promise<Messages>> = Object.fromEntries(
  Object.entries(nsLoaders).map(([path, load]) => [path.replace(/^.*\/([^/]+)\/([^/]+)\.json$/, "$1/$2"), load]),
);
/** De naamruimten die een pagina al vroeg (ook voor een taal die later gekozen wordt). */
const requested = new Set<string>();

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

async function loadCore(code: string): Promise<void> {
  if (LOCALES[code] || !LOADERS[code]) return;
  try {
    LOCALES[code] = await LOADERS[code]();
  } catch {
    /* netwerkfout: de tekst valt terug op het Engels */
  }
}

async function loadNs(code: string, ns: string): Promise<void> {
  const load = NS_LOADERS[`${code}/${ns}`];
  if (NAMESPACES[code]?.[ns] || !load) return;
  try {
    (NAMESPACES[code] ??= {})[ns] = await load();
  } catch {
    /* netwerkfout: de tekst valt terug op het Engels */
  }
}

/** Laad een taal (één keer), met de naamruimten die al gevraagd zijn; daarna kan ze getoond worden.
 *  Onbekend of mislukt: blijft Engels. */
export async function loadLocale(code: string): Promise<void> {
  await Promise.all([loadCore(code), ...[...requested].map((ns) => loadNs(code, ns))]);
}

function loaded(code: string): boolean {
  return Boolean(LOCALES[code]) && [...requested].every((ns) => NAMESPACES[code]?.[ns] || !NS_LOADERS[`${code}/${ns}`]);
}

/**
 * De teksten van een pagina (naamruimten zoals "sso") in de getoonde taal; page() in App.tsx wacht
 * hierop vóór de pagina rendert. Engels (de terugval) volgt op de achtergrond.
 */
export async function loadNamespaces(...names: string[]): Promise<void> {
  for (const ns of names) requested.add(ns);
  await Promise.all([...new Set([locale(), wanted])].flatMap((code) => names.map((ns) => loadNs(code, ns))));
  if (locale() !== SOURCE) {
    void Promise.all(names.map((ns) => loadNs(SOURCE, ns))).then(() => listeners.forEach((l) => l()));
  }
}

/** Alle talen met al hun naamruimten laden (tests en de controle die talen gelijk houdt). */
export async function loadAll(): Promise<void> {
  for (const key of Object.keys(NS_LOADERS)) requested.add(key.split("/")[1]);
  await Promise.all(Object.keys(LOADERS).map(loadLocale));
}

/** De naamruimten die er zijn ("sso", ...), voor de tests. */
export function namespaces(): string[] {
  return [...new Set(Object.keys(NS_LOADERS).map((key) => key.split("/")[1]))].sort();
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

setCurrent(stored() ?? SOURCE);

let wanted = locale();

function show(code: string): void {
  if (code === locale()) return;
  setCurrent(code);
  if (typeof document !== "undefined") document.documentElement.lang = code;
  for (const l of listeners) l();
}

/** Toon een taal zodra ze geladen is; een latere keuze wint van een trage download. */
function apply(code: string): void {
  wanted = code;
  if (loaded(code)) {
    show(code);
    return;
  }
  void loadLocale(code).then(() => {
    if (wanted === code) show(LOCALES[code] ? code : SOURCE);
  });
}

/** Voor de eerste render: laad de taal die deze browser laatst koos (main.tsx wacht hierop). */
export async function ready(): Promise<void> {
  await loadLocale(locale());
  if (!LOCALES[locale()]) {
    setCurrent(SOURCE);
    await loadLocale(SOURCE);
  }
  if (typeof document !== "undefined") document.documentElement.lang = locale();
  // De terugval voor een sleutel die (nog) ontbreekt; hoeft niet op de eerste render te wachten.
  if (locale() !== SOURCE) void loadLocale(SOURCE).then(() => listeners.forEach((l) => l()));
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

/**
 * Voor een onderdeel dat op meer pagina's staat (de audittabel op het dashboard, bij een gebruiker, ...):
 * laadt zijn naamruimten en geeft true zodra ze er zijn in de getoonde taal. Lukt het laden niet (netwerk),
 * dan toch true: de tekst valt dan terug op het Engels of de sleutel, in plaats van eeuwig te laden.
 */
export function useNamespaces(...names: string[]): boolean {
  const code = useLocale();
  const list = names.join(",");
  const present = names.every((ns) => NAMESPACES[code]?.[ns] || !NS_LOADERS[`${code}/${ns}`]);
  const [done, setDone] = useState("");
  useEffect(() => {
    if (present) return;
    let alive = true;
    void loadNamespaces(...list.split(",")).then(() => {
      if (alive) setDone(`${code}:${list}`);
    });
    return () => {
      alive = false;
    };
  }, [code, list, present]);
  return present || done === `${code}:${list}`;
}
