// Links > Selecteren (backlog 210): welke links aangevinkt zijn, met Shift-klik voor een reeks zoals in
// een bestandsbeheerder.

/**
 * De nieuwe selectie na een klik op `id`. Zonder Shift wisselt enkel die link. Met Shift en een vorige
 * klik (`anchor`) in dezelfde lijst krijgt de hele reeks tussen beide de stand die `id` nu krijgt:
 * aanvinken als `id` uit stond, anders uitvinken. Staat het anker niet (meer) in de lijst, dan geldt
 * de klik als gewone klik.
 */
export function toggleSelection(
  order: readonly string[],
  current: ReadonlySet<string>,
  id: string,
  anchor: string | null,
  shift: boolean,
): Set<string> {
  const next = new Set(current);
  const on = !current.has(id);
  const from = shift && anchor !== null ? order.indexOf(anchor) : -1;
  const to = order.indexOf(id);
  if (from < 0 || to < 0) {
    if (on) next.add(id);
    else next.delete(id);
    return next;
  }
  const [a, b] = from <= to ? [from, to] : [to, from];
  for (const linkId of order.slice(a, b + 1)) {
    if (on) next.add(linkId);
    else next.delete(linkId);
  }
  return next;
}

/** Enkel wat nog in de lijst staat: na verwijderen of een ander filter blijft er niets onzichtbaars aangevinkt. */
export function keepVisible(current: ReadonlySet<string>, order: readonly string[]): Set<string> {
  const visible = new Set(order);
  return new Set([...current].filter((id) => visible.has(id)));
}

/** "tag, nog een tag, #derde" -> ["tag", "nog een tag", "derde"]: zoals de server tags opschoont. */
export function parseTags(text: string): string[] {
  const out: string[] = [];
  for (const raw of text.split(",")) {
    const tag = raw.split(/\s+/).filter(Boolean).join(" ").replace(/^#+/, "").slice(0, 100);
    if (tag && !out.includes(tag)) out.push(tag);
  }
  return out;
}
