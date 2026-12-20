// Markdown-editor: een textarea met de handigste Obsidian-gewoontes. [[ geeft suggesties
// van notities en catalogus-apps, Enter zet lijsten voort, Tab springt in, Ctrl+B/I maakt
// vet/cursief, plakken of slepen van bestanden maakt er versleutelde bijlagen van. Ctrl+F zoekt en
// Ctrl+H vervangt in de notitie, met de treffers gemarkeerd.

import { forwardRef, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { fuzzyScore } from "./model";
import { findMatches, matchAt, replaceAll, replaceOne, type FindOptions } from "./findReplace";
import { t as tx } from "../i18n";

export interface Suggestion {
  insert: string;
  label: string;
  hint?: string;
}

export interface EditorHandle {
  focus: () => void;
  /** Vervangt de selectie (of voegt in op de cursor). */
  insert: (text: string) => void;
  wrap: (before: string, after?: string) => void;
  scrollToLine: (line: number) => void;
  /** Zoeken (en vervangen) openen, met de selectie als zoekterm. */
  find: (replace: boolean) => void;
  /** De geselecteerde tekst en waar ze staat. */
  selection: () => { start: number; end: number; text: string };
}

interface Props {
  value: string;
  onChange: (v: string) => void;
  suggestions: Suggestion[];
  onSaveNow?: () => void;
  /** Geplakte of gesleepte bestanden (worden bijlagen). */
  onFiles?: (files: File[]) => void;
  placeholder?: string;
}

const LIST_RE = /^(\s*)([-*+]|\d+[.)])(\s+)(\[[ xX]\]\s+)?/;

/** Pixelpositie van de cursor in een textarea, via een onzichtbare kopie (mirror). */
function caretPosition(el: HTMLTextAreaElement, pos: number): { top: number; left: number } {
  const style = getComputedStyle(el);
  const div = document.createElement("div");
  for (const p of ["fontFamily", "fontSize", "fontWeight", "lineHeight", "letterSpacing", "paddingTop", "paddingLeft", "paddingRight", "borderTopWidth", "borderLeftWidth", "tabSize"] as const)
    div.style[p] = style[p];
  div.style.position = "absolute";
  div.style.visibility = "hidden";
  div.style.whiteSpace = "pre-wrap";
  div.style.overflowWrap = "break-word";
  div.style.width = `${el.clientWidth}px`;
  div.textContent = el.value.slice(0, pos);
  const span = document.createElement("span");
  span.textContent = "​";
  div.appendChild(span);
  document.body.appendChild(div);
  const out = { top: span.offsetTop - el.scrollTop + parseFloat(style.lineHeight || "20"), left: span.offsetLeft - el.scrollLeft };
  div.remove();
  return out;
}

export const Editor = forwardRef<EditorHandle, Props>(function Editor({ value, onChange, suggestions, onSaveNow, onFiles, placeholder }, ref) {
  const ta = useRef<HTMLTextAreaElement>(null);
  const [query, setQuery] = useState<{ text: string; start: number; top: number; left: number } | null>(null);
  const [active, setActive] = useState(0);

  // De cursor zetten zodra de nieuwe tekst in de DOM staat, nog voor de volgende toetsaanslag.
  const pendingSel = useRef<[number, number] | null>(null);
  useLayoutEffect(() => {
    const el = ta.current;
    const sel = pendingSel.current;
    if (!el || !sel) return;
    pendingSel.current = null;
    el.focus();
    el.setSelectionRange(sel[0], sel[1]);
  }, [value]);

  const apply = (next: string, selStart: number, selEnd = selStart) => {
    pendingSel.current = [selStart, selEnd];
    onChange(next);
  };

  useImperativeHandle(ref, () => ({
    focus: () => ta.current?.focus(),
    insert: (text: string) => {
      const el = ta.current;
      if (!el) return;
      const { selectionStart: s, selectionEnd: e } = el;
      apply(value.slice(0, s) + text + value.slice(e), s + text.length);
    },
    wrap: (before: string, after = before) => {
      const el = ta.current;
      if (!el) return;
      const { selectionStart: s, selectionEnd: e } = el;
      apply(value.slice(0, s) + before + value.slice(s, e) + after + value.slice(e), s + before.length, e + before.length);
    },
    scrollToLine: (line: number) => {
      const el = ta.current;
      if (!el) return;
      const pos = value.split("\n").slice(0, line).join("\n").length + (line > 0 ? 1 : 0);
      el.focus();
      el.setSelectionRange(pos, pos);
      el.scrollTop = Math.max(0, caretPosition(el, pos).top + el.scrollTop - 80);
    },
    find: (replace: boolean) => openFind(replace),
    selection: () => {
      const el = ta.current;
      const start = el?.selectionStart ?? 0;
      const end = el?.selectionEnd ?? 0;
      return { start, end, text: value.slice(start, end) };
    },
  }));

  // ------------------------------------------------------------ zoeken en vervangen

  const [find, setFind] = useState<{ replace: boolean } | null>(null);
  const [needle, setNeedle] = useState("");
  const [replacement, setReplacement] = useState("");
  const [opts, setOpts] = useState<FindOptions>({ caseSensitive: false, regex: false, wholeWord: false });
  const [hit, setHit] = useState(-1);
  const findInput = useRef<HTMLInputElement>(null);
  const marks = useRef<HTMLDivElement>(null);
  const found = useMemo(() => (find ? findMatches(value, needle, opts) : { matches: [], error: null }), [find, value, needle, opts]);
  const current = hit >= 0 && hit < found.matches.length ? hit : found.matches.length ? matchAt(found.matches, ta.current?.selectionStart ?? 0) : -1;

  const openFind = (replace: boolean) => {
    const el = ta.current;
    const sel = el ? value.slice(el.selectionStart, el.selectionEnd) : "";
    if (sel && !sel.includes("\n")) setNeedle(sel);
    setFind({ replace });
    setHit(-1);
    setTimeout(() => {
      findInput.current?.focus();
      findInput.current?.select();
    });
  };

  const closeFind = () => {
    const m = found.matches[current];
    setFind(null);
    setHit(-1);
    const el = ta.current;
    if (!el) return;
    el.focus();
    if (m) el.setSelectionRange(m[0], m[1]);
  };

  /** Toont treffer i: de cursor erop (zichtbaar zodra je terug in de tekst klikt) en in beeld. */
  const showHit = (i: number) => {
    const el = ta.current;
    const m = found.matches[i];
    setHit(i);
    if (!el || !m) return;
    el.setSelectionRange(m[0], m[1]);
    const top = caretPosition(el, m[0]).top + el.scrollTop;
    if (top < el.scrollTop + 40 || top > el.scrollTop + el.clientHeight - 20) el.scrollTop = Math.max(0, top - el.clientHeight / 3);
    if (marks.current) marks.current.scrollTop = el.scrollTop;
  };

  const step = (dir: 1 | -1) => {
    const n = found.matches.length;
    if (!n) return;
    showHit(current < 0 ? 0 : (current + dir + n) % n);
  };

  const replaceCurrent = () => {
    const m = found.matches[current];
    if (!m) return;
    const res = replaceOne(value, m, needle, replacement, opts);
    setUndo({ before: value, after: res.text });
    setFindStatus("");
    onChange(res.text);
    // Daarna de volgende treffer: die begint op of na het einde van de vervanging.
    const next = findMatches(res.text, needle, opts).matches;
    setHit(next.length ? matchAt(next, res.end) : -1);
  };

  const replaceEvery = () => {
    const res = replaceAll(value, needle, replacement, opts);
    if (!res.count) return;
    setUndo({ before: value, after: res.text });
    onChange(res.text);
    setHit(-1);
    setFindStatus(tx("notesUi.editor.replacedN", { count: res.count }));
    // De knop wordt uitgeschakeld (niets meer te vinden): de focus terug naar het zoekveld.
    findInput.current?.focus();
  };
  const [findStatus, setFindStatus] = useState("");
  // Een vervanging gaat buiten de undo van de browser om: zelf ongedaan maken, zolang je niets anders wijzigde.
  const [undo, setUndo] = useState<{ before: string; after: string } | null>(null);
  const canUndo = !!undo && undo.after === value;
  const undoReplace = () => {
    if (!undo || undo.after !== value) return;
    onChange(undo.before);
    setUndo(null);
    setHit(-1);
    setFindStatus(tx("notesUi.editor.undone"));
    findInput.current?.focus();
  };

  // De markeringen liggen over de textarea, met dezelfde maten; scrollen loopt mee.
  const [markStyle, setMarkStyle] = useState<CSSProperties>({});
  // Andere breedte (venster, weergave naast elkaar): de markeringen opnieuw uitlijnen.
  const [sized, setSized] = useState(0);
  useLayoutEffect(() => {
    const el = ta.current;
    if (!find || !el) return;
    const cs = getComputedStyle(el);
    const px = (v: string) => parseFloat(v) || 0;
    const next: CSSProperties = {
      top: el.offsetTop,
      left: el.offsetLeft,
      width: el.clientWidth - px(cs.paddingLeft) - px(cs.paddingRight),
      height: el.clientHeight - px(cs.paddingTop) - px(cs.paddingBottom),
      padding: cs.padding,
      borderTopWidth: cs.borderTopWidth,
      borderLeftWidth: cs.borderLeftWidth,
      fontFamily: cs.fontFamily,
      fontSize: cs.fontSize,
      fontWeight: cs.fontWeight,
      lineHeight: cs.lineHeight,
      letterSpacing: cs.letterSpacing,
      tabSize: cs.tabSize,
    };
    setMarkStyle((prev) => (JSON.stringify(prev) === JSON.stringify(next) ? prev : next));
    if (marks.current) marks.current.scrollTop = el.scrollTop;
  }, [find, value, sized]);
  useLayoutEffect(() => {
    const el = ta.current;
    if (!find || !el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => setSized((n) => n + 1));
    ro.observe(el);
    return () => ro.disconnect();
  }, [find]);

  const markedText = useMemo(() => {
    if (!find || !found.matches.length) return null;
    const parts: (string | { text: string; i: number })[] = [];
    let at = 0;
    found.matches.forEach(([a, b], i) => {
      if (a > at) parts.push(value.slice(at, a));
      parts.push({ text: value.slice(a, b), i });
      at = b;
    });
    // Een spatie achteraan: een laatste lege regel telt zo ook mee in de hoogte, zoals in de textarea.
    parts.push(value.slice(at) + " ");
    return parts;
  }, [find, found.matches, value]);

  const onFindKey = (e: KeyboardEvent<HTMLInputElement>, field: "find" | "replace") => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      closeFind();
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (field === "replace") {
        if (e.ctrlKey || e.metaKey || e.altKey) replaceEvery();
        else replaceCurrent();
      } else step(e.shiftKey ? -1 : 1);
    } else if ((e.ctrlKey || e.metaKey) && (e.key === "f" || e.key === "h")) {
      e.preventDefault();
      setFind({ replace: e.key === "h" || !!find?.replace });
      findInput.current?.select();
    }
  };

  const matches = useMemo(() => {
    if (!query) return [];
    return suggestions
      .map((s) => ({ s, score: Math.max(fuzzyScore(s.label, query.text), fuzzyScore(s.insert, query.text)) }))
      .filter((x) => x.score >= 0)
      .sort((a, b) => b.score - a.score)
      .slice(0, 8)
      .map((x) => x.s);
  }, [query, suggestions]);

  const updateQuery = () => {
    const el = ta.current;
    if (!el || el.selectionStart !== el.selectionEnd) return setQuery(null);
    const before = el.value.slice(0, el.selectionStart);
    const m = /\[\[([^\][\n|#]*)$/.exec(before);
    if (!m) return setQuery(null);
    const pos = caretPosition(el, el.selectionStart);
    setQuery({ text: m[1], start: el.selectionStart - m[1].length, ...pos });
    setActive(0);
  };

  const choose = (s: Suggestion) => {
    const el = ta.current;
    if (!el || !query) return;
    const end = el.selectionStart;
    const closing = value.slice(end, end + 2) === "]]" ? "" : "]]";
    const next = value.slice(0, query.start) + s.insert + closing + value.slice(end);
    setQuery(null);
    apply(next, query.start + s.insert.length + 2);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    const el = e.currentTarget;
    const mod = e.ctrlKey || e.metaKey;
    if (query && matches.length) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        setActive((a) => (a + (e.key === "ArrowDown" ? 1 : matches.length - 1)) % matches.length);
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") {
        e.preventDefault();
        choose(matches[active]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setQuery(null);
        return;
      }
    }
    if (mod && (e.key === "b" || e.key === "i")) {
      e.preventDefault();
      const mark = e.key === "b" ? "**" : "*";
      const { selectionStart: s, selectionEnd: en } = el;
      apply(value.slice(0, s) + mark + value.slice(s, en) + mark + value.slice(en), s + mark.length, en + mark.length);
      return;
    }
    if (mod && e.key === "s") {
      e.preventDefault();
      onSaveNow?.();
      return;
    }
    if (mod && !e.shiftKey && (e.key === "f" || e.key === "h")) {
      e.preventDefault();
      openFind(e.key === "h");
      return;
    }
    if (e.key === "Escape" && find) {
      e.preventDefault();
      setFind(null);
      return;
    }
    if (e.key === "F3" && find) {
      e.preventDefault();
      step(e.shiftKey ? -1 : 1);
      return;
    }
    const { selectionStart: s, selectionEnd: en } = el;
    const lineStart = value.lastIndexOf("\n", s - 1) + 1;
    const line = value.slice(lineStart, value.indexOf("\n", s) < 0 ? value.length : value.indexOf("\n", s));
    if (e.key === "Tab" && !mod) {
      e.preventDefault();
      if (e.shiftKey) {
        const remove = /^( {1,2}|\t)/.exec(line)?.[0].length ?? 0;
        if (remove) apply(value.slice(0, lineStart) + value.slice(lineStart + remove), Math.max(lineStart, s - remove));
      } else apply(value.slice(0, lineStart) + "  " + value.slice(lineStart), s + 2, en + 2);
      return;
    }
    if (e.key === "Enter" && !e.shiftKey && !mod && s === en) {
      const m = LIST_RE.exec(line);
      if (!m) return;
      e.preventDefault();
      if (line.trim() === m[0].trim()) {
        // Lege opsomming: Enter beëindigt de lijst
        apply(value.slice(0, lineStart) + value.slice(lineStart + line.length), lineStart);
        return;
      }
      const bullet = /^\d+/.test(m[2]) ? `${parseInt(m[2], 10) + 1}${m[2].slice(-1)}` : m[2];
      const prefix = `\n${m[1]}${bullet}${m[3]}${m[4] ? "[ ] " : ""}`;
      apply(value.slice(0, s) + prefix + value.slice(en), s + prefix.length);
    }
  };

  return (
    <div className="editor-wrap">
      <textarea
        ref={ta}
        className="editor"
        value={value}
        placeholder={placeholder}
        spellCheck
        onChange={(e) => {
          onChange(e.target.value);
          requestAnimationFrame(updateQuery);
        }}
        onKeyDown={onKeyDown}
        onPaste={(e) => {
          const files = [...e.clipboardData.files];
          if (!files.length || !onFiles) return;
          e.preventDefault();
          onFiles(files);
        }}
        onDragOver={(e) => {
          if (onFiles && e.dataTransfer.types.includes("Files")) e.preventDefault();
        }}
        onDrop={(e) => {
          const files = [...e.dataTransfer.files];
          if (!files.length || !onFiles) return;
          e.preventDefault();
          // Cursor op de plek waar losgelaten werd, zodat de link daar terechtkomt.
          const el = e.currentTarget;
          const doc = document as Document & { caretPositionFromPoint?: (x: number, y: number) => { offset: number } | null };
          const pos = doc.caretPositionFromPoint?.(e.clientX, e.clientY);
          if (pos && pos.offset <= el.value.length) el.setSelectionRange(pos.offset, pos.offset);
          el.focus();
          onFiles(files);
        }}
        onKeyUp={(e) => {
          if (e.key === "ArrowLeft" || e.key === "ArrowRight") updateQuery();
        }}
        onClick={() => {
          updateQuery();
          if (find) setHit(-1);
        }}
        onScroll={(e) => {
          if (marks.current) marks.current.scrollTop = e.currentTarget.scrollTop;
        }}
        onBlur={() => setTimeout(() => setQuery(null), 150)}
      />
      {markedText && (
        <div className="editor-marks" ref={marks} style={markStyle} aria-hidden="true">
          {markedText.map((p, k) =>
            typeof p === "string" ? (
              p
            ) : (
              <mark key={k} className={p.i === current ? "current" : undefined}>
                {p.text}
              </mark>
            ),
          )}
        </div>
      )}
      {find && (
        <div
          className="editor-find"
          role="search"
          aria-label={tx("notesUi.editor.findInNote")}
          onKeyDown={(e) => {
            // Escape sluit ook als de focus op een knop van het paneel staat.
            if (e.key === "Escape" && !e.defaultPrevented) {
              e.preventDefault();
              e.stopPropagation();
              closeFind();
            }
          }}
        >
          <div className="editor-find-row">
            <input
              ref={findInput}
              type="search"
              value={needle}
              aria-label={tx("notesUi.editor.find")}
              placeholder={tx("notesUi.editor.find")}
              aria-invalid={found.error ? true : undefined}
              onChange={(e) => {
                setNeedle(e.target.value);
                setHit(-1);
                setFindStatus("");
              }}
              onKeyDown={(e) => onFindKey(e, "find")}
            />
            <span className="muted small editor-find-count" aria-live="polite">
              {found.error
                ? tx("notesUi.editor.invalidRegex")
                : needle
                  ? found.matches.length
                    ? tx("notesUi.editor.nOfCount", { n: current + 1, count: found.matches.length })
                    : tx("notesUi.editor.noMatches")
                  : ""}
            </span>
          </div>
          <div className="editor-find-row">
            {(
              [
                ["caseSensitive", "Aa", tx("notesUi.editor.matchCase")],
                ["wholeWord", "W", tx("notesUi.editor.wholeWord")],
                ["regex", ".*", tx("notesUi.editor.regex")],
              ] as const
            ).map(([k, sign, name]) => (
              <button
                key={k}
                type="button"
                className={`btn btn-ghost${opts[k] ? " selected" : ""}`}
                aria-pressed={opts[k]}
                title={name}
                aria-label={name}
                onClick={() => {
                  setOpts((o) => ({ ...o, [k]: !o[k] }));
                  setHit(-1);
                }}
              >
                {sign}
              </button>
            ))}
            {!find.replace && (
              <button type="button" className="btn btn-ghost" onClick={() => setFind({ replace: true })}>
                {tx("notesUi.editor.replace")}…
              </button>
            )}
            <span className="editor-find-spacer" />
            <button type="button" className="btn btn-ghost" onClick={() => step(-1)} disabled={!found.matches.length} aria-label={tx("notesUi.editor.previous")} title={tx("notesUi.editor.previous")}>
              ↑
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => step(1)} disabled={!found.matches.length} aria-label={tx("notesUi.editor.next")} title={tx("notesUi.editor.next")}>
              ↓
            </button>
            <button type="button" className="btn btn-ghost" onClick={closeFind} aria-label={tx("notesUi.editor.close")} title={tx("notesUi.editor.close")}>
              ×
            </button>
          </div>
          {find.replace && (
            <>
              <div className="editor-find-row">
                <input
                  type="text"
                  value={replacement}
                  aria-label={tx("notesUi.editor.replaceWith")}
                  placeholder={tx("notesUi.editor.replaceWith")}
                  onChange={(e) => setReplacement(e.target.value)}
                  onKeyDown={(e) => onFindKey(e, "replace")}
                />
              </div>
              <div className="editor-find-row">
                <button type="button" className="btn btn-ghost" onClick={replaceCurrent} disabled={current < 0}>
                  {tx("notesUi.editor.replace")}
                </button>
                <button type="button" className="btn btn-ghost" onClick={replaceEvery} disabled={!found.matches.length}>
                  {tx("notesUi.editor.replaceAll")}
                </button>
                {canUndo && (
                  <button type="button" className="btn btn-ghost" onClick={undoReplace}>
                    {tx("notesUi.editor.undo")}
                  </button>
                )}
              </div>
            </>
          )}
          {findStatus && <div className="muted small" role="status">{findStatus}</div>}
        </div>
      )}
      {query && matches.length > 0 && (
        <ul className="suggest" style={{ top: query.top + 4, left: Math.min(query.left, 9999) }} role="listbox">
          {matches.map((m, i) => (
            <li key={m.insert} className={i === active ? "active" : undefined} role="option" aria-selected={i === active}>
              <button
                type="button"
                onMouseDown={(e) => {
                  e.preventDefault();
                  choose(m);
                }}
              >
                <span>{m.label}</span>
                {m.hint && <span className="muted small">{m.hint}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
});
