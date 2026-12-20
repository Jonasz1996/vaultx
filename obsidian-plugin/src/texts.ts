// Teksten die deze plugin en de commando's delen met de webinterface: vault/items.ts en vault/crypto.ts
// (uit ../frontend) halen hun meldingen met t("vault.…") uit de taalbestanden van de webinterface.
// Enkel het deel "vault" van het Nederlandse en het Engelse bestand komt mee, niet de hele webinterface.
// De taal volgt Obsidian, of voor vaultx-notes en vaultx-ssh-agent de omgeving (LANG).
import { LOCALES, setCurrent, t } from "../../frontend/src/i18n/core";
import { vault as en } from "../../frontend/src/i18n/locales/en.json";
import { vault as nl } from "../../frontend/src/i18n/locales/nl.json";
import pluginEn from "./locales/en.json";
import pluginNl from "./locales/nl.json";

LOCALES.en = { vault: en, plugin: pluginEn };
LOCALES.nl = { vault: nl, plugin: pluginNl };

/** Texts of the plugin itself and of vaultx-notes and vaultx-ssh-agent (src/locales/<language>.json). */
export function pt(key: string, vars?: Record<string, string | number>): string {
  return t(`plugin.${key}`, vars);
}

/** Language tag for numbers and dates in the chosen language. */
export const numberLocale = (): string => pt("_locale");

/** "nl", "nl-BE" of "nl_BE.UTF-8" wordt Nederlands, al de rest Engels. Geeft de gekozen taal terug. */
export function chooseLanguage(code: string | null | undefined): "nl" | "en" {
  const lang = code?.toLowerCase().startsWith("nl") ? "nl" : "en";
  setCurrent(lang);
  return lang;
}

/** De taal voor een commando, zoals gettext ze zoekt: LC_ALL, dan LC_MESSAGES, dan LANG. */
export function languageFromEnv(env: Record<string, string | undefined>): string | undefined {
  return env.LC_ALL || env.LC_MESSAGES || env.LANG || undefined;
}
