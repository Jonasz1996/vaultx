// SSO-migratie > Opruimen in Authentik (backlog 201): applicaties waarvan de host uit NPM weg is,
// providers zonder applicatie en applicaties zonder aanmelding in 90 dagen. Enkel lezen, enkel voor
// instantiebeheerders; verwijderen gebeurt in Authentik zelf.
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AuthentikCleanup, CleanupItem, CleanupReason } from "../api/types";
import { formatDate } from "../format";
import { Card, Empty, ErrorBox, Loading } from "./ui";
import { t } from "../i18n";

export function AuthentikCleanupCard() {
  const q = useQuery({
    queryKey: ["sso-cleanup"],
    queryFn: () => api.get<AuthentikCleanup>("/api/v1/sso-migration/opruimen"),
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  });
  return (
    <Card
      title={t("authentikUi.authentikCleanup.cleanUpInAuthentik")}
      actions={
        <button className="btn small" onClick={() => void q.refetch()} disabled={q.isFetching}>
          {q.isFetching ? t("authentikUi.authentikCleanup.working") : t("authentikUi.authentikCleanup.checkAgain")}
        </button>
      }
    >
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error} />
      {q.data && <CleanupBody d={q.data} />}
    </Card>
  );
}

function CleanupBody({ d }: { d: AuthentikCleanup }) {
  if (!d.authentik) return <p className="small muted">{d.error ?? t("authentikUi.authentikCleanup.authentikIsNotReachable")}</p>;
  return (
    <>
      {d.warnings.length > 0 && (
        <div className="warn-box small">
          {d.warnings.map((w) => (
            <div key={w}>{w}</div>
          ))}
        </div>
      )}
      {d.items.length === 0 ? (
        <Empty>
          {t("authentikUi.authentikCleanup.nothingToCleanUpEvery")} {d.days} {t("authentikUi.authentikCleanup.daysAndEveryProviderBelongs")}
        </Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("authentikUi.authentikCleanup.name")}</th>
                <th>{t("authentikUi.authentikCleanup.kind")}</th>
                <th>{t("authentikUi.authentikCleanup.why")}</th>
                <th>
                  <span className="sr-only">In Authentik</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {d.items.map((i) => (
                <CleanupRow key={`${i.type}-${i.slug ?? i.provider_pk}`} i={i} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="small muted">
        {t("authentikUi.authentikCleanup.readOnlyYouDeleteIn")} {d.checked.applications} {t("authentikUi.authentikCleanup.applicationsOfWhich")} {d.checked.with_events} {t("authentikUi.authentikCleanup.withSignInsAnLdap")}
      </p>
    </>
  );
}

function when(r: CleanupReason): string {
  if (!r.since) return "";
  return r.code === "host_weg" ? t("authentikUi.authentikCleanup.sinceDate", { date: formatDate(r.since) }) : t("authentikUi.authentikCleanup.lastSignInDate", { date: formatDate(r.since) });
}

function CleanupRow({ i }: { i: CleanupItem }) {
  return (
    <tr>
      <td>
        {i.name}
        {i.slug && i.slug !== i.name && <div className="small muted mono">{i.slug}</div>}
      </td>
      <td className="small">
        {i.type === "application" ? t("authentikUi.authentikCleanup.application") : "Provider"} · {i.method_label}
      </td>
      <td className="small">
        {i.reasons.map((r) => (
          <div key={r.code}>
            {r.message}
            {r.since && <span className="muted"> ({when(r)})</span>}
          </div>
        ))}
      </td>
      <td>
        {i.link && (
          <a href={i.link} target="_blank" rel="noreferrer">
            {t("authentikUi.authentikCleanup.openInAuthentik")}<span className="sr-only">: {i.name}</span>
          </a>
        )}
      </td>
    </tr>
  );
}
