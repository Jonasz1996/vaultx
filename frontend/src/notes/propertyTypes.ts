// De types van eigenschappen zoals Obsidian ze bewaart in .obsidian/types.json (backlog 250, plugin
// eigenschappen). Los van de YAML-code, zodat de pagina Notities dit kan gebruiken zonder de editor
// (src/notes/PropertiesEditor.tsx, laadt pas als hij nodig is).

import type { YamlValue } from "./yaml";

export const TYPES_FILE = ".obsidian/types.json";

export const PROPERTY_TYPES = ["text", "multitext", "number", "checkbox", "date", "datetime", "tags", "aliases"] as const;
export type PropertyType = (typeof PROPERTY_TYPES)[number];
/** Types per eigenschap, de naam in kleine letters (Obsidian kijkt niet naar hoofdletters). */
export type PropertyTypes = Map<string, PropertyType>;
/** Wat de velden schrijven. */
export type PropertyValue = string | number | boolean | null | string[];

/** Wat Obsidian zelf vastlegt, ook zonder types.json. */
const BUILT_IN: Record<string, PropertyType> = { tags: "tags", aliases: "aliases", cssclasses: "multitext" };
/** Wat je bij Eigenschap toevoegen kiest (tags en aliases horen enkel bij hun eigen naam). */
export const ADDABLE_TYPES: PropertyType[] = ["text", "multitext", "number", "checkbox", "date", "datetime"];

export const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
export const DATETIME_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/;
export const isList = (type: PropertyType) => type === "multitext" || type === "tags" || type === "aliases";

/** De types uit .obsidian/types.json ({"types": {"naam": "type"}}); onbekende types vallen weg. */
export function parseTypes(text: string | null): PropertyTypes {
  const out: PropertyTypes = new Map();
  if (!text) return out;
  try {
    const types = (JSON.parse(text) as { types?: unknown })?.types;
    if (types && typeof types === "object" && !Array.isArray(types))
      for (const [name, type] of Object.entries(types))
        if ((PROPERTY_TYPES as readonly string[]).includes(type as string)) out.set(name.toLowerCase(), type as PropertyType);
  } catch {
    /* geen JSON: zoals zonder bestand */
  }
  return out;
}

/** Het type dat Obsidian uit een waarde afleidt als er geen vastgelegd is. */
export function inferType(value: YamlValue): PropertyType {
  if (Array.isArray(value)) return "multitext";
  if (typeof value === "boolean") return "checkbox";
  if (typeof value === "number") return "number";
  if (typeof value === "string" && DATE_RE.test(value)) return "date";
  if (typeof value === "string" && DATETIME_RE.test(value)) return "datetime";
  return "text";
}

export function typeOf(key: string, types: PropertyTypes): PropertyType | undefined {
  return types.get(key.toLowerCase()) ?? BUILT_IN[key.toLowerCase()];
}

/** De waarde waarmee een nieuwe eigenschap begint. */
export function initialValue(type: PropertyType): PropertyValue {
  if (isList(type)) return [];
  return type === "checkbox" ? false : null;
}

/**
 * types.json met het type van een nieuwe eigenschap erbij, enkel als Obsidian het anders niet zou weten
 * (een leeg getal of een lege datum leest het als tekst). null = niets te schrijven; ook als het bestand
 * geen geldige JSON is (dan blijft het zoals het is).
 */
export function typesFileWith(current: string | null, key: string, type: PropertyType, types: PropertyTypes): string | null {
  if (typeOf(key, types) || inferType(initialValue(type) as YamlValue) === type) return null;
  let data: Record<string, unknown> = {};
  if (current) {
    try {
      const parsed: unknown = JSON.parse(current);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return null;
      data = parsed as Record<string, unknown>;
    } catch {
      return null;
    }
  }
  const known = data.types && typeof data.types === "object" && !Array.isArray(data.types) ? data.types : {};
  return JSON.stringify({ ...data, types: { ...known, [key]: type } }, null, 2);
}
