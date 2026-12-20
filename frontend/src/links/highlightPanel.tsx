// Links > Markeringen (backlog 240, plugin links-markeringen): in de leesbare kopie tekst selecteren en
// markeren met een kleur en een notitie, zoals de highlights van Linkwarden. Onder de kopie de lijst van
// deze link: tonen, bewerken, weghalen (met ongedaan maken). Een markering aanklikken in de kopie opent
// ze om te bewerken.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useLayoutEffect, useRef, useState, type FormEvent, type RefObject } from "react";
import { api } from "../api/client";
import type { LinkHighlight, LinkHighlightColor } from "../api/types";
import { ErrorBox } from "../components/ui";
import { moveFocus } from "../focus";
import {
  HL_COLORS,
  HL_LABELS,
  MARK_ATTR,
  MARK_CLASS,
  MAX_TEXT,
  anchorFor,
  applyHighlights,
  excerpt,
  firstMark,
  type Anchor,
} from "./highlights";
import { t } from "../i18n";

export const HIGHLIGHTS = "/api/v1/links/markeringen";
const NONE: LinkHighlight[] = [];

function sameSet(a: Set<string> | null, b: Set<string>): boolean {
  if (!a || a.size !== b.size) return false;
  for (const x of b) if (!a.has(x)) return false;
  return true;
}

/** Een markering in de kopie tonen: ernaartoe scrollen, even laten oplichten en de focus erop. */
export function showMark(root: Element | null, id: string): boolean {
  const mark = root ? firstMark(root, id) : null;
  if (!mark) return false;
  mark.scrollIntoView({ block: "center" });
  mark.classList.add("vx-hl-flash");
  window.setTimeout(() => mark.classList.remove("vx-hl-flash"), 1600);
  // Even focusbaar, zodat een schermlezer vanaf daar verder leest.
  mark.tabIndex = -1;
  mark.focus({ preventScroll: true });
  mark.addEventListener("blur", () => mark.removeAttribute("tabindex"), { once: true });
  return true;
}

/**
 * `run` uitvoeren zodra de dialoog rond `el` open is. Opent ze net (de kopie stond al in de cache), dan
 * zet showModal() de focus op de eerste knop: pas daarna mag de markering de focus krijgen.
 */
function whenShown(el: Element, run: () => void): () => void {
  const dialog = el.closest("dialog");
  if (!dialog || dialog.open) {
    run();
    return () => {};
  }
  const watch = new MutationObserver(() => {
    if (!dialog.open) return;
    watch.disconnect();
    run();
  });
  watch.observe(dialog, { attributes: true, attributeFilter: ["open"] });
  return () => watch.disconnect();
}

export function HighlightPanel({
  linkId,
  box,
  html,
  focusId,
}: {
  linkId: string;
  /** Het blok met de tekst van de kopie. */
  box: RefObject<HTMLDivElement | null>;
  /** De tekst van de kopie (als HTML): verandert ze, dan zet het paneel de markeringen opnieuw. */
  html: string;
  /** Deze markering tonen zodra ze er staat (vanuit Links > Markeringen). */
  focusId?: string | null;
}) {
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ["links", "markeringen", linkId],
    queryFn: () => api.get<LinkHighlight[]>(`${HIGHLIGHTS}/link/${linkId}`),
  });
  const items = list.data ?? NONE;
  const [found, setFound] = useState<Set<string> | null>(null);
  const [pending, setPending] = useState<Anchor | null>(null);
  const [note, setNote] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [status, setStatus] = useState("");
  const [undo, setUndo] = useState<LinkHighlight | null>(null);
  const headingId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const bar = useRef<HTMLDivElement>(null);
  const listBox = useRef<HTMLUListElement>(null);
  const statusRow = useRef<HTMLDivElement>(null);
  const shown = useRef<string | null>(null);
  const stopWaiting = useRef<() => void>(() => {});
  const returnTo = useRef<string | null>(null);
  const changed = () => {
    void qc.invalidateQueries({ queryKey: ["links", "markeringen"] });
    void qc.invalidateQueries({ queryKey: ["links", "list"] }); // het aantal bij "Leesbaar"
  };

  // De markeringen in de kopie zetten: bij elke nieuwe kopie en elke wijziging in de lijst.
  useLayoutEffect(() => {
    const root = box.current;
    if (!root || list.isLoading) return;
    const ids = applyHighlights(root, items);
    setFound((prev) => (sameSet(prev, ids) ? prev : ids));
    if (focusId && shown.current !== focusId && ids.has(focusId)) {
      shown.current = focusId;
      stopWaiting.current = whenShown(root, () => showMark(root, focusId));
    }
  }, [box, html, items, list.isLoading, focusId]);
  useEffect(() => () => stopWaiting.current(), []);

  // Tekst selecteren in de kopie (muis, aanraken of het toetsenbord met caret browsing). Een selectie
  // elders (het notitieveld) laat de vorige staan; klikken in de kopie zonder te selecteren wist ze.
  useEffect(() => {
    let frame = 0;
    const check = () => {
      frame = 0;
      const root = box.current;
      const sel = document.getSelection();
      if (!root || !sel || sel.rangeCount === 0) return;
      const range = sel.getRangeAt(0);
      if (!range.intersectsNode(root)) return;
      setPending(range.collapsed ? null : anchorFor(root, range));
    };
    const onChange = () => {
      if (!frame) frame = requestAnimationFrame(check);
    };
    document.addEventListener("selectionchange", onChange);
    return () => {
      document.removeEventListener("selectionchange", onChange);
      if (frame) cancelAnimationFrame(frame);
    };
  }, [box]);

  // Een markering aanklikken in de kopie: bewerken (een link erin opent gewoon de link).
  useEffect(() => {
    const root = box.current;
    if (!root) return;
    const onClick = (e: MouseEvent) => {
      const target = e.target instanceof Element ? e.target : null;
      if (!target || target.closest("a")) return;
      const mark = target.closest<HTMLElement>(`mark.${MARK_CLASS}`);
      const id = mark?.getAttribute(MARK_ATTR);
      if (!id || !root.contains(mark) || document.getSelection()?.isCollapsed === false) return;
      setEditing(id);
    };
    root.addEventListener("click", onClick);
    return () => root.removeEventListener("click", onClick);
  }, [box]);

  // Na bewaren of annuleren: de focus terug op "Bewerken" van die markering.
  useEffect(() => {
    if (editing !== null || !returnTo.current) return;
    const id = returnTo.current;
    returnTo.current = null;
    const button = listBox.current?.querySelector<HTMLElement>(`[data-edit="${id}"]`);
    moveFocus(button, listBox.current);
  }, [editing]);

  const cancel = () => {
    setPending(null);
    setNote("");
    document.getSelection()?.removeAllRanges();
  };

  const create = useMutation({
    mutationFn: (v: { anchor: Anchor; color: LinkHighlightColor; note: string }) =>
      api.post<LinkHighlight>(`${HIGHLIGHTS}/link/${linkId}`, { ...v.anchor, color: v.color, note: v.note }),
    onSuccess: (h) => {
      setUndo(null);
      setStatus(t("linksUi.highlightPanel.highlightedInV", { v: HL_LABELS[h.color].toLowerCase() }));
      // De balk verdwijnt. Stond de focus erin (toetsenbord), dan naar de kop van de lijst, zonder te
      // scrollen: wie met de muis markeerde, leest gewoon verder waar hij was.
      const active = document.activeElement;
      if (active && bar.current?.contains(active)) heading.current?.focus({ preventScroll: true });
      cancel();
      changed();
    },
  });
  const update = useMutation({
    mutationFn: (v: { id: string; color: LinkHighlightColor; note: string }) =>
      api.patch<LinkHighlight>(`${HIGHLIGHTS}/${v.id}`, { color: v.color, note: v.note }),
    onSuccess: (h) => {
      returnTo.current = h.id;
      setEditing(null);
      setUndo(null);
      setStatus(t("linksUi.highlightPanel.highlightSaved"));
      changed();
    },
  });
  const remove = useMutation({
    mutationFn: (h: LinkHighlight) => api.delete(`${HIGHLIGHTS}/${h.id}`),
    onSuccess: (_, h) => {
      setUndo(h);
      setStatus(t("linksUi.highlightPanel.highlightRemoved"));
      setEditing((e) => (e === h.id ? null : e));
      // De rij verdwijnt: de focus naar de kop van de lijst (backlog 230).
      moveFocus(heading.current, listBox.current);
      changed();
    },
  });
  const restore = useMutation({
    mutationFn: (h: LinkHighlight) =>
      api.post<LinkHighlight>(`${HIGHLIGHTS}/link/${linkId}`, {
        text: h.text,
        prefix: h.prefix,
        suffix: h.suffix,
        start: h.start,
        color: h.color,
        note: h.note,
      }),
    onSuccess: () => {
      setUndo(null);
      setStatus(t("linksUi.highlightPanel.highlightRestored"));
      moveFocus(heading.current, statusRow.current);
      changed();
    },
  });

  const tooLong = (pending?.text.length ?? 0) > MAX_TEXT;
  const busy = create.isPending;

  return (
    <>
      {pending && (
        <div
          ref={bar}
          className="vx-hl-bar"
          role="group"
          aria-label={t("linksUi.highlightPanel.highlight")}
          onKeyDown={(e) => {
            if (e.key !== "Escape") return;
            e.preventDefault();
            e.stopPropagation();
            cancel();
          }}
        >
          <span className="vx-hl-bar-text small">“{excerpt(pending.text, 90)}”</span>
          {tooLong ? (
            <span className="small">{t("linksUi.highlightPanel.tooLongToHighlightAt")} {MAX_TEXT} {t("linksUi.highlightPanel.characters")}</span>
          ) : (
            <>
              <input
                value={note}
                onChange={(e) => setNote(e.target.value)}
                maxLength={MAX_TEXT}
                placeholder={t("linksUi.highlightPanel.noteOptional")}
                aria-label={t("linksUi.highlightPanel.noteOnTheHighlightOptional")}
              />
              <span className="small muted">{t("linksUi.highlightPanel.highlightIn")}</span>
              {HL_COLORS.map((c) => (
                <button
                  key={c}
                  type="button"
                  className={`btn vx-hl-btn vx-hl-${c}`}
                  // De selectie in de kopie laten staan tot er gemarkeerd is.
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => create.mutate({ anchor: pending, color: c, note: note.trim() })}
                  disabled={busy}
                >
                  {HL_LABELS[c]}
                </button>
              ))}
            </>
          )}
          <button type="button" className="btn btn-ghost" onClick={cancel}>
            {t("linksUi.highlightPanel.cancel")}
          </button>
        </div>
      )}
      <section className="vx-hl-list" aria-labelledby={headingId}>
        <h3 id={headingId} ref={heading} tabIndex={-1}>
          {t("linksUi.highlightPanel.highlights")}{items.length ? ` (${items.length})` : ""}
        </h3>
        <div className="row wrap" ref={statusRow}>
          <p role="status" className="small vx-hl-status">
            {status}
          </p>
          {undo && (
            <button className="btn-link small" onClick={() => restore.mutate(undo)} disabled={restore.isPending}>
              {t("linksUi.highlightPanel.undo")}
            </button>
          )}
        </div>
        <ErrorBox error={list.error ?? create.error ?? update.error ?? remove.error ?? restore.error} />
        {!list.isLoading && items.length === 0 && (
          <p className="muted small">{t("linksUi.highlightPanel.selectTextInTheCopy")}</p>
        )}
        <ul className="vx-hl-items" ref={listBox}>
          {items.map((h) =>
            editing === h.id ? (
              <HighlightEditor
                key={h.id}
                h={h}
                busy={update.isPending}
                onSave={(color, text) => update.mutate({ id: h.id, color, note: text.trim() })}
                onCancel={() => {
                  returnTo.current = h.id;
                  setEditing(null);
                }}
              />
            ) : (
              <li key={h.id} className={`vx-hl-item vx-hl-edge-${h.color}`}>
                <blockquote className="vx-hl-quote">{h.text}</blockquote>
                {h.note && <p className="vx-hl-note">{h.note}</p>}
                {found && !found.has(h.id) && (
                  <p className="muted small">{t("linksUi.highlightPanel.noLongerFoundInThis")}</p>
                )}
                <div className="row wrap">
                  {found?.has(h.id) && (
                    <button
                      className="btn-link small"
                      onClick={() => showMark(box.current, h.id)}
                      aria-label={t("linksUi.highlightPanel.showInTheCopyV", { v: excerpt(h.text, 40) })}
                    >
                      {t("linksUi.highlightPanel.show")}
                    </button>
                  )}
                  <button
                    className="btn-link small"
                    data-edit={h.id}
                    onClick={() => setEditing(h.id)}
                    aria-label={t("linksUi.highlightPanel.editV", { v: excerpt(h.text, 40) })}
                  >
                    {t("linksUi.highlightPanel.edit")}
                  </button>
                  <button
                    className="btn-link small btn-danger-text"
                    onClick={() => remove.mutate(h)}
                    disabled={remove.isPending}
                    aria-label={t("linksUi.highlightPanel.removeV", { v: excerpt(h.text, 40) })}
                  >
                    {t("linksUi.highlightPanel.remove")}
                  </button>
                </div>
              </li>
            ),
          )}
        </ul>
      </section>
    </>
  );
}

function HighlightEditor({
  h,
  busy,
  onSave,
  onCancel,
}: {
  h: LinkHighlight;
  busy: boolean;
  onSave: (color: LinkHighlightColor, note: string) => void;
  onCancel: () => void;
}) {
  const [color, setColor] = useState<LinkHighlightColor>(h.color);
  const [note, setNote] = useState(h.note);
  const area = useRef<HTMLTextAreaElement>(null);
  const noteId = useId();
  useEffect(() => {
    area.current?.scrollIntoView?.({ block: "nearest" });
    area.current?.focus({ preventScroll: true });
  }, []);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onSave(color, note);
  };
  return (
    <li className={`vx-hl-item vx-hl-edge-${color}`}>
      <blockquote className="vx-hl-quote">{h.text}</blockquote>
      <form
        className="vx-hl-edit"
        onSubmit={submit}
        onKeyDown={(e) => {
          if (e.key !== "Escape") return;
          e.preventDefault();
          e.stopPropagation();
          onCancel();
        }}
      >
        <fieldset className="vx-hl-colors">
          <legend className="small">{t("linksUi.highlightPanel.color")}</legend>
          {HL_COLORS.map((c) => (
            <label key={c} className="vx-hl-choice small">
              <input type="radio" name={`kleur-${h.id}`} checked={color === c} onChange={() => setColor(c)} />
              <span className={`vx-hl-swatch vx-hl-${c}`} aria-hidden="true" />
              {HL_LABELS[c]}
            </label>
          ))}
        </fieldset>
        <label className="field small" htmlFor={noteId}>
          {t("linksUi.highlightPanel.note")}
        </label>
        <textarea id={noteId} ref={area} rows={3} value={note} maxLength={MAX_TEXT} onChange={(e) => setNote(e.target.value)} />
        <div className="row">
          <button className="btn btn-primary" type="submit" disabled={busy}>
            {t("linksUi.highlightPanel.save")}
          </button>
          <button className="btn" type="button" onClick={onCancel}>
            {t("linksUi.highlightPanel.cancel")}
          </button>
        </div>
      </form>
    </li>
  );
}
