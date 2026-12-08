/**
 * Wachtwoordgezondheid per item als badges (backlog 117): in *Apps controleren…* en op SSO >
 * Overzicht. Zwak en hergebruikt rekent de browser uit de ontgrendelde kluis; welke items gelekt
 * zijn onthoudt de server (enkel ids), dus dat is ook bekend als de kluis dicht is.
 */
import { useQuery } from "@tanstack/react-query";
import { Fragment } from "react";
import { api } from "../api/client";
import { Badge } from "../components/ui";
import { LEAKS_KEY, type LeakState } from "./health";

const TITLE: Record<string, string> = {
  gelekt: "Dit wachtwoord staat in een gekend datalek (Have I Been Pwned)",
  zwak: "Kort of voorspelbaar wachtwoord",
  hergebruikt: "Hetzelfde wachtwoord als bij een ander item",
};

/** Wat de server van de laatste controle op gelekte wachtwoorden onthield. */
export function useSavedLeaks(enabled: boolean) {
  return useQuery({
    queryKey: LEAKS_KEY,
    enabled,
    queryFn: () => api.get<LeakState>("/api/v1/password-health/leaks"),
    staleTime: 60_000,
  });
}

export function ProblemBadges({ problems }: { problems: string[] }) {
  return (
    <>
      {problems.map((p) => (
        <Fragment key={p}>
          {" "}
          <Badge tone={p === "gelekt" ? "bad" : "warn"} title={TITLE[p]}>
            {p}
          </Badge>
        </Fragment>
      ))}
    </>
  );
}
