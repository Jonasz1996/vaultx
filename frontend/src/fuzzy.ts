// Vage zoekscore voor snelkiezers en suggesties (Notities, Configs-kluis): exact > begint met >
// bevat > letters in volgorde. -1 = geen treffer.

const norm = (s: string) => s.trim().toLowerCase();

/** Eenvoudige fuzzy match voor de snelkiezer: letters in volgorde, hogere score is beter. */
export function fuzzyScore(text: string, query: string): number {
  const t = norm(text);
  const q = norm(query);
  if (!q) return 1;
  if (t === q) return 1000;
  if (t.startsWith(q)) return 500 - t.length;
  if (t.includes(q)) return 300 - t.indexOf(q);
  let ti = 0;
  let score = 0;
  for (const ch of q) {
    const found = t.indexOf(ch, ti);
    if (found < 0) return -1;
    score += found === ti ? 3 : 1;
    ti = found + 1;
  }
  return score;
}
