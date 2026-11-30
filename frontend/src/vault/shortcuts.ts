/** Sneltoetsen van de webkluis (backlog 33), los van React zodat ze te testen zijn. */

export type ShortcutAction = "search" | "new" | "next" | "prev" | "edit" | "escape" | "copy-user" | "copy-password";

export interface KeyLike {
  key: string;
  ctrlKey?: boolean;
  metaKey?: boolean;
  altKey?: boolean;
  shiftKey?: boolean;
}

export const SHORTCUT_HELP: [string, string][] = [
  ["/", "zoeken"],
  ["n", "nieuw item"],
  ["j / ↓", "volgende"],
  ["k / ↑", "vorige"],
  ["e", "bewerken"],
  ["u", "gebruikersnaam kopiëren"],
  ["p", "wachtwoord kopiëren"],
  ["Esc", "sluiten"],
];

/** Typt de gebruiker in een veld? Dan enkel Esc. */
export function isTyping(target: EventTarget | null): boolean {
  if (!target || typeof (target as HTMLElement).tagName !== "string") return false;
  const el = target as HTMLElement;
  const tag = el.tagName.toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select" || el.isContentEditable === true;
}

export function shortcutFor(e: KeyLike, typing: boolean): ShortcutAction | null {
  if (e.key === "Escape") return "escape";
  if (typing || e.ctrlKey || e.metaKey || e.altKey) return null;
  switch (e.key) {
    case "/":
      return "search";
    case "n":
      return "new";
    case "j":
    case "ArrowDown":
      return "next";
    case "k":
    case "ArrowUp":
      return "prev";
    case "e":
      return "edit";
    case "u":
      return "copy-user";
    case "p":
      return "copy-password";
    default:
      return null;
  }
}

/** Volgende of vorige id in de lijst; zonder selectie begint "volgende" bovenaan. */
export function step(ids: string[], current: string | null, dir: 1 | -1): string | null {
  if (!ids.length) return null;
  const at = current ? ids.indexOf(current) : -1;
  if (at < 0) return dir === 1 ? ids[0] : ids[ids.length - 1];
  return ids[Math.min(ids.length - 1, Math.max(0, at + dir))];
}
