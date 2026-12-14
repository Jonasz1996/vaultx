import { useCallback } from "react";
import { QuickPicker, type PickerOption } from "../components/QuickPicker";
import type { ItemView, OrgView } from "./items";
import { itemHint, itemPickerItems } from "./quickOpen";
import { useT } from "../i18n";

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
  const t = useT();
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
      title={t("items.itemSwitcher.title")}
      open={open}
      inputLabel={t("items.itemSwitcher.searchLabel")}
      listLabel="Items"
      placeholder={t("items.itemSwitcher.placeholder")}
      options={options}
      empty={(q) =>
        q.trim() ? t("items.itemSwitcher.notFound") : items.some((i) => !i.deletedDate) ? t("items.itemSwitcher.noOthers") : t("items.itemSwitcher.noItems")
      }
      footer={t("items.itemSwitcher.hint")}
      onPick={(o) => onOpen(o.key)}
      onClose={onClose}
      onClosed={onClosed}
    />
  );
}
