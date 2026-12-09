import { useCallback } from "react";
import { QuickPicker, type PickerOption } from "../components/QuickPicker";
import type { ItemView, OrgView } from "./items";
import { itemHint, itemPickerItems } from "./quickOpen";

/**
 * Item openen (Ctrl+O, backlog 163): de gedeelde snelkiezer van Notities en de Configs-kluis, op
 * naam, gebruikersnaam of website, met de recent geopende items (op dit toestel) bovenaan.
 */
export function ItemSwitcher({
  open,
  items,
  orgs,
  recent,
  currentId,
  onOpen,
  onClose,
  onClosed,
}: {
  open: boolean;
  items: ItemView[];
  orgs: OrgView[];
  /** Recent geopende id's (op dit toestel), nieuwste eerst. */
  recent: string[];
  currentId: string | null;
  onOpen: (id: string) => void;
  onClose: () => void;
  /** Meteen na het sluiten: hier zet de webkluis de focus op het gekozen item (backlog 209). */
  onClosed?: () => void;
}) {
  const options = useCallback(
    (q: string): PickerOption[] => {
      // Dicht: niets berekenen (de lijst sorteert alle items opnieuw bij elke selectie).
      if (!open) return [];
      const orgName = new Map(orgs.map((o) => [o.id, o.name]));
      return itemPickerItems(items, q, recent, currentId).map(({ item, recent: r }) => ({
        key: item.id,
        label: item.name,
        hint: itemHint(item, r, item.organizationId ? (orgName.get(item.organizationId) ?? "?") : undefined),
      }));
    },
    [open, items, orgs, recent, currentId],
  );
  return (
    <QuickPicker
      title="Item openen"
      open={open}
      inputLabel="Item zoeken op naam, gebruikersnaam of website"
      listLabel="Items"
      placeholder="Typ een naam, gebruikersnaam of website… (Enter opent)"
      options={options}
      empty={(q) =>
        q.trim() ? "Geen item gevonden." : items.some((i) => !i.deletedDate) ? "Geen andere items." : "Nog geen items."
      }
      footer="Sneltoets: Ctrl+O (⌘O op Mac). Recent geopende items (op dit toestel) staan bovenaan; daarna kopieer je met u en p."
      onPick={(o) => onOpen(o.key)}
      onClose={onClose}
      onClosed={onClosed}
    />
  );
}
