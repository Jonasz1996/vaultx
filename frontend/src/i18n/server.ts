// Vaste Nederlandse zinnen van de server (foutmeldingen, de controles van doctor, ...) in de taal van de
// gebruiker, zonder dat de server elke zin een code moet geven. Een vertaalbestand heeft daarvoor een
// sectie met als sleutel de Nederlandse zin van de server, met {plaatshouders} waar iets varieert, en als
// waarde de vertaling ("Niet nagekeken: {reden}": "Not checked: {reden}"). serverText() zoekt het sjabloon
// dat de hele zin dekt en vult de gevonden waarden in de vertaling in; die waarden zoekt het op hun beurt
// ook op (bv. de reden na "Niet nagekeken: "). Geen sjabloon = de tekst van de server zoals hij is.
//
// Secties: `server` in het hoofdbestand (fouten die op veel pagina's kunnen staan) en per pagina een sectie in
// haar naamruimte (bv. `systemStatus.checks` voor Systeemstatus). Zonder React of Vite, zoals core.ts.

import { LOCALES, NAMESPACES, SOURCE, locale, type Messages } from "./core";

interface Template {
  key: string;
  re: RegExp;
  names: string[];
  /** Aantal vaste tekens: het meest specifieke sjabloon gaat voor. */
  weight: number;
}

const compiled = new WeakMap<Messages, Template[]>();

function section(code: string, path: string): Messages | undefined {
  const [first, ...rest] = path.split(".");
  let node: string | Messages | undefined = NAMESPACES[code]?.[first] ?? LOCALES[code]?.[first];
  for (const part of rest) node = node && typeof node === "object" ? node[part] : undefined;
  return node && typeof node === "object" ? node : undefined;
}

function templates(messages: Messages): Template[] {
  const done = compiled.get(messages);
  if (done) return done;
  const list: Template[] = [];
  for (const key of Object.keys(messages)) {
    const names: string[] = [];
    const parts = key.split(/\{(\w+)\}/);
    let source = "";
    let weight = 0;
    parts.forEach((part, i) => {
      if (i % 2 === 1) {
        names.push(part);
        source += "([\\s\\S]+?)";
      } else {
        source += part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
        weight += part.length;
      }
    });
    list.push({ key, re: new RegExp(`^${source}$`), names, weight });
  }
  list.sort((a, b) => b.weight - a.weight);
  compiled.set(messages, list);
  return list;
}

/** De tekst van de server in de taal van de gebruiker (of zoals hij is, als er geen sjabloon past). */
export function serverText(text: string, path = "server", depth = 0): string {
  if (!text) return text;
  const code = locale();
  // Het Nederlands van de server is al de goede tekst; een andere taal zonder sectie valt terug op het Engels.
  if (code === "nl") return text;
  const own = section(code, path);
  const fallback = section(SOURCE, path);
  const known = own ?? fallback;
  if (!known) return text;
  for (const tpl of templates(known)) {
    const m = tpl.re.exec(text);
    if (!m) continue;
    const value = (own && typeof own[tpl.key] === "string" ? own[tpl.key] : fallback?.[tpl.key]) as string | undefined;
    if (typeof value !== "string") continue;
    const vars: Record<string, string> = {};
    tpl.names.forEach((name, i) => {
      const found = m[i + 1];
      // Een waarde kan zelf een zin van de server zijn ("Niet nagekeken: <fout>"); twee niveaus is genoeg.
      vars[name] = depth < 2 ? serverText(found, path, depth + 1) : found;
      if (vars[name] === found && path !== "server" && depth < 2) vars[name] = serverText(found, "server", depth + 1);
    });
    return value.replace(/\{(\w+)\}/g, (all, name: string) => (name in vars ? vars[name] : all));
  }
  return text;
}
