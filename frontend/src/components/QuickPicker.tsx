import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { Modal } from "./ui";

export interface PickerOption {
  key: string;
  label: ReactNode;
  /** Kleine grijze regel eronder, bv. de map en "recent geopend". */
  hint?: string;
}

/**
 * Snelkiezer (Ctrl+O) van Notities en de Configs-kluis (backlog 142, 144): een combobox met een
 * listbox volgens WAI-ARIA. De focus blijft in het tekstvak, pijltjes kiezen een optie, Enter of
 * klikken opent ze; een schermlezer leest de gekozen optie voor via aria-activedescendant.
 */
export function QuickPicker({
  title,
  open,
  inputLabel,
  listLabel,
  placeholder,
  options,
  empty,
  footer,
  onPick,
  onClose,
  onClosed,
}: {
  title: string;
  open: boolean;
  inputLabel: string;
  listLabel: string;
  placeholder: string;
  /** Wat er bij deze zoekterm in de lijst staat (hoort gememoïseerd te zijn). */
  options: (query: string) => PickerOption[];
  /** Tekst zonder opties, bij deze zoekterm. */
  empty: (query: string) => string;
  footer?: ReactNode;
  onPick: (option: PickerOption, query: string) => void;
  onClose: () => void;
  /** Meteen na het sluiten, als de browser de focus al teruggaf (zie Modal). */
  onClosed?: () => void;
}) {
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  const listId = useId();
  const optionId = (i: number) => `${listId}-${i}`;
  useEffect(() => {
    if (open) {
      setQ("");
      setActive(0);
      setTimeout(() => input.current?.focus());
    }
  }, [open]);
  const list = useMemo(() => options(q), [options, q]);
  const total = list.length;
  // De gekozen optie in beeld houden als de lijst scrollt.
  useEffect(() => {
    if (open) document.getElementById(`${listId}-${active}`)?.scrollIntoView?.({ block: "nearest" });
  }, [open, active, listId]);
  const pick = (i: number) => {
    onPick(list[i], q);
    onClose();
  };
  return (
    <Modal title={title} open={open} onClose={onClose} onClosed={onClosed}>
      <div className="picker">
        <input
          ref={input}
          value={q}
          role="combobox"
          aria-label={inputLabel}
          aria-expanded={total > 0}
          aria-controls={total ? listId : undefined}
          aria-autocomplete="list"
          aria-activedescendant={total ? optionId(Math.min(active, total - 1)) : undefined}
          placeholder={placeholder}
          spellCheck={false}
          autoComplete="off"
          onChange={(e) => {
            setQ(e.target.value);
            setActive(0);
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
              e.preventDefault();
              if (total) setActive((a) => (a + (e.key === "ArrowDown" ? 1 : total - 1)) % total);
            } else if (e.key === "Enter" && total) {
              e.preventDefault();
              pick(Math.min(active, total - 1));
            }
          }}
        />
        {total > 0 ? (
          <ul className="picker-list" id={listId} role="listbox" aria-label={listLabel}>
            {list.map((o, i) => (
              <li
                key={o.key}
                id={optionId(i)}
                role="option"
                aria-selected={i === active}
                className={i === active ? "active" : undefined}
                onClick={() => pick(i)}
              >
                <span>{o.label}</span>
                {o.hint && <span className="muted small">{o.hint}</span>}
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted picker-empty">{empty(q)}</p>
        )}
        {footer && <p className="muted small">{footer}</p>}
      </div>
    </Modal>
  );
}
