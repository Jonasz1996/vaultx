// Links > kapotte links (backlog 215, plugin links-controle): VaultX kijkt elke link eens per week na.
// Een kapotte link krijgt een chip met de reden, en Opnieuw nakijken doet dat meteen (bv. na een fout
// bij de site zelf). Niets wordt vanzelf verwijderd.

import { useMutation, useQuery } from "@tanstack/react-query";
import { useRef } from "react";
import { ApiError, api } from "../api/client";
import type { LinkCheckSummary, LinkItem } from "../api/types";
import { focusHeading, moveFocus } from "../focus";
import { locale, t } from "../i18n";

const day = { format: (d: Date) => new Intl.DateTimeFormat((locale() === "nl" ? "nl-BE" : locale()), { dateStyle: "medium" }).format(d) };

export const CHECK_BASE = "/api/v1/links/controle";

/** "Kapot: HTTP 404, sinds 9 dec 2026" (of zonder datum); leeg voor een link die niet kapot is. */
export function brokenNote(link: Pick<LinkItem, "check_status" | "check_reason" | "check_since">): string {
  if (link.check_status !== "kapot") return "";
  const since = link.check_since ? t("linksUi.check.sinceV", { v: day.format(new Date(link.check_since)) }) : "";
  return t("linksUi.check.brokenVSince", { v: link.check_reason || t("linksUi.check.doesnTAnswer"), since });
}

/** De stand van mijn links (zijbalk en kop van Kapot); niets als de plugin uit staat. */
export function useCheckSummary(on: boolean): LinkCheckSummary | undefined {
  const q = useQuery({
    queryKey: ["links", "check-summary"],
    queryFn: () => api.get<LinkCheckSummary>(CHECK_BASE),
    enabled: on,
    staleTime: 60_000,
  });
  return on ? q.data : undefined;
}

/** De kop van de lijst Kapot: hoeveel er nagekeken is en wat nog niet meetelt. */
export function summaryText(s: LinkCheckSummary | undefined): string {
  const rest = t("linksUi.check.vaultxChecksEveryLinkOnce");
  if (!s) return rest;
  const parts = [t("linksUi.check.nagekekenOfLinksLinksChecked", { nagekeken: s.nagekeken, links: s.links })];
  if (s.onbereikbaar) {
    const verb = s.onbereikbaar === 1 ? t("linksUi.check.answered") : "antwoordden";
    parts.push(t("linksUi.check.onbereikbaarVerbNotTheLast", { onbereikbaar: s.onbereikbaar, verb }));
  }
  if (s.overgeslagen) parts.push(t("linksUi.check.overgeslagenNotCheckedOnThe", { overgeslagen: s.overgeslagen }));
  return `${parts.join(", ")}. ${rest}`;
}

function message(err: unknown): string {
  if (err instanceof ApiError || err instanceof Error) return err.message;
  return t("linksUi.check.checkingDidnTWork");
}

/** In een rij van Links: de reden waarom de link kapot is, en Opnieuw nakijken. */
export function BrokenChip({
  link,
  onChecked,
  inBrokenList = false,
}: {
  link: LinkItem;
  onChecked: (link: LinkItem) => void;
  /** In de lijst Kapot: een link die weer werkt, valt daar weg. */
  inBrokenList?: boolean;
}) {
  const button = useRef<HTMLButtonElement>(null);
  const check = useMutation({
    mutationFn: () => api.post<LinkItem>(`${CHECK_BASE}/${link.id}`, {}),
    onSuccess: (r) => {
      // Werkt de link weer, dan verdwijnen de chip en deze knop: de focus naar de titel van de link, of
      // naar de kop van de lijst als de rij wegvalt (backlog 230). Nog kapot: de knop krijgt ze terug.
      const from = button.current;
      if (r.check_status !== "kapot" && from) {
        const title = inBrokenList ? null : from.closest("li")?.querySelector<HTMLElement>("a.link-title");
        if (!moveFocus(title, from)) focusHeading(from);
      }
      onChecked(r);
    },
  });
  return (
    <>
      <span className="chip chip-warn" title={t("linksUi.check.vaultxChecksEveryLinkOnce2")}>
        {brokenNote(link)}
      </span>
      <button ref={button} className="btn-link small" disabled={check.isPending} onClick={() => check.mutate()}>
        {check.isPending ? t("linksUi.check.working") : t("linksUi.check.checkAgain")}
        <span className="sr-only">: {link.name || link.url}</span>
      </button>
      {check.error ? (
        <span className="small error-text" role="alert">
          {message(check.error)}
        </span>
      ) : null}
    </>
  );
}
