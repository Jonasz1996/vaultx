// Commandopalet van Notities (Ctrl+P), zoals het kernplugin *Command palette* van Obsidian: alle
// acties in één lijst, op naam te zoeken. Recent gebruikte commando's staan bovenaan; daarvoor bewaart
// de browser enkel hun id's (zoals "note:new" of "template:<notitie-id>"), nooit titels of inhoud.
import { recentStore } from "../recent";
import { fuzzyScore } from "../fuzzy";

export interface Command {
  /** Vast id, bv. `note:new`; voor recent gebruikt. */
  id: string;
  /** Naam zoals in de lijst, bv. "Nieuwe notitie" of "Sjabloon invoegen: Dagnotitie". */
  name: string;
  /** Sneltoets om te tonen, bv. "Ctrl+O". */
  hotkey?: string;
  run: () => void;
}

const store = recentStore("vaultx.notes.commands", 10);

export function loadRecentCommands(): string[] {
  return store.load();
}

export function pushRecentCommand(id: string, list: string[] = loadRecentCommands()): string[] {
  return store.push(id, list);
}

export interface RankedCommand {
  command: Command;
  recent: boolean;
}

/**
 * Wat het palet toont. Zonder zoekterm: eerst de recent gebruikte (nieuwste eerst), dan de rest in
 * de volgorde van de lijst. Met een zoekterm: de beste treffers op naam (alle woorden moeten
 * voorkomen, in elke volgorde); bij gelijke score gaat een recent gebruikt commando voor.
 */
export function rankCommands(commands: Command[], query: string, recent: string[]): RankedCommand[] {
  const rank = new Map(recent.map((id, i) => [id, i]));
  const order = (c: Command) => rank.get(c.id) ?? recent.length;
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) {
    return commands
      .map((command, i) => ({ command, i, r: order(command) }))
      .sort((a, b) => a.r - b.r || a.i - b.i)
      .map(({ command, r }) => ({ command, recent: r < recent.length }));
  }
  const whole = query.trim();
  return commands
    .map((command, i) => {
      const name = command.name.toLowerCase();
      // Elk woord apart (zodat "sjabloon dag" "Sjabloon invoegen: Dagnotitie" vindt), plus de hele term.
      const scores = words.map((w) => (name.includes(w) ? 300 - name.indexOf(w) : fuzzyScore(name, w)));
      const score = scores.some((s) => s < 0) ? -1 : Math.max(fuzzyScore(command.name, whole), 0) + scores.reduce((a, b) => a + b, 0);
      return { command, i, score, r: order(command) };
    })
    .filter((x) => x.score >= 0)
    .sort((a, b) => b.score - a.score || a.r - b.r || a.i - b.i)
    .map(({ command, r }) => ({ command, recent: r < recent.length }));
}

/**
 * Titel voor een notitie uit een selectie (*Selectie naar nieuwe notitie*): de eerste kop, anders de
 * eerste regel met tekst, zonder Markdown-tekens en tekens die in een titel niet mogen, hoogstens 60
 * tekens (op een woordgrens).
 */
export function titleFromSelection(text: string): string {
  const lines = text.split("\n").map((l) => l.trim()).filter(Boolean);
  const heading = lines.find((l) => /^#{1,6}\s/.test(l));
  const first = (heading ?? lines[0] ?? "")
    .replace(/^#{1,6}\s+/, "")
    .replace(/^(?:[-*+]|\d+[.)])\s+(?:\[.\]\s+)?/, "")
    .replace(/^>\s*(?:\[![^\]]*\][-+]?\s*)?/, "")
    .replace(/\[\[([^\]|]*\|)?([^\]]*)\]\]/g, "$2")
    .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/[*_`~=]|%%/g, "")
    .replace(/[\\/:#^[\]|]/g, " ")
    .replace(/\s+/g, " ")
    .trim();
  if (first.length <= 60) return first;
  const cut = first.slice(0, 60);
  const space = cut.lastIndexOf(" ");
  return (space > 30 ? cut.slice(0, space) : cut).trim();
}

/** Willekeurige notitie (kernplugin *Random note*): niet de open notitie, tenzij er geen andere is. */
export function randomNote<T extends { id: string }>(notes: T[], currentId: string | null, random = Math.random): T | null {
  const others = notes.filter((n) => n.id !== currentId);
  const pool = others.length ? others : notes;
  if (!pool.length) return null;
  return pool[Math.min(pool.length - 1, Math.floor(random() * pool.length))];
}
