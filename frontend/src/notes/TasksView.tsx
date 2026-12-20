// Takenoverzicht over alle notities, zoals de Obsidian-plugin Tasks: te laat, vandaag, komende
// week, later, zonder datum en recent gedaan. Afvinken en toevoegen schrijft in de notitie zelf.

import { useMemo, useState } from "react";
import { BUCKETS, PRIORITIES, bucketOf, type Bucket, type Task } from "./tasks";
import { t as tx } from "../i18n";

interface Props {
  tasks: Task[];
  today: string;
  inbox: string;
  onToggle: (t: Task) => void;
  onOpen: (noteId: string) => void;
  onAdd: (text: string, opts: { due?: string; priority?: number; recurrence?: string }) => Promise<void>;
}

export function TasksView({ tasks, today, inbox, onToggle, onOpen, onAdd }: Props) {
  const [filter, setFilter] = useState("");
  const [text, setText] = useState("");
  const [due, setDue] = useState("");
  const [priority, setPriority] = useState(3);
  const [recurrence, setRecurrence] = useState("");
  const [busy, setBusy] = useState(false);

  const buckets = useMemo(() => {
    const q = filter.trim().toLowerCase().replace(/^#/, "");
    const out = new Map<Bucket, Task[]>(BUCKETS.map((b) => [b.key, []]));
    for (const t of tasks) {
      if (q && !`${t.description} ${t.tags.join(" ")} ${t.folder}/${t.noteTitle}`.toLowerCase().includes(q)) continue;
      const b = bucketOf(t, today);
      if (b) out.get(b)!.push(t);
    }
    for (const list of out.values())
      list.sort(
        (a, b) =>
          (a.due ?? a.scheduled ?? "9999").localeCompare(b.due ?? b.scheduled ?? "9999") || a.priority - b.priority,
      );
    return out;
  }, [tasks, filter, today]);

  const open = tasks.filter((t) => t.status === "todo" || t.status === "doing").length;

  return (
    <div className="tasks-page">
      <h2>Taken</h2>
      <p className="muted small">
        {tx("notesUi.tasksView.all")} <code>- [ ]</code>{tx("notesUi.tasksView.tasksFromYourNotes")}{open} {tx("notesUi.tasksView.openPutDatesAndPriority")} <code>📅 2026-12-05</code> (deadline), <code>⏳</code> ({tx("notesUi.tasksView.scheduled")}), <code>🛫</code>{" "}
        (start), <code>⏫</code> ({tx("notesUi.tasksView.high")}), <code>🔁 every week</code> {tx("notesUi.tasksView.repeatA")} <code>```tasks</code>{tx("notesUi.tasksView.blockInANoteShows")}
      </p>
      <form
        className="tasks-add"
        onSubmit={(e) => {
          e.preventDefault();
          if (!text.trim()) return;
          setBusy(true);
          void onAdd(text, { due: due || undefined, priority, recurrence: recurrence || undefined })
            .then(() => {
              setText("");
              setRecurrence("");
            })
            .finally(() => setBusy(false));
        }}
      >
        <input
          aria-label={tx("notesUi.tasksView.newTask")}
          placeholder={tx("notesUi.tasksView.newTaskGoesIntoInbox", { inbox })}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
        <input type="date" aria-label="Deadline" value={due} onChange={(e) => setDue(e.target.value)} />
        <select aria-label={tx("notesUi.tasksView.priority")} value={priority} onChange={(e) => setPriority(Number(e.target.value))}>
          {PRIORITIES.map((p) => (
            <option key={p.rank} value={p.rank}>
              {p.emoji ? `${p.emoji} ` : ""}
              {p.label}
            </option>
          ))}
        </select>
        <select aria-label={tx("notesUi.tasksView.repeat")} value={recurrence} onChange={(e) => setRecurrence(e.target.value)}>
          <option value="">{tx("notesUi.tasksView.donTRepeat")}</option>
          <option value="every day">{tx("notesUi.tasksView.everyDay")}</option>
          <option value="every weekday">{tx("notesUi.tasksView.everyWeekday")}</option>
          <option value="every week">{tx("notesUi.tasksView.everyWeek")}</option>
          <option value="every month">{tx("notesUi.tasksView.everyMonth")}</option>
          <option value="every year">{tx("notesUi.tasksView.everyYear")}</option>
        </select>
        <button className="btn btn-primary" disabled={busy || !text.trim()}>
          {tx("notesUi.tasksView.add")}
        </button>
      </form>
      <input
        className="tasks-filter"
        type="search"
        placeholder={tx("notesUi.tasksView.filterByTextTagOr")}
        value={filter}
        onChange={(e) => setFilter(e.target.value)}
      />
      {BUCKETS.map((b) => {
        const list = buckets.get(b.key)!;
        if (!list.length) return null;
        return (
          <section key={b.key} className={`tasks-bucket tasks-${b.key}`}>
            <h3>
              {b.label} <span className="muted small">{list.length}</span>
            </h3>
            <ul className="task-list">
              {list.map((t) => {
                const done = t.status === "done" || t.status === "cancelled";
                const p = PRIORITIES.find((x) => x.rank === t.priority);
                return (
                  <li key={`${t.noteId}:${t.line}`} className={`task-item${done ? " task-done" : ""}`}>
                    <input type="checkbox" checked={done} onChange={() => onToggle(t)} aria-label={t.description} />{" "}
                    <span className="task-desc">{t.description}</span>{" "}
                    <span className="task-meta">
                      {p?.emoji}
                      {t.recurrence && ` 🔁 ${t.recurrence}`}
                      {t.start && ` 🛫 ${t.start}`}
                      {t.scheduled && ` ⏳ ${t.scheduled}`}
                      {t.due && ` 📅 ${t.due}`}
                      {t.done && ` ✅ ${t.done}`}
                    </span>{" "}
                    <a className="wikilink task-source" onClick={() => onOpen(t.noteId)}>
                      {t.folder ? `${t.folder}/` : ""}
                      {t.noteTitle}
                    </a>
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}
      {!tasks.length && (
        <p className="muted">
          {tx("notesUi.tasksView.noTasksYetTypeA")} <code>{tx("notesUi.tasksView.doSomething")}</code> {tx("notesUi.tasksView.inANote")}
        </p>
      )}
    </div>
  );
}
