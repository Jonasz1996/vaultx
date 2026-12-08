// Twee teksten regel per regel vergelijken (Configs-kluis backlog 122/151, notities backlog 158).
// Geen afhankelijkheden: de webkluis rekent het verschil zelf uit, de server ziet enkel versleutelde
// inhoud.

export type DiffLine = { kind: "same" | "add" | "del"; text: string; old?: number; new?: number };

/**
 * Regel per regel vergelijken (langste gemeenschappelijke deelrij). Null als beide samen te
 * groot zijn om in de browser te vergelijken (meer dan ~4 miljoen cellen).
 */
export function lineDiff(before: string, after: string): DiffLine[] | null {
  // Een leeg bestand heeft geen regels (zoals git diff), niet één lege regel.
  const a = before === "" ? [] : before.split("\n");
  const b = after === "" ? [] : after.split("\n");
  // Gelijke begin- en eindstukken eerst wegnemen: meestal verandert er maar een paar regels.
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start++;
  let endA = a.length;
  let endB = b.length;
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA--;
    endB--;
  }
  const n = endA - start;
  const m = endB - start;
  if (n * m > 4_000_000) return null;
  // lcs[i][j] = lengte van de LGD van a[start+i..endA) en b[start+j..endB)
  const width = m + 1;
  const lcs = new Uint32Array((n + 1) * width);
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      lcs[i * width + j] =
        a[start + i] === b[start + j]
          ? lcs[(i + 1) * width + j + 1] + 1
          : Math.max(lcs[(i + 1) * width + j], lcs[i * width + j + 1]);
    }
  }
  const out: DiffLine[] = [];
  for (let k = 0; k < start; k++) out.push({ kind: "same", text: a[k], old: k + 1, new: k + 1 });
  let i = 0;
  let j = 0;
  while (i < n || j < m) {
    if (i < n && j < m && a[start + i] === b[start + j]) {
      out.push({ kind: "same", text: a[start + i], old: start + i + 1, new: start + j + 1 });
      i++;
      j++;
    } else if (i < n && (j >= m || lcs[(i + 1) * width + j] >= lcs[i * width + j + 1])) {
      // Bij gelijke keuze eerst wat weg is, dan wat erbij kwam (zoals git diff).
      out.push({ kind: "del", text: a[start + i], old: start + i + 1 });
      i++;
    } else {
      out.push({ kind: "add", text: b[start + j], new: start + j + 1 });
      j++;
    }
  }
  for (let k = 0; k < a.length - endA; k++) {
    out.push({ kind: "same", text: a[endA + k], old: endA + k + 1, new: endB + k + 1 });
  }
  return out;
}

/** Enkel de gewijzigde regels met `context` regels ervoor en erna; de rest wordt "…". */
export function diffHunks(lines: DiffLine[], context = 3): (DiffLine | { kind: "gap"; count: number })[] {
  const keep = new Array<boolean>(lines.length).fill(false);
  lines.forEach((l, i) => {
    if (l.kind === "same") return;
    for (let k = Math.max(0, i - context); k <= Math.min(lines.length - 1, i + context); k++) keep[k] = true;
  });
  const out: (DiffLine | { kind: "gap"; count: number })[] = [];
  let gap = 0;
  lines.forEach((l, i) => {
    if (keep[i]) {
      if (gap) out.push({ kind: "gap", count: gap });
      gap = 0;
      out.push(l);
    } else gap++;
  });
  if (gap) out.push({ kind: "gap", count: gap });
  return out;
}
