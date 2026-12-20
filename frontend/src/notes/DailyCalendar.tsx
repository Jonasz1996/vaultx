// Notities > Kalender (backlog 239, plugin dagnotitie), zoals de plugin Calendar van Obsidian: een maand met
// een stip op elke dag met een dagnotitie. Een klik (of Enter) opent die dag. Bestaat ze nog niet, dan vraagt
// de kalender eerst of ze gemaakt mag worden (zoals Calendar standaard doet), met het sjabloon van "Vandaag".
// Met het toetsenbord zoals een datumkiezer: pijltjes per dag en week, Home/End, PageUp/PageDown per maand.

import { type KeyboardEvent, useEffect, useId, useMemo, useRef, useState } from "react";
import { type DailySettings, dailyTarget } from "./daily";
import {
  addMonths,
  dayKey,
  dayLabel,
  dayName,
  dayOnly,
  daysWithNote,
  monthGrid,
  months,
  moveDay,
  sameDay,
  sameMonth,
  weekdays,
  weekdaysMin,
} from "./calendar";
import { t } from "../i18n";

export function DailyCalendar({
  id,
  settings,
  paths,
  activePath,
  onOpen,
}: {
  id?: string;
  settings: DailySettings;
  /** Alle notities als map/titel in kleine letters. */
  paths: ReadonlySet<string>;
  /** De open notitie (map/titel, kleine letters): die dag is gemarkeerd, zoals in Obsidian. */
  activePath?: string | null;
  /** Opent de dagnotitie van die dag, of maakt ze (zoals "Vandaag"). */
  onOpen: (day: Date) => void;
}) {
  const today = dayOnly(new Date());
  const [focus, setFocus] = useState(today);
  // De dag zonder dagnotitie waarvoor de kalender vraagt of ze gemaakt mag worden.
  const [ask, setAsk] = useState<Date | null>(null);
  const monthStart = new Date(focus.getFullYear(), focus.getMonth(), 1).getTime();
  const grid = useMemo(() => monthGrid(new Date(monthStart)), [monthStart]);
  const withNote = useMemo(() => daysWithNote(grid, settings, paths), [grid, settings, paths]);
  const gridRef = useRef<HTMLTableElement>(null);
  const makeRef = useRef<HTMLButtonElement>(null);
  // Na een toets of na de vraag hoort de focus op de dag in het raster (ook na een andere maand: die tekent eerst).
  const [refocus, setRefocus] = useState(0);
  const labelId = useId();
  const askId = useId();

  useEffect(() => {
    if (refocus) gridRef.current?.querySelector<HTMLButtonElement>('button[tabindex="0"]')?.focus();
  }, [refocus]);
  useEffect(() => {
    if (ask) makeRef.current?.focus();
  }, [ask]);

  const backToGrid = () => setRefocus((n) => n + 1);

  const onKeyDown = (e: KeyboardEvent<HTMLTableElement>) => {
    if (!(e.target instanceof HTMLButtonElement) || e.altKey || e.ctrlKey || e.metaKey) return;
    const next = moveDay(focus, e.key);
    if (!next) return;
    e.preventDefault();
    setAsk(null);
    setFocus(next);
    backToGrid();
  };

  const pick = (day: Date, has: boolean) => {
    setFocus(day);
    if (has) {
      setAsk(null);
      onOpen(day);
    } else setAsk(day);
  };

  const answer = (make: boolean) => {
    const day = ask;
    setAsk(null);
    backToGrid();
    if (make && day) onOpen(day);
  };

  const activeKey = useMemo(() => {
    if (!activePath) return null;
    const day = grid.flat().find((d) => dailyTarget(settings, d).path.toLowerCase() === activePath);
    return day ? dayKey(day) : null;
  }, [grid, settings, activePath]);

  const go = (d: Date) => {
    setAsk(null);
    setFocus(d);
  };

  return (
    <section id={id} className="daily-cal" aria-label={t("notesUi.dailyCalendar.calendarWithDailyNotes")}>
      <div className="daily-cal-head">
        <button type="button" className="btn btn-ghost" aria-label={t("notesUi.dailyCalendar.previousMonth")} onClick={() => go(addMonths(focus, -1))}>
          ‹
        </button>
        <span id={labelId} className="daily-cal-month" aria-live="polite">
          {months()[focus.getMonth()]} {focus.getFullYear()}
        </span>
        <button type="button" className="btn btn-ghost" aria-label={t("notesUi.dailyCalendar.nextMonth")} onClick={() => go(addMonths(focus, 1))}>
          ›
        </button>
      </div>
      <table role="grid" className="daily-cal-grid" aria-labelledby={labelId} ref={gridRef} onKeyDown={onKeyDown}>
        <thead>
          <tr>
            {weekdaysMin().map((d, i) => (
              <th key={d} scope="col" abbr={weekdays()[i]}>
                {d}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {grid.map((week) => (
            <tr key={dayKey(week[0])}>
              {week.map((day) => {
                const key = dayKey(day);
                const has = withNote.has(key);
                const cls = [
                  "daily-cal-day",
                  day.getMonth() !== focus.getMonth() && "other-month",
                  sameDay(day, today) && "today",
                  key === activeKey && "active",
                  has && "has-note",
                ]
                  .filter(Boolean)
                  .join(" ");
                return (
                  <td key={key}>
                    <button
                      type="button"
                      className={cls}
                      tabIndex={sameDay(day, focus) ? 0 : -1}
                      aria-label={dayLabel(day, has) + (key === activeKey ? t("notesUi.dailyCalendar.openNow") : "")}
                      aria-current={sameDay(day, today) ? "date" : undefined}
                      onClick={() => pick(day, has)}
                    >
                      {day.getDate()}
                      {has && <span className="daily-cal-dot" aria-hidden="true" />}
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {!sameMonth(focus, today) && (
        <button type="button" className="btn-link daily-cal-now" onClick={() => go(today)}>
          {t("notesUi.dailyCalendar.backToThisMonth")}
        </button>
      )}
      {ask && (
        <div
          className="daily-cal-ask"
          role="group"
          aria-labelledby={askId}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              e.preventDefault();
              e.stopPropagation();
              answer(false);
            }
          }}
        >
          <p id={askId} className="small">
            {t("notesUi.dailyCalendar.noDailyNoteYetFor")} {dayName(ask)}{t("notesUi.dailyCalendar.createIt")}
          </p>
          <div className="daily-cal-ask-actions">
            <button type="button" ref={makeRef} className="btn btn-primary small" onClick={() => answer(true)}>
              {t("notesUi.dailyCalendar.create")}
            </button>
            <button type="button" className="btn small" onClick={() => answer(false)}>
              {t("notesUi.dailyCalendar.cancel")}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
