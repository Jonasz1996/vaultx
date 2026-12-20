import { useCallback, useMemo } from "react";
import type { LinkCollection, QuickLink } from "../api/types";
import { QuickPicker, type PickerOption } from "../components/QuickPicker";
import { linkHint, linkLabel, linkPickerItems } from "./quickOpen";
import { t } from "../i18n";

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
      title={t("linksUi.linkSwitcher.openLink")}
      open={open}
      inputLabel={t("linksUi.linkSwitcher.searchLinkByTitleAddress")}
      listLabel="Links"
      placeholder={t("linksUi.linkSwitcher.typeATitleAddressOr")}
      options={options}
      empty={(q) =>
        loading ? t("linksUi.linkSwitcher.loadingLinks") : q.trim() ? t("linksUi.linkSwitcher.noLinkFound") : links.length ? t("linksUi.linkSwitcher.noLinks") : t("linksUi.linkSwitcher.noLinksYet")
      }
      footer={
        <>
          {t("linksUi.linkSwitcher.shortcutCtrlOOOn")}
          {truncated && t("linksUi.linkSwitcher.youHaveManyLinksHere")}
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
