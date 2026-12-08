// Configs-kluis (backlog 122): code tonen en bewerken met syntax-kleuren (highlight.js, dezelfde
// talen als de codeblokken in Notities) en regelnummers. De editor is een gewoon tekstvak met de
// gekleurde tekst eronder, zodat typen, selecteren, ongedaan maken en zoeken in de pagina gewoon
// werken zoals in elk tekstvak.

import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type MouseEvent } from "react";
import { diffHunks, indentUnit, lineCount, lineDiff } from "./model";

type Highlight = (typeof import("../notes/highlight"))["highlight"];

let loaded: Highlight | null = null;
let loading: Promise<Highlight> | null = null;

/** highlight.js laadt pas als er code te tonen is; tot dan gewone tekst. */
export function useHighlight(): Highlight | null {
  const [fn, setFn] = useState<Highlight | null>(() => loaded);
  useEffect(() => {
    if (loaded) return;
    let alive = true;
    loading ??= import("../notes/highlight").then((m) => (loaded = m.highlight));
    loading.then(
      (h) => alive && setFn(() => h),
      () => {
        loading = null; // offline of oude bestandsnaam na een update: gewone tekst
      },
    );
    return () => {
      alive = false;
    };
  }, []);
  return fn;
}

/** Tot hier kleurt de weergave; groter blijft gewone tekst (highlight.js wordt dan traag). */
export const VIEW_HIGHLIGHT_LIMIT = 200_000;
/** Tot hier kleurt de editor bij elke toets mee. */
export const EDIT_HIGHLIGHT_LIMIT = 40_000;

function numbers(count: number): string {
  let out = "";
  for (let i = 1; i <= count; i++) out += i === count ? `${i}` : `${i}\n`;
  return out;
}

/** Alleen-lezen weergave met regelnummers; `line` springt naar die regel en markeert ze. */
export function CodeView({
  body,
  lang,
  line,
  onLine,
  label,
}: {
  body: string;
  lang: string;
  line?: number | null;
  onLine?: (line: number) => void;
  label: string;
}) {
  const hl = useHighlight();
  const html = useMemo(() => (hl && lang && body.length <= VIEW_HIGHLIGHT_LIMIT ? hl(body, lang) : null), [hl, body, lang]);
  const count = useMemo(() => lineCount(body), [body]);
  const box = useRef<HTMLDivElement>(null);
  const mark = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = mark.current;
    if (line && el) el.scrollIntoView({ block: "center" });
  }, [line, body]);
  const pick = (e: MouseEvent<HTMLDivElement>) => {
    if (!onLine) return;
    const style = getComputedStyle(e.currentTarget);
    const top = e.currentTarget.getBoundingClientRect().top + parseFloat(style.paddingTop);
    const n = Math.floor((e.clientY - top) / parseFloat(style.lineHeight)) + 1;
    if (n >= 1 && n <= count) onLine(n);
  };
  return (
    <div className="code-view" ref={box} role="region" aria-label={label} tabIndex={0}>
      <div className="code-gutter" aria-hidden="true" onClick={pick} title={onLine ? "Klik om een regel te markeren" : undefined}>
        {numbers(count)}
      </div>
      <pre className="code-text">
        {html !== null ? <code className="hljs" dangerouslySetInnerHTML={{ __html: html }} /> : <code>{body}</code>}
      </pre>
      {line != null && line > 0 && line <= count && (
        <div className="code-mark" ref={mark} style={{ top: `calc(var(--code-pad) + ${line - 1} * var(--code-lh))` }} />
      )}
    </div>
  );
}

function replaceSelection(ta: HTMLTextAreaElement, text: string, onChange: (v: string) => void) {
  ta.focus();
  // execCommand houdt ongedaan maken (Ctrl+Z) intact; zonder (heel oude browsers) gewoon vervangen.
  if (!document.execCommand("insertText", false, text)) {
    ta.setRangeText(text, ta.selectionStart, ta.selectionEnd, "end");
    onChange(ta.value);
  }
}

/** Tekstvak met kleuren eronder, regelnummers, Tab/Shift+Tab, automatisch inspringen en Ctrl+S. */
export function CodeEditor({
  value,
  lang,
  onChange,
  onSave,
  label,
}: {
  value: string;
  lang: string;
  onChange: (v: string) => void;
  onSave: () => void;
  label: string;
}) {
  const hl = useHighlight();
  const live = !!hl && !!lang && value.length <= EDIT_HIGHLIGHT_LIMIT;
  const html = useMemo(() => (live && hl ? hl(value, lang) : null), [live, hl, value, lang]);
  const count = useMemo(() => lineCount(value), [value]);
  const unit = useMemo(() => indentUnit(value), [value]);
  const ta = useRef<HTMLTextAreaElement>(null);
  const under = useRef<HTMLPreElement>(null);
  const gutter = useRef<HTMLDivElement>(null);
  /** Na Esc gaat Tab naar het volgende veld in plaats van in te springen. */
  const escaped = useRef(false);

  const sync = () => {
    const t = ta.current;
    if (!t) return;
    if (under.current) {
      under.current.scrollTop = t.scrollTop;
      under.current.scrollLeft = t.scrollLeft;
    }
    if (gutter.current) gutter.current.scrollTop = t.scrollTop;
  };
  useEffect(sync, [html, value]);

  const shiftLines = (t: HTMLTextAreaElement, out: boolean) => {
    const v = t.value;
    const from = v.lastIndexOf("\n", t.selectionStart - 1) + 1;
    let to = v.indexOf("\n", t.selectionEnd - (t.selectionEnd > t.selectionStart && v[t.selectionEnd - 1] === "\n" ? 1 : 0));
    if (to < 0) to = v.length;
    const block = v.slice(from, to);
    const next = out
      ? block.replace(unit === "\t" ? /^\t/gm : new RegExp(`^ {1,${unit.length}}`, "gm"), "")
      : block.replace(/^(?=.)/gm, unit);
    if (next === block) return;
    t.setSelectionRange(from, to);
    replaceSelection(t, next, onChange);
    t.setSelectionRange(from, from + next.length);
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    const t = e.currentTarget;
    const mod = e.ctrlKey || e.metaKey;
    if (mod && !e.altKey && e.key.toLowerCase() === "s") {
      e.preventDefault();
      onSave();
      return;
    }
    if (e.key === "Escape") {
      escaped.current = true;
      return;
    }
    if (["Shift", "Control", "Alt", "Meta"].includes(e.key)) return;
    const wasEscaped = escaped.current;
    escaped.current = false;
    if (e.key === "Tab" && !mod && !e.altKey && !wasEscaped) {
      e.preventDefault();
      const multi = t.value.slice(t.selectionStart, t.selectionEnd).includes("\n");
      if (e.shiftKey || multi) shiftLines(t, e.shiftKey);
      else replaceSelection(t, unit, onChange);
      return;
    }
    if (e.key === "Enter" && !e.shiftKey && !mod && !e.altKey && !e.nativeEvent.isComposing) {
      const start = t.selectionStart;
      const lineStart = t.value.lastIndexOf("\n", start - 1) + 1;
      const indent = /^[ \t]*/.exec(t.value.slice(lineStart, start))?.[0] ?? "";
      if (indent) {
        e.preventDefault();
        replaceSelection(t, `\n${indent}`, onChange);
      }
    }
  };

  return (
    <div className={`code-editor${html === null ? " plain" : ""}`}>
      <div className="code-gutter" ref={gutter} aria-hidden="true">
        {numbers(count)}
      </div>
      <div className="code-stack">
        {html !== null && (
          <pre className="code-under" ref={under} aria-hidden="true">
            <code className="hljs" dangerouslySetInnerHTML={{ __html: `${html}\n` }} />
          </pre>
        )}
        <textarea
          ref={ta}
          className="code-input"
          aria-label={label}
          value={value}
          wrap="off"
          spellCheck={false}
          autoCapitalize="off"
          autoComplete="off"
          autoCorrect="off"
          onChange={(e) => onChange(e.target.value)}
          onScroll={sync}
          onKeyDown={onKeyDown}
        />
      </div>
    </div>
  );
}

/** Verschil van `before` naar `after`, enkel de gewijzigde stukken met wat context. */
export function DiffView({ before, after, label }: { before: string; after: string; label: string }) {
  const lines = useMemo(() => lineDiff(before, after), [before, after]);
  if (!lines) return <p className="muted">Te groot om in de browser te vergelijken. Download beide versies en vergelijk ze lokaal.</p>;
  const added = lines.filter((l) => l.kind === "add").length;
  const removed = lines.filter((l) => l.kind === "del").length;
  if (!added && !removed) return <p className="muted">Geen verschil in de tekst.</p>;
  return (
    <div className="code-diff-wrap">
      <p className="small diff-stats">
        <span className="diff-count-add">+{added}</span> <span className="diff-count-del">−{removed}</span> regels
      </p>
      <div className="code-diff" role="region" aria-label={label} tabIndex={0}>
        {diffHunks(lines, 3).map((h, i) =>
          h.kind === "gap" ? (
            <div key={i} className="diff-gap">
              ⋯ {h.count} {h.count === 1 ? "ongewijzigde regel" : "ongewijzigde regels"}
            </div>
          ) : (
            <div key={i} className={`diff-line diff-${h.kind}`}>
              <span className="diff-no">{h.old ?? ""}</span>
              <span className="diff-no">{h.new ?? ""}</span>
              <span className="diff-sign">{h.kind === "add" ? "+" : h.kind === "del" ? "−" : " "}</span>
              <span className="diff-text">{h.text}</span>
            </div>
          ),
        )}
      </div>
    </div>
  );
}
