// Links > Selecteren (backlog 210): wat je aanvinkte in één keer verplaatsen, taggen, vastpinnen of
// verwijderen, zoals de bulkacties van Linkwarden. Eén oproep naar de server; alles of niets. Met de plugin
// links-leeslijst (backlog 258) ook op de leeslijst zetten of gelezen.

import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { LinkCollection, LinkTag } from "../api/types";
import { ErrorBox } from "../components/ui";
import { moveFocus } from "../focus";
import { t, t as tx, useT } from "../i18n";
import { parseTags } from "./selection";

export type LinkBulkAction = "move" | "tag" | "untag" | "pin" | "unpin" | "delete" | "later" | "read";

interface BulkBody {
  action: LinkBulkAction;
  collection_id?: string | null;
  tags?: string[];
}

const links = (n: number) => `${n} ${n === 1 ? "link" : "links"}`;

/** Wat de balk na een geslaagde actie meldt. */
export function bulkDone(action: LinkBulkAction, changed: number): string {
  if (changed === 0) return tx("linksUi.bulk.nothingChangedTheSelectionAlready");
  switch (action) {
    case "move":
      return tx("linksUi.bulk.vMoved", { v: links(changed) });
    case "tag":
      return tx("linksUi.bulk.tagAddedToV", { v: links(changed) });
    case "untag":
      return tx("linksUi.bulk.tagRemovedFromV", { v: links(changed) });
    case "pin":
      return tx("linksUi.bulk.vPinned", { v: links(changed) });
    case "unpin":
      return tx("linksUi.bulk.vUnpinned", { v: links(changed) });
    case "delete":
      return tx("linksUi.bulk.vDeleted", { v: links(changed) });
    case "later":
    case "read":
      return t(`links.reading.bulkDone.${action}`, { count: changed });
  }
}

export function LinkBulkBar({
  picked,
  loaded,
  total,
  tree,
  tags,
  readingOn = false,
  onPickAll,
  onDone,
}: {
  /** De aangevinkte id's, in de volgorde van de lijst. */
  picked: string[];
  /** Hoeveel links er nu geladen zijn (Alles selecteren neemt enkel die). */
  loaded: number;
  total: number;
  tree: { col: LinkCollection; depth: number }[];
  tags: LinkTag[];
  /** Plugin links-leeslijst (backlog 258): Later lezen en Gelezen. */
  readingOn?: boolean;
  onPickAll: (all: boolean) => void;
  onDone: () => void;
}) {
  const [target, setTarget] = useState("");
  const [tagText, setTagText] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [done, setDone] = useState("");
  const tr = useT();
  const tagList = parseTags(tagText);
  const bar = useRef<HTMLDivElement>(null);
  const pickAll = useRef<HTMLInputElement>(null);
  // Een nieuwe selectie: de melding van de vorige actie hoort er niet meer bij.
  useEffect(() => {
    if (picked.length) setDone("");
  }, [picked.length]);
  const act = useMutation({
    mutationFn: (body: BulkBody) => api.post<{ changed: number }>("/api/v1/links/bulk", { ids: picked, ...body }),
    onSuccess: (r, body) => {
      setConfirmDelete(false);
      setDone(bulkDone(body.action, r.changed));
      if (body.action === "tag" || body.action === "untag") setTagText("");
      // De selectie is leeg, dus elke knop blijft uit: de focus naar "Alles selecteren", vlak naast de
      // melding (backlog 230). Anders stond ze op <body> en begon het toetsenbord weer bovenaan.
      moveFocus(pickAll.current, bar.current);
      onDone();
    },
  });
  const run = (body: BulkBody) => {
    setDone("");
    act.mutate(body);
  };
  const n = picked.length;
  const none = n === 0 || act.isPending;
  const all = loaded > 0 && n === loaded;
  return (
    <div ref={bar} className="wv-bulk links-bulk" role="region" aria-label={tx("linksUi.bulk.bulkActions")}>
      <span className="check">
        <input
          ref={pickAll}
          type="checkbox"
          checked={all}
          onChange={(e) => onPickAll(e.target.checked)}
          aria-label={tx("linksUi.bulk.selectAll")}
        />
        <span role="status">{n ? tx("linksUi.bulk.nSelected", { n }) : done || tx("linksUi.bulk.nothingSelected")}</span>
      </span>
      <span className="row">
        <select aria-label={tx("linksUi.bulk.toCollection")} value={target} onChange={(e) => setTarget(e.target.value)}>
          <option value="">{tx("linksUi.bulk.withoutCollection")}</option>
          {tree.map(({ col, depth }) => (
            <option key={col.id} value={col.id}>
              {"  ".repeat(Math.min(depth, 6))}
              {col.name}
            </option>
          ))}
        </select>
        <button className="btn" disabled={none} onClick={() => run({ action: "move", collection_id: target || null })}>
          {tx("linksUi.bulk.move")}
        </button>
      </span>
      <span className="row">
        <input
          aria-label={tx("linksUi.bulk.tagsForTheSelection")}
          placeholder={tx("linksUi.bulk.tagAnotherTag")}
          list="links-bulk-tags"
          value={tagText}
          onChange={(e) => setTagText(e.target.value)}
        />
        <datalist id="links-bulk-tags">
          {tags.map((t) => (
            <option key={t.id} value={t.name} />
          ))}
        </datalist>
        <button className="btn" disabled={none || !tagList.length} onClick={() => run({ action: "tag", tags: tagList })}>
          {tx("linksUi.bulk.addTag")}
        </button>
        <button className="btn" disabled={none || !tagList.length} onClick={() => run({ action: "untag", tags: tagList })}>
          {tx("linksUi.bulk.removeTag")}
        </button>
      </span>
      <button className="btn" disabled={none} onClick={() => run({ action: "pin" })}>
        {tx("linksUi.bulk.pin")}
      </button>
      <button className="btn" disabled={none} onClick={() => run({ action: "unpin" })}>
        {tx("linksUi.bulk.unpin")}
      </button>
      {readingOn && (
        <>
          <button className="btn" disabled={none} onClick={() => run({ action: "later" })}>
            {tr("links.reading.later")}
          </button>
          <button className="btn" disabled={none} onClick={() => run({ action: "read" })}>
            {tr("links.reading.read")}
          </button>
        </>
      )}
      <button
        className={confirmDelete ? "btn btn-danger" : "btn"}
        disabled={none}
        onClick={() => (confirmDelete ? run({ action: "delete" }) : setConfirmDelete(true))}
      >
        {confirmDelete ? tx("linksUi.bulk.sureDeleteV", { v: links(n) }) : tx("linksUi.bulk.delete")}
      </button>
      {total > loaded && (
        <span className="muted small">
          {tx("linksUi.bulk.selectAllTakesThe")} {loaded} {tx("linksUi.bulk.loadedLinksWith")} <em>{tx("linksUi.bulk.loadMore")}</em> {tx("linksUi.bulk.atTheBottomMoreAre")}
        </span>
      )}
      <ErrorBox error={act.error} />
    </div>
  );
}
