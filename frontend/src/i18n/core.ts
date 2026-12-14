// Het hart van de meertaligheid, zonder Vite of React: de geladen teksten, de getoonde taal, t() en
// labels(). vault/items.ts en vault/crypto.ts halen hun teksten hier, omdat ook de SSH-agent,
// vaultx-notes en de Obsidian-plugin ze importeren (../obsidian-plugin, ook gebouwd met esbuild,
// zonder import.meta.glob en zonder React); die zetten hun teksten zelf in LOCALES
// (obsidian-plugin/src/texts.ts). De webinterface laadt de taalbestanden en kiest de taal in index.ts.

export type Messages = { [key: string]: string | Messages };
export type Vars = Record<string, string | number>;

/** Engels is de bron: een sleutel die in een andere taal ontbreekt, valt terug op het Engels. */
export const SOURCE = "en";
/** De talen die al geladen zijn. */
export const LOCALES: Record<string, Messages> = {};
/** De naamruimten per taal die al geladen zijn: NAMESPACES.en.sso. */
export const NAMESPACES: Record<string, Record<string, Messages>> = {};
/** Wie opnieuw rendert als de taal of de geladen teksten veranderen (useT in index.ts). */
export const listeners = new Set<() => void>();

let current = SOURCE;

/** De getoonde taal. */
export function locale(): string {
  return current;
}

/** Zet de getoonde taal; de teksten ervan staan al in LOCALES (anders valt alles terug op het Engels). */
export function setCurrent(code: string): void {
  current = code;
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
