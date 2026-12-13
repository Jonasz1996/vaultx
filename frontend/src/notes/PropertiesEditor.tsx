// Eigenschappen bewerken zoals in Obsidian (backlog 250, plugin eigenschappen): boven de notitie een veld
// per eigenschap volgens zijn type, toevoegen en weghalen. Elke wijziging herschrijft enkel de regels van
// die eigenschap in de frontmatter (src/notes/properties.ts); de tekst eronder blijft zoals hij is.

import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { moveFocus } from "../focus";
import { useT } from "../i18n";
import { hasProperty, propertyNames, readProperties, removeProperty, setProperty, type PropertyView } from "./properties";
import { ADDABLE_TYPES, initialValue, typeOf, type PropertyType, type PropertyTypes, type PropertyValue } from "./propertyTypes";
import type { YamlValue } from "./yaml";

interface Props {
  body: string;
  types: PropertyTypes;
  /** De tekst van alle notities, voor de namen bij toevoegen; pas gevraagd als het formulier opengaat. */
  bodies: () => string[];
  onChange: (body: string) => void;
  /** Een nieuwe eigenschap: de pagina zet haar type zo nodig in .obsidian/types.json. */
  onNewType: (key: string, type: PropertyType) => void;
}

type Focus = { key: string } | { removedAt: number } | { add: true };

export default function PropertiesEditor({ body, types, bodies, onChange, onNewType }: Props) {
  const t = useT();
  const { props, error } = useMemo(() => readProperties(body, types), [body, types]);
  const root = useRef<HTMLElement>(null);
  const [adding, setAdding] = useState(false);
  const pending = useRef<Focus | null>(null);

  // Na toevoegen of weghalen: de focus naar het nieuwe veld, de volgende eigenschap of de knop eronder.
  useLayoutEffect(() => {
    const want = pending.current;
    if (!want || !root.current) return;
    pending.current = null;
    const rows = [...root.current.querySelectorAll<HTMLElement>("[data-prop]")];
    if ("key" in want) {
      const row = rows.find((r) => r.dataset.prop === want.key);
      row?.querySelector<HTMLElement>("[data-value]")?.focus();
    } else if ("removedAt" in want) {
      const row = rows[want.removedAt] ?? rows[want.removedAt - 1];
      moveFocus(row?.querySelector<HTMLElement>(".prop-remove") ?? root.current.querySelector<HTMLElement>(".props-add"));
    } else moveFocus(root.current.querySelector<HTMLElement>(".props-add"));
  });

  if (error) return <p className="props-error">{t("notes.props.error", { error })}</p>;

  const set = (key: string, value: PropertyValue) => onChange(setProperty(body, key, value));

  return (
    <section className="props-edit" aria-label={t("notes.props.title")} ref={root}>
      <div className="props-grid">
      {props.map((p, i) => (
        <PropertyRow
          key={p.key}
          prop={p}
          onSet={(value) => set(p.key, value)}
          onRemove={() => {
            pending.current = { removedAt: i };
            onChange(removeProperty(body, p.key));
          }}
        />
      ))}
      {adding ? (
        <AddProperty
          body={body}
          types={types}
          names={() => propertyNames(bodies(), types)}
          onCancel={() => {
            pending.current = { add: true };
            setAdding(false);
          }}
          onAdd={(key, type) => {
            pending.current = { key };
            setAdding(false);
            onChange(setProperty(body, key, initialValue(type)));
            onNewType(key, type);
          }}
        />
      ) : (
        <button type="button" className="btn-link props-add" onClick={() => setAdding(true)}>
          + {t("notes.props.add")}
        </button>
      )}
      </div>
    </section>
  );
}

function PropertyRow({ prop, onSet, onRemove }: { prop: PropertyView; onSet: (v: PropertyValue) => void; onRemove: () => void }) {
  const t = useT();
  const id = useId();
  const typeLabel = t(`notes.props.types.${prop.type}`);
  const label = { "aria-labelledby": `${id}-name`, "aria-describedby": `${id}-type` };
  return (
    <div className="prop-row" data-prop={prop.key}>
      <span className="prop-type" id={`${id}-type`}>
        {typeLabel}
      </span>
      <span className="prop-name" id={`${id}-name`} title={typeLabel}>
        {prop.key}
      </span>
      <div className="prop-value">
        {!prop.editable ? (
          <span className="muted">{t("notes.props.nested")}</span>
        ) : !prop.fits ? (
          <span className="prop-warn">
            {display(prop.value)} · {t("notes.props.mismatch", { type: typeLabel })}
          </span>
        ) : (
          <ValueField prop={prop} label={label} onSet={onSet} />
        )}
      </div>
      <button type="button" className="btn-icon prop-remove" aria-label={t("notes.props.remove", { name: prop.key })} onClick={onRemove}>
        ×
      </button>
    </div>
  );
}

const display = (v: YamlValue) => (Array.isArray(v) ? v.join(", ") : v === null ? "" : String(v));

type Label = { "aria-labelledby": string; "aria-describedby": string };

function ValueField({ prop, label, onSet }: { prop: PropertyView; label: Label; onSet: (v: PropertyValue) => void }) {
  const { type, value, key } = prop;
  switch (type) {
    case "checkbox":
      return <input type="checkbox" data-value {...label} checked={value === true} onChange={(e) => onSet(e.target.checked)} />;
    case "number":
      return <NumberField value={typeof value === "number" ? value : null} label={label} onSet={onSet} />;
    case "date":
      return <input type="date" data-value {...label} value={typeof value === "string" ? value : ""} onChange={(e) => onSet(e.target.value || null)} />;
    case "datetime": {
      // Enkel een datum (ook goed in Obsidian) toont het veld als middernacht.
      const shown = typeof value === "string" ? (value.includes("T") ? value : `${value}T00:00`) : "";
      return <input type="datetime-local" data-value {...label} value={shown} onChange={(e) => onSet(e.target.value || null)} />;
    }
    case "multitext":
    case "tags":
    case "aliases": {
      const items = Array.isArray(value) ? value.map(String) : value === null ? [] : [String(value)];
      return <ListField name={key} items={items} tags={type === "tags"} onSet={onSet} />;
    }
    default: {
      const text = value === null ? "" : String(value);
      const onChange = (v: string) => onSet(v === "" ? null : v);
      // Tekst over meer regels (| in YAML): een tekstvak, anders vallen de regeleinden weg.
      return text.includes("\n") ? (
        <textarea data-value {...label} rows={Math.min(6, text.split("\n").length)} value={text} onChange={(e) => onChange(e.target.value)} />
      ) : (
        <input type="text" data-value {...label} value={text} onChange={(e) => onChange(e.target.value)} />
      );
    }
  }
}

/** Een getal: wat je typt blijft staan tot het een getal is ("1." of "-"), dan pas in de frontmatter. */
function NumberField({ value, label, onSet }: { value: number | null; label: Label; onSet: (v: PropertyValue) => void }) {
  const [text, setText] = useState(value === null ? "" : String(value));
  useEffect(() => {
    // Veranderd in de tekst van de notitie: het veld volgt.
    setText((cur) => (cur === "" ? value === null : Number(cur) === value) ? cur : value === null ? "" : String(value));
  }, [value]);
  return (
    <input
      type="number"
      step="any"
      data-value
      {...label}
      value={text}
      onChange={(e) => {
        const v = e.target.value;
        setText(v);
        if (v === "") onSet(null);
        else if (Number.isFinite(Number(v))) onSet(Number(v));
      }}
    />
  );
}

function ListField({ name, items, tags, onSet }: { name: string; items: string[]; tags: boolean; onSet: (v: PropertyValue) => void }) {
  const t = useT();
  const [text, setText] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const add = () => {
    const fresh = text
      .split(",")
      .map((s) => (tags ? s.trim().replace(/^#+/, "") : s.trim()))
      .filter((s) => s && !items.includes(s));
    setText("");
    if (fresh.length) onSet([...items, ...new Set(fresh)]);
  };
  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault();
      add();
    }
  };
  return (
    <div className="prop-list">
      {items.map((item, i) => (
        <span className="chip" key={`${i}-${item}`}>
          {item}
          <button
            type="button"
            aria-label={t("notes.props.removeItem", { item })}
            onClick={(e) => {
              const from = e.currentTarget;
              onSet(items.filter((_, j) => j !== i));
              requestAnimationFrame(() => moveFocus(input.current, from));
            }}
          >
            ×
          </button>
        </span>
      ))}
      <input
        ref={input}
        type="text"
        data-value
        aria-label={t("notes.props.addItem", { name })}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKey}
        onBlur={add}
      />
    </div>
  );
}

function AddProperty({
  body,
  types,
  names,
  onAdd,
  onCancel,
}: {
  body: string;
  types: PropertyTypes;
  names: () => string[];
  onAdd: (key: string, type: PropertyType) => void;
  onCancel: () => void;
}) {
  const t = useT();
  const listId = useId();
  const [name, setName] = useState("");
  const [chosen, setChosen] = useState<PropertyType>("text");
  const [suggestions] = useState(names);
  const key = name.trim();
  // Een naam met een type in types.json (of tags, aliases): dat type, zoals in Obsidian.
  const known = key ? typeOf(key, types) : undefined;
  const type = known ?? chosen;
  const exists = !!key && hasProperty(body, key);
  const options = known && !ADDABLE_TYPES.includes(known) ? [known, ...ADDABLE_TYPES] : ADDABLE_TYPES;
  return (
    <form
      className="prop-add"
      onSubmit={(e) => {
        e.preventDefault();
        if (key && !exists) onAdd(key, type);
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") {
          e.preventDefault();
          onCancel();
        }
      }}
    >
      <input
        type="text"
        autoFocus
        aria-label={t("notes.props.name")}
        placeholder={t("notes.props.name")}
        list={listId}
        value={name}
        onChange={(e) => setName(e.target.value)}
      />
      <datalist id={listId}>
        {suggestions.map((n) => (
          <option key={n} value={n} />
        ))}
      </datalist>
      <select aria-label={t("notes.props.type")} value={type} disabled={!!known} onChange={(e) => setChosen(e.target.value as PropertyType)}>
        {options.map((x) => (
          <option key={x} value={x}>
            {t(`notes.props.types.${x}`)}
          </option>
        ))}
      </select>
      <button className="btn btn-primary" disabled={!key || exists}>
        {t("notes.props.addButton")}
      </button>
      <button type="button" className="btn" onClick={onCancel}>
        {t("common.cancel")}
      </button>
      {exists && (
        <span className="prop-warn" role="alert">
          {t("notes.props.exists", { name: key })}
        </span>
      )}
    </form>
  );
}
