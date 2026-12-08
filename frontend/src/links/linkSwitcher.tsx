import { useCallback, useMemo } from "react";
import type { LinkCollection, QuickLink } from "../api/types";
import { QuickPicker, type PickerOption } from "../components/QuickPicker";
import { linkHint, linkLabel, linkPickerItems } from "./quickOpen";

/**
 * Link openen (Ctrl+O, backlog 170): de gedeelde snelkiezer van Notities, de Configs-kluis en de
 * webkluis, op titel, adres of tag (#tag: enkel tags), met de recent geopende (op dit toestel)
 * bovenaan. Enter opent de link in een nieuw tabblad.
 */
export function LinkSwitcher({
  open,
  links,
  loading,
  truncated,
  collections,
  recent,
  onOpen,
  onClose,
}: {
  open: boolean;
  links: QuickLink[];
  loading: boolean;
  truncated: boolean;
  collections: LinkCollection[];
  /** Recent geopende id's (op dit toestel), nieuwste eerst. */
  recent: string[];
  onOpen: (link: QuickLink) => void;
  onClose: () => void;
}) {
  const options = useCallback(
    (q: string): PickerOption[] => {
      if (!open) return [];
      const colName = new Map(collections.map((c) => [c.id, c.name]));
      return linkPickerItems(links, q, recent).map(({ link, recent: r }) => ({
        key: link.id,
        label: linkLabel(link),
        hint: linkHint(link, r, link.collection_id ? colName.get(link.collection_id) : undefined),
      }));
    },
    [open, links, collections, recent],
  );
  const byId = useMemo(() => new Map(links.map((l) => [l.id, l])), [links]);
  return (
    <QuickPicker
      title="Link openen"
      open={open}
      inputLabel="Link zoeken op titel, adres of tag"
      listLabel="Links"
      placeholder="Typ een titel, adres of #tag… (Enter opent in een nieuw tabblad)"
      options={options}
      empty={(q) =>
        loading ? "Links laden…" : q.trim() ? "Geen link gevonden." : links.length ? "Geen links." : "Nog geen links."
      }
      footer={
        <>
          Sneltoets: Ctrl+O (⌘O op Mac). Recent geopende links (op dit toestel) staan bovenaan; #tag zoekt
          enkel in tags.
          {truncated && " Je hebt veel links: hier staan de nieuwste 5000, de zoekbalk zoekt in alles."}
        </>
      }
      onPick={(o) => {
        const link = byId.get(o.key);
        if (link) onOpen(link);
      }}
      onClose={onClose}
    />
  );
}
