/**
 * Wachtwoordgezondheid per item als badges (backlog 117): in *Apps controleren…* en op SSO >
 * Overzicht. Zwak en hergebruikt rekent de browser uit de ontgrendelde kluis; welke items gelekt
 * zijn onthoudt de server (enkel ids), dus dat is ook bekend als de kluis dicht is.
 */
import { useQuery } from "@tanstack/react-query";
import { Fragment } from "react";
import { api, ApiError } from "../api/client";
import { Badge, ErrorBox } from "../components/ui";
import { useT } from "../i18n";
import { LEAKS_KEY, leakcheckDown, type LeakState } from "./health";

/** De problemen die `problemsOf` geeft (Nederlandse codes), met een vertaling in vault.problems.<code>. */
const KNOWN = new Set(["gelekt", "zwak", "hergebruikt"]);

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
  const t = useT();
  return (
    <>
      {problems.map((p) => (
        <Fragment key={p}>
          {" "}
          <Badge
            tone={p === "gelekt" ? "bad" : "warn"}
            title={KNOWN.has(p) ? t(`vault.problems.${p}.title`) : undefined}
          >
            {KNOWN.has(p) ? t(`vault.problems.${p}.label`) : p}
          </Badge>
        </Fragment>
      ))}
    </>
  );
}

/**
 * Webcheck 13/12: kan VaultX Have I Been Pwned niet bereiken, dan een rustige melding met wat je kunt
 * doen in plaats van een kale fout (502). `reason` komt van de server (bv. "ConnectError").
 */
export function LeakcheckNotice({ error, reason }: { error: unknown; reason?: string | null }) {
  const t = useT();
  const down = leakcheckDown(error);
  if (!down && !(reason && !error)) return <ErrorBox error={error} />;
  const why =
    reason ??
    (error instanceof ApiError && error.code !== "leakcheck_unreachable" ? `HTTP ${error.status}` : null);
  return (
    <div className="warn-box small" role="status">
      <strong>{t("vault.leakcheck.title")}</strong> {t("vault.leakcheck.unreachable", { reason: why ? ` (${why})` : "" })}
    </div>
  );
}
