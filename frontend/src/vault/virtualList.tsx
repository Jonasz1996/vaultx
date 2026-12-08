/**
 * Lange lijsten in de webkluis (backlog 190): enkel de rijen in beeld, plus wat marge.
 *
 * Vanaf {@link VIRTUAL_FROM} rijen rendert de lijst een venster; daarboven en daaronder staat een
 * lege rij (aria-hidden) van de juiste hoogte, zodat de scrollbalk klopt. Elke rij is dan even hoog
 * (de hoogste gerenderde rij, opnieuw gemeten na elke render). Schermlezers horen de plaats in de
 * hele lijst via aria-setsize en aria-posinset. Korter: alles in de DOM, zoals vroeger, zodat
 * zoeken in de pagina (Ctrl+F) en een schermlezer alles vinden.
 *
 * Scrollen rendert enkel deze lijst opnieuw, niet de pagina eromheen, en pas als het zichtbare deel
 * bijna buiten het venster valt.
 */
import { useImperativeHandle, useLayoutEffect, useRef, useState, type ReactNode, type Ref } from "react";

/** Vanaf zoveel rijen virtueel. */
export const VIRTUAL_FROM = 150;
/** Rijen boven en onder het beeld die toch gerenderd worden. */
export const OVERSCAN = 15;
/** Opnieuw renderen zodra het beeld minder dan zoveel rijen van de rand van het venster komt. */
const MARGIN = 5;
/** Hoogte van een rij tot ze gemeten is. */
const ROW_GUESS = 52;
/** Hoogte van het beeld tot de lijst in de pagina staat. */
const VIEW_GUESS = 900;

export interface RowWindow {
  start: number;
  end: number;
  before: number;
  after: number;
}

/** Welke rijen [start, end) renderen bij deze scrollpositie, en hoeveel ruimte erboven en eronder. */
export function rowWindow(
  count: number,
  rowHeight: number,
  scrollTop: number,
  viewport: number,
  overscan = OVERSCAN,
): RowWindow {
  if (count <= 0 || rowHeight <= 0) return { start: 0, end: 0, before: 0, after: 0 };
  const top = Math.max(0, scrollTop);
  const first = Math.min(count - 1, Math.floor(top / rowHeight));
  const last = Math.min(count, Math.max(first + 1, Math.ceil((top + viewport) / rowHeight)));
  const start = Math.max(0, first - overscan);
  const end = Math.min(count, last + overscan);
  return { start, end, before: start * rowHeight, after: (count - end) * rowHeight };
}

/** Is het zichtbare deel nog ruim binnen het gerenderde venster? Dan hoeft er niets opnieuw. */
export function covered(
  win: RowWindow,
  count: number,
  rowHeight: number,
  scrollTop: number,
  viewport: number,
  margin = MARGIN,
): boolean {
  if (rowHeight <= 0) return true;
  const top = Math.max(0, scrollTop);
  const first = Math.floor(top / rowHeight);
  const last = Math.ceil((top + viewport) / rowHeight);
  const lo = win.start === 0 ? 0 : win.start + margin;
  const hi = win.end >= count ? count : win.end - margin;
  return first >= lo && last <= hi;
}

/** Nieuwe scrollTop zodat rij `index` helemaal in beeld staat, zoals scrollIntoView "nearest". */
export function scrollToShow(index: number, rowHeight: number, scrollTop: number, viewport: number, offset = 0): number {
  const top = offset + index * rowHeight;
  const bottom = top + rowHeight;
  if (top < scrollTop) return top;
  if (bottom > scrollTop + viewport) return Math.max(0, bottom - viewport);
  return scrollTop;
}

export interface VirtualListHandle {
  /** Rij `index` in beeld scrollen en, met `focus` (een selector binnen de rij), de focus erop. */
  reveal(index: number, focus?: string): void;
  /** Terug naar boven (een ander filter of een nieuwe zoekterm). */
  toTop(): void;
}

/** Waar de eerste rij begint in de scrollende lijst (de padding van de lijst). */
function offset(el: HTMLElement): number {
  const first = el.firstElementChild;
  if (!first) return 0;
  return first.getBoundingClientRect().top - el.getBoundingClientRect().top + el.scrollTop;
}

function focusIn(row: Element | null | undefined, selector: string | undefined) {
  if (row && selector) row.querySelector<HTMLElement>(selector)?.focus({ preventScroll: true });
}

export function VirtualList<T>({
  items,
  rowKey,
  renderRow,
  className,
  rowClassName,
  measure,
  ref,
}: {
  items: readonly T[];
  rowKey: (item: T) => string;
  renderRow: (item: T, index: number) => ReactNode;
  className: string;
  rowClassName: string;
  /** Selector binnen een rij waarvan de hoogte telt (bv. de hoofdknop). */
  measure: string;
  ref?: Ref<VirtualListHandle>;
}) {
  const listRef = useRef<HTMLUListElement>(null);
  const [view, setView] = useState({ top: 0, height: 0 });
  const [rowHeight, setRowHeight] = useState(ROW_GUESS);
  const count = items.length;
  const on = count >= VIRTUAL_FROM;
  const win = on
    ? rowWindow(count, rowHeight, view.top, view.height || VIEW_GUESS)
    : { start: 0, end: count, before: 0, after: 0 };
  const latest = useRef({ win, count, rowHeight, on, items, rowKey });
  latest.current = { win, count, rowHeight, on, items, rowKey };
  // Focus voor een rij die pas na de volgende render in de DOM staat.
  const pendingFocus = useRef<{ index: number; selector: string } | null>(null);

  useImperativeHandle(
    ref,
    () => ({
      reveal(index: number, focus?: string) {
        const el = listRef.current;
        if (!el) return;
        const { on: virtual, rowHeight: h } = latest.current;
        if (!virtual) {
          const row = el.children[index];
          row?.scrollIntoView({ block: "nearest" });
          focusIn(row, focus);
          return;
        }
        const next = scrollToShow(index, h, el.scrollTop, el.clientHeight, offset(el));
        if (next !== el.scrollTop) el.scrollTop = next;
        pendingFocus.current = focus ? { index, selector: focus } : null;
        // Altijd een nieuw object: de lijst rendert opnieuw en zet daarna de focus.
        setView({ top: el.scrollTop - offset(el), height: el.clientHeight });
      },
      toTop() {
        const el = listRef.current;
        if (!el) return;
        el.scrollTop = 0;
        setView((v) => (v.top === 0 ? v : { top: 0, height: el.clientHeight }));
      },
    }),
    [],
  );

  // Hoogte van het beeld volgen (venster groter of kleiner).
  useLayoutEffect(() => {
    const el = listRef.current;
    if (!el || !on) return;
    setView((v) => (v.height === el.clientHeight ? v : { ...v, height: el.clientHeight }));
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setView((v) => (v.height === el.clientHeight ? v : { ...v, height: el.clientHeight })));
    ro.observe(el);
    return () => ro.disconnect();
  }, [on]);

  useLayoutEffect(() => {
    const p = pendingFocus.current;
    const el = listRef.current;
    if (!p || !el) return;
    pendingFocus.current = null;
    const { items: all, rowKey: keyOf } = latest.current;
    if (p.index >= all.length) return;
    focusIn(el.querySelector(`[data-item="${CSS.escape(keyOf(all[p.index]))}"]`), p.selector);
  });

  // Rijhoogte: de hoogste natuurlijke hoogte van wat er nu staat; elke rij krijgt die hoogte.
  useLayoutEffect(() => {
    const el = listRef.current;
    if (!el || !on) return;
    let h = 0;
    el.querySelectorAll<HTMLElement>(measure).forEach((n) => {
      h = Math.max(h, n.offsetHeight);
    });
    if (h > 0 && Math.abs(h - rowHeight) >= 1) setRowHeight(h);
    // Opnieuw meten zodra er andere rijen staan (ander venster, andere items).
  }, [on, measure, rowHeight, items, win.start, win.end]);

  const onScroll = () => {
    const el = listRef.current;
    const cur = latest.current;
    if (!el || !cur.on) return;
    const top = el.scrollTop - offset(el);
    if (covered(cur.win, cur.count, cur.rowHeight, top, el.clientHeight)) return;
    setView({ top, height: el.clientHeight });
  };

  const rows: ReactNode[] = [];
  for (let index = win.start; index < win.end; index++) {
    const item = items[index];
    const key = rowKey(item);
    rows.push(
      <li
        key={key}
        className={rowClassName}
        data-item={key}
        style={on ? { height: rowHeight } : undefined}
        aria-setsize={on ? count : undefined}
        aria-posinset={on ? index + 1 : undefined}
      >
        {renderRow(item, index)}
      </li>,
    );
  }
  return (
    <ul className={on ? `${className} wv-virtual` : className} ref={listRef} onScroll={on ? onScroll : undefined}>
      {on && <li aria-hidden="true" className="wv-spacer" style={{ height: win.before }} />}
      {rows}
      {on && <li aria-hidden="true" className="wv-spacer" style={{ height: win.after }} />}
    </ul>
  );
}
