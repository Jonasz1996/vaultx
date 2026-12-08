import {
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type MouseEvent,
  type PointerEvent,
} from "react";
import {
  addCard,
  archiveCard,
  boardIndent,
  cardMarkdown,
  editCard,
  moveCard,
  parseKanban,
  removeCard,
  toggleCard,
  toggleTaskLine,
  type CardRef,
  type KanbanCard,
  type KanbanLane,
} from "./kanban";
import { renderNote, type RenderContext } from "./markdown";
import { taskLines } from "./model";

/**
 * Een Obsidian Kanban-bord in Notities (backlog 191, plugin `kanban`). Laadt apart (import()),
 * pas als een notitie een bord is. Elke wijziging gaat als nieuwe Markdown naar `onChange`.
 */
export interface KanbanProps {
  body: string;
  ctx: RenderContext;
  onChange: (body: string) => void;
  /** Klik in een kaart (link, tag, bijlage, geheim): zoals in de weergave van een notitie. */
  onContentClick: (e: MouseEvent<HTMLDivElement>) => void;
  /** Toon de notitie als Markdown, met de cursor op deze regel. */
  onMarkdown: (line: number) => void;
}

interface Spot {
  lane: number;
  index: number;
}

interface Press extends Spot {
  x: number;
  y: number;
  dx: number;
  dy: number;
  width: number;
  moved: boolean;
  target: Spot | null;
}

interface Drag extends Spot {
  x: number;
  y: number;
  dx: number;
  dy: number;
  width: number;
  target: Spot | null;
}

/** Eerste regel van een kaart, zonder opmaaktekens: voor labels en meldingen. */
function label(text: string): string {
  const first = text.split("\n")[0].replace(/[*_`[\]#=~|]/g, "").replace(/\s+\^[\w-]+$/, "").trim();
  return first.length > 60 ? `${first.slice(0, 57)}…` : first || "lege kaart";
}

const laneName = (lane: KanbanLane) => lane.title || "(zonder titel)";

export default function KanbanBoard({ body, ctx, onChange, onContentClick, onMarkdown }: KanbanProps) {
  const board = useMemo(() => parseKanban(body), [body]);
  const indent = useMemo(() => boardIndent(board), [board]);
  const ids = useId();
  const [drag, setDrag] = useState<Drag | null>(null);
  const press = useRef<Press | null>(null);
  const [menu, setMenu] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [adding, setAdding] = useState<number | null>(null);
  const [live, setLive] = useState("");
  const focusKey = useRef<string | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const lanesEl = useRef<HTMLDivElement>(null);

  const s = board.settings;
  const laneWidth = typeof s["lane-width"] === "number" && s["lane-width"] >= 160 ? Math.min(s["lane-width"], 600) : 272;
  const hideCount = s["hide-card-count"] === true;
  const insertTop = typeof s["new-card-insertion-method"] === "string" && s["new-card-insertion-method"].startsWith("prepend");

  // Markdown per kaarttekst; dezelfde tekst wordt maar één keer opgemaakt.
  const html = useMemo(() => {
    const out = new Map<string, string>();
    for (const lane of [...board.lanes, ...(board.archive ? [board.archive] : [])]) {
      for (const c of lane.cards) if (!out.has(c.text)) out.set(c.text, renderNote(cardMarkdown(c.text), ctx).html);
    }
    return out;
  }, [board, ctx]);

  // Na een verplaatsing met het toetsenbord: de focus volgt de kaart.
  useLayoutEffect(() => {
    const k = focusKey.current;
    if (!k) return;
    focusKey.current = null;
    root.current?.querySelector<HTMLElement>(`[data-card="${k}"]`)?.focus();
  }, [board, editing]);

  const ref = (lane: number, index: number): CardRef => ({ lane: board.lanes[lane], index });
  // Niets gewijzigd = niets bewaren (anders een nieuwe versie met dezelfde tekst).
  const change = (next: string) => {
    if (next !== body) onChange(next);
  };

  const move = (from: Spot, to: Spot, focus: boolean) => {
    const src = board.lanes[from.lane];
    const dst = board.lanes[to.lane];
    const card = src?.cards[from.index];
    if (!card || !dst) return;
    const next = moveCard(body, ref(from.lane, from.index), ref(to.lane, to.index));
    if (next === body) return;
    const same = from.lane === to.lane;
    const index = same && to.index > from.index ? to.index - 1 : to.index;
    const count = dst.cards.length + (same ? 0 : 1);
    if (focus) focusKey.current = `${to.lane}:${index}`;
    change(next);
    const ticked = !same && dst.complete ? " en is afgevinkt" : "";
    setLive(`${label(card.text)} staat nu in ${laneName(dst)}, plaats ${index + 1} van ${count}${ticked}.`);
  };

  const toggle = (lane: number, index: number) => {
    const card = board.lanes[lane].cards[index];
    change(toggleCard(body, ref(lane, index)));
    setLive(`${label(card.text)} ${card.checked ? "niet meer afgevinkt" : "afgevinkt"}.`);
  };

  // ------------------------------------------------------------ slepen met muis, pen of vinger

  /** Kolom en plaats onder de wijzer (in de kaarten zoals ze nu staan, de gesleepte inbegrepen). */
  const targetAt = (x: number, y: number, p: Spot): Spot | null => {
    const lanes = [...(lanesEl.current?.querySelectorAll<HTMLElement>(":scope > .kanban-lane") ?? [])];
    if (!lanes.length) return null;
    let best = 0;
    let dist = Infinity;
    lanes.forEach((el, i) => {
      const r = el.getBoundingClientRect();
      const d = x < r.left ? r.left - x : x > r.right ? x - r.right : 0;
      if (d < dist) {
        dist = d;
        best = i;
      }
    });
    const cards = [...lanes[best].querySelectorAll<HTMLElement>(".kanban-cards > .kanban-card")];
    let index = cards.length;
    for (let k = 0; k < cards.length; k++) {
      if (best === p.lane && k === p.index) continue;
      const r = cards[k].getBoundingClientRect();
      if (y < r.top + r.height / 2) {
        index = k;
        break;
      }
    }
    return { lane: best, index };
  };

  const onCardPointerDown = (e: PointerEvent<HTMLLIElement>, lane: number, index: number) => {
    if (e.button !== 0 || editing !== null) return;
    // Links, vinkjes en knoppen in een kaart blijven gewoon werken.
    if ((e.target as HTMLElement).closest("a, button, input, textarea, select, summary, label, .secret")) return;
    const r = e.currentTarget.getBoundingClientRect();
    press.current = { lane, index, x: e.clientX, y: e.clientY, dx: e.clientX - r.left, dy: e.clientY - r.top, width: r.width, moved: false, target: null };
  };

  const onCardPointerMove = (e: PointerEvent<HTMLLIElement>) => {
    const p = press.current;
    if (!p) return;
    if (!p.moved) {
      if (Math.abs(e.clientX - p.x) + Math.abs(e.clientY - p.y) < 6) return;
      p.moved = true;
      e.currentTarget.setPointerCapture(e.pointerId);
      setMenu(null);
    }
    // Aan de rand van het bord schuift het mee.
    const box = lanesEl.current;
    if (box) {
      const r = box.getBoundingClientRect();
      if (e.clientX < r.left + 48) box.scrollLeft -= 16;
      else if (e.clientX > r.right - 48) box.scrollLeft += 16;
    }
    p.target = targetAt(e.clientX, e.clientY, p);
    setDrag({ lane: p.lane, index: p.index, x: e.clientX, y: e.clientY, dx: p.dx, dy: p.dy, width: p.width, target: p.target });
  };

  const onCardPointerUp = () => {
    const p = press.current;
    press.current = null;
    setDrag(null);
    if (p?.moved && p.target) move(p, p.target, false);
  };

  const cancelDrag = () => {
    press.current = null;
    setDrag(null);
  };

  // ------------------------------------------------------------ toetsenbord

  const focusCard = (lane: number, index: number) => {
    const n = board.lanes[lane]?.cards.length ?? 0;
    if (!n) return;
    root.current?.querySelector<HTMLElement>(`[data-card="${lane}:${Math.max(0, Math.min(index, n - 1))}"]`)?.focus();
  };

  /** Volgende kolom (links of rechts) met kaarten, om de focus naartoe te brengen. */
  const nextLane = (lane: number, step: number, withCards: boolean) => {
    for (let l = lane + step; l >= 0 && l < board.lanes.length; l += step) if (!withCards || board.lanes[l].cards.length) return l;
    return -1;
  };

  const onCardKey = (e: KeyboardEvent<HTMLLIElement>, lane: number, index: number) => {
    if (e.target !== e.currentTarget) return;
    const n = board.lanes[lane].cards.length;
    const key = e.key;
    if (key === "Enter") {
      e.preventDefault();
      setEditing(`${lane}:${index}`);
    } else if (key === " ") {
      e.preventDefault();
      focusKey.current = `${lane}:${index}`;
      toggle(lane, index);
    } else if (e.altKey && (key === "ArrowUp" || key === "ArrowDown")) {
      e.preventDefault();
      if (key === "ArrowUp" && index > 0) move({ lane, index }, { lane, index: index - 1 }, true);
      if (key === "ArrowDown" && index < n - 1) move({ lane, index }, { lane, index: index + 2 }, true);
    } else if (e.altKey && (key === "ArrowLeft" || key === "ArrowRight")) {
      e.preventDefault();
      const to = nextLane(lane, key === "ArrowLeft" ? -1 : 1, false);
      if (to >= 0) move({ lane, index }, { lane: to, index: Math.min(index, board.lanes[to].cards.length) }, true);
    } else if (key === "ArrowUp" || key === "ArrowDown") {
      e.preventDefault();
      focusCard(lane, index + (key === "ArrowUp" ? -1 : 1));
    } else if (key === "ArrowLeft" || key === "ArrowRight") {
      e.preventDefault();
      const to = nextLane(lane, key === "ArrowLeft" ? -1 : 1, true);
      if (to >= 0) focusCard(to, index);
    }
  };

  // ------------------------------------------------------------ acties

  const onBodyClick = (e: MouseEvent<HTMLDivElement>, card: KanbanCard) => {
    const t = e.target as HTMLElement;
    if (t instanceof HTMLInputElement && t.dataset.task !== undefined) {
      // Een taak ín de kaart: de regel in de notitie zelf, niet de n-de taak van de hele notitie.
      e.preventDefault();
      const k = taskLines(card.text)[Number(t.dataset.task)];
      if (k === undefined || card.textStart === null) {
        setLive("Die taak vink je af in de Markdown van de notitie.");
        return;
      }
      change(toggleTaskLine(body, card.textStart + k));
      return;
    }
    onContentClick(e);
  };

  const saveEdit = (lane: number, index: number, text: string) => {
    focusKey.current = `${lane}:${index}`;
    setEditing(null);
    change(editCard(body, ref(lane, index), text, indent));
  };

  const act = (what: string, lane: number, index: number) => {
    setMenu(null);
    const card = board.lanes[lane].cards[index];
    const left = board.lanes[lane].cards.length - 1;
    if (what === "edit") setEditing(`${lane}:${index}`);
    else if (what === "up") move({ lane, index }, { lane, index: index - 1 }, true);
    else if (what === "down") move({ lane, index }, { lane, index: index + 2 }, true);
    else if (what.startsWith("to:")) move({ lane, index }, { lane: Number(what.slice(3)), index: board.lanes[Number(what.slice(3))].cards.length }, true);
    else if (what === "archive" || what === "delete") {
      // De focus gaat naar de kaart die nu op die plaats staat (of de vorige).
      focusKey.current = left > 0 ? `${lane}:${Math.min(index, left - 1)}` : null;
      if (what === "archive") {
        change(archiveCard(body, board, ref(lane, index)));
        setLive(`${label(card.text)} staat in het archief.`);
        return;
      }
      change(removeCard(body, ref(lane, index)));
      setLive(`${label(card.text)} verwijderd. De geschiedenis van de notitie heeft ze nog.`);
    } else if (what === "markdown") onMarkdown(card.start);
  };

  // ------------------------------------------------------------ weergave

  const dragged = drag ? board.lanes[drag.lane]?.cards[drag.index] : undefined;

  return (
    <div className="kanban" ref={root} style={{ "--kanban-lane": `${laneWidth}px` } as CSSProperties}>
      <p className="muted small kanban-help">
        Sleep kaarten, of kies ⋯ op een kaart. Met het toetsenbord: pijltjes om te kiezen, Alt+pijltjes om te verplaatsen,
        Enter om te bewerken en spatie om af te vinken.
      </p>
      <div className="kanban-lanes" ref={lanesEl}>
        {board.lanes.map((lane, li) => {
          const over = lane.max > 0 && lane.cards.length > lane.max;
          const dropHere = drag?.target?.lane === li ? drag.target.index : -1;
          return (
            <div key={li} className={`kanban-lane${dropHere >= 0 ? " drop" : ""}`} role="group" aria-labelledby={`${ids}-l${li}`}>
              <header className="kanban-lane-head">
                <h2 id={`${ids}-l${li}`}>{laneName(lane)}</h2>
                {!hideCount && (
                  <span className={`kanban-count${over ? " over" : ""}`} title={lane.max ? `Hoogstens ${lane.max} kaarten` : undefined}>
                    {lane.cards.length}
                    {lane.max > 0 && `/${lane.max}`}
                    <span className="sr-only"> kaarten</span>
                  </span>
                )}
                {lane.complete && (
                  <span className="kanban-complete" title="Kaarten die hier komen, worden afgevinkt">
                    ✓<span className="sr-only"> kaarten die hier komen, worden afgevinkt</span>
                  </span>
                )}
              </header>
              <ul className={`kanban-cards${dropHere === lane.cards.length ? " drop-end" : ""}`}>
                {lane.cards.map((card, ci) => {
                  const key = `${li}:${ci}`;
                  const name = label(card.text);
                  const classes = ["kanban-card"];
                  if (card.checked) classes.push("done");
                  if (drag && drag.lane === li && drag.index === ci) classes.push("dragging");
                  if (dropHere === ci) classes.push("drop-before");
                  return (
                    <li
                      key={key}
                      className={classes.join(" ")}
                      data-card={key}
                      tabIndex={0}
                      onPointerDown={(e) => onCardPointerDown(e, li, ci)}
                      onPointerMove={onCardPointerMove}
                      onPointerUp={onCardPointerUp}
                      onPointerCancel={cancelDrag}
                      onKeyDown={(e) => onCardKey(e, li, ci)}
                      onDoubleClick={(e) => {
                        if (!(e.target as HTMLElement).closest("a, button, input, textarea, .secret")) setEditing(key);
                      }}
                    >
                      {editing === key ? (
                        <CardEditor
                          initial={card.text}
                          label={`Tekst van ${name}`}
                          onSave={(text) => saveEdit(li, ci, text)}
                          onCancel={() => {
                            focusKey.current = key;
                            setEditing(null);
                          }}
                        />
                      ) : (
                        <>
                          <input
                            type="checkbox"
                            className="kanban-check"
                            checked={card.checked}
                            onChange={() => toggle(li, ci)}
                            aria-label={`Afgevinkt: ${name}`}
                          />
                          <div
                            className="kanban-card-body md"
                            onClick={(e) => onBodyClick(e, card)}
                            dangerouslySetInnerHTML={{ __html: html.get(card.text) ?? "" }}
                          />
                          <div
                            className="menu-wrap kanban-card-menu"
                            onBlur={(e) => {
                              if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setMenu((m) => (m === key ? null : m));
                            }}
                            onKeyDown={(e) => {
                              if (e.key === "Escape" && menu === key) {
                                e.stopPropagation();
                                setMenu(null);
                                (e.currentTarget.querySelector("button") as HTMLButtonElement | null)?.focus();
                              }
                            }}
                          >
                            <button
                              className="btn btn-ghost"
                              aria-label={`Acties voor ${name}`}
                              aria-expanded={menu === key}
                              onClick={() => setMenu(menu === key ? null : key)}
                            >
                              ⋯
                            </button>
                            {menu === key && (
                              <div className="menu menu-right">
                                <button className="menu-item" onClick={() => act("edit", li, ci)}>
                                  Bewerken <span className="muted small">Enter</span>
                                </button>
                                {ci > 0 && (
                                  <button className="menu-item" onClick={() => act("up", li, ci)}>
                                    Omhoog <span className="muted small">Alt+↑</span>
                                  </button>
                                )}
                                {ci < lane.cards.length - 1 && (
                                  <button className="menu-item" onClick={() => act("down", li, ci)}>
                                    Omlaag <span className="muted small">Alt+↓</span>
                                  </button>
                                )}
                                {board.lanes.map((other, oi) =>
                                  oi === li ? null : (
                                    <button key={oi} className="menu-item" onClick={() => act(`to:${oi}`, li, ci)}>
                                      Naar {laneName(other)}
                                    </button>
                                  ),
                                )}
                                <button className="menu-item" onClick={() => act("archive", li, ci)}>
                                  Archiveren
                                </button>
                                <button className="menu-item" onClick={() => act("markdown", li, ci)}>
                                  Tonen in Markdown
                                </button>
                                <button className="menu-item btn-danger-text" onClick={() => act("delete", li, ci)}>
                                  Verwijderen
                                </button>
                              </div>
                            )}
                          </div>
                        </>
                      )}
                    </li>
                  );
                })}
              </ul>
              {adding === li ? (
                <AddCard
                  lane={laneName(lane)}
                  onAdd={(text) => {
                    change(addCard(body, lane, text, { top: insertTop, indent }));
                    setLive(`Kaart toegevoegd aan ${laneName(lane)}.`);
                  }}
                  onClose={() => setAdding(null)}
                />
              ) : (
                <button className="btn btn-ghost kanban-add" onClick={() => setAdding(li)}>
                  + Kaart toevoegen<span className="sr-only"> aan {laneName(lane)}</span>
                </button>
              )}
            </div>
          );
        })}
        {board.lanes.length === 0 && (
          <p className="muted">
            Dit bord heeft nog geen kolommen. Kies Bewerken en zet een kop zoals <code>## Te doen</code> met kaarten
            eronder (<code>- [ ] Eerste kaart</code>).
          </p>
        )}
      </div>
      {board.archive && board.archive.cards.length > 0 && (
        <details className="kanban-archive">
          <summary>Archief ({board.archive.cards.length})</summary>
          {/* Kan scrollen: met tabIndex ook met het toetsenbord (axe scrollable-region-focusable). */}
          <ul tabIndex={0} aria-label="Gearchiveerde kaarten">
            {board.archive.cards.map((card, i) => (
              <li key={i} className={card.checked ? "done" : undefined}>
                <div className="md" onClick={onContentClick} dangerouslySetInnerHTML={{ __html: html.get(card.text) ?? "" }} />
              </li>
            ))}
          </ul>
        </details>
      )}
      <div className="sr-only" aria-live="polite">
        {live}
      </div>
      {drag && dragged && (
        <div
          className="kanban-ghost md"
          aria-hidden="true"
          style={{ left: drag.x - drag.dx, top: drag.y - drag.dy, width: drag.width }}
          dangerouslySetInnerHTML={{ __html: html.get(dragged.text) ?? "" }}
        />
      )}
    </div>
  );
}

function CardEditor({ initial, label: name, onSave, onCancel }: { initial: string; label: string; onSave: (text: string) => void; onCancel: () => void }) {
  const [text, setText] = useState(initial);
  const done = useRef(false);
  const finish = (save: boolean) => {
    if (done.current) return;
    done.current = true;
    if (save && text.trim()) onSave(text);
    else onCancel();
  };
  return (
    <textarea
      className="kanban-editor"
      aria-label={name}
      autoFocus
      value={text}
      rows={Math.min(8, Math.max(2, text.split("\n").length))}
      onChange={(e) => setText(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter" && !e.shiftKey) {
          e.preventDefault();
          finish(true);
        } else if (e.key === "Escape") {
          e.preventDefault();
          e.stopPropagation();
          finish(false);
        }
      }}
      onBlur={() => finish(true)}
    />
  );
}

function AddCard({ lane, onAdd, onClose }: { lane: string; onAdd: (text: string) => void; onClose: () => void }) {
  const [text, setText] = useState("");
  const add = () => {
    if (!text.trim()) return;
    onAdd(text);
    setText("");
  };
  return (
    <div className="kanban-new">
      <textarea
        className="kanban-editor"
        aria-label={`Nieuwe kaart in ${lane}`}
        placeholder="Tekst van de kaart (Enter = toevoegen, Shift+Enter = nieuwe regel)"
        autoFocus
        rows={2}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            add();
          } else if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            onClose();
          }
        }}
      />
      <div className="row">
        <button className="btn btn-primary" onClick={add} disabled={!text.trim()}>
          Toevoegen
        </button>
        <button className="btn btn-ghost" onClick={onClose}>
          Sluiten
        </button>
      </div>
    </div>
  );
}
