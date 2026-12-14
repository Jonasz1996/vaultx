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

import { useEffect, useState, useSyncExternalStore } from "react";

export type Messages = { [key: string]: string | Messages };
export type Vars = Record<string, string | number>;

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
/** De naamruimten per taal die al geladen zijn: NAMESPACES.en.sso. */
export const NAMESPACES: Record<string, Record<string, Messages>> = {};
/** De naamruimten die een pagina al vroeg (ook voor een taal die later gekozen wordt). */
const requested = new Set<string>();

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
  await Promise.all([...new Set([current, wanted])].flatMap((code) => names.map((ns) => loadNs(code, ns))));
  if (current !== SOURCE) {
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

/** Zoek een sleutel ("a.b.c"). Een object mag ook een platte sleutel met punten hebben ("vault.item.create",
 *  zo staan de auditacties in de naamruimte audit); die wint van een gelijknamig pad. */
function walk(messages: Messages | undefined, key: string): string | Messages | undefined {
  let node: string | Messages | undefined = messages;
  let rest = key;
  while (node !== undefined && typeof node !== "string") {
    if (Object.hasOwn(node, rest)) return node[rest];
    const dot = rest.indexOf(".");
    if (dot < 0) return undefined;
    node = node[rest.slice(0, dot)];
    rest = rest.slice(dot + 1);
  }
  return undefined;
}

/** Eerst de naamruimte (het eerste deel van de sleutel), dan het hoofdbestand. */
function lookup(code: string, key: string): string | Messages | undefined {
  const dot = key.indexOf(".");
  const ns = dot > 0 ? NAMESPACES[code]?.[key.slice(0, dot)] : undefined;
  const found = ns ? walk(ns, key.slice(dot + 1)) : undefined;
  return found !== undefined ? found : walk(LOCALES[code], key);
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
    const v = lookup(c, key);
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

/** Alle sleutels van een vertaalbestand ("about.title", ...), voor de test die talen gelijk houdt; voor een
 *  naamruimte met haar naam als `prefix`. */
export function keys(messages: Messages, prefix = ""): string[] {
  return Object.entries(messages).flatMap(([k, v]) => {
    const path = prefix ? `${prefix}.${k}` : k;
    if (typeof v === "string") return [path];
    const plural = Object.keys(v).every((x) => /^(=\d+|zero|one|two|few|many|other)$/.test(x));
    return plural ? [path] : keys(v, path);
  });
}

/**
 * Vaste labels (bv. rollen) als object dat pas vertaalt als je het leest, in de taal van dat moment:
 * `labels("format.roles", ["owner", ...]).owner` = t("format.roles.owner"). Een onbekende naam geeft
 * undefined, net als bij een gewoon object.
 */
export function labels(prefix: string, names: readonly string[]): Record<string, string> {
  const known = new Set(names);
  return new Proxy({} as Record<string, string>, {
    get: (_target, name) => (typeof name === "string" && known.has(name) ? t(`${prefix}.${name}`) : undefined),
    has: (_target, name) => typeof name === "string" && known.has(name),
    ownKeys: () => [...known],
    getOwnPropertyDescriptor: (_target, name) =>
      typeof name === "string" && known.has(name)
        ? { enumerable: true, configurable: true, value: t(`${prefix}.${name}`) }
        : undefined,
  });
}

/** Zoals labels(), voor een toestand met een kleur: `{ label, tone, hint }`, label en hint vertaald. */
export function described<T extends string>(
  prefix: string,
  tones: Record<string, T>,
): Record<string, { label: string; tone: T; hint: string }> {
  const entry = (name: string) => ({ label: t(`${prefix}.${name}.label`), tone: tones[name], hint: t(`${prefix}.${name}.hint`) });
  return new Proxy({} as Record<string, { label: string; tone: T; hint: string }>, {
    get: (_target, name) => (typeof name === "string" && Object.hasOwn(tones, name) ? entry(name) : undefined),
    has: (_target, name) => typeof name === "string" && Object.hasOwn(tones, name),
    ownKeys: () => Object.keys(tones),
    getOwnPropertyDescriptor: (_target, name) =>
      typeof name === "string" && Object.hasOwn(tones, name) ? { enumerable: true, configurable: true, value: entry(name) } : undefined,
  });
}
