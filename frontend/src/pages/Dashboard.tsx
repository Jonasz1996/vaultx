import { useQuery } from "@tanstack/react-query";
import { Suspense } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { useMe, usePluginOn } from "../api/hooks";
import type { Application, Dashboard } from "../api/types";
import { StatusBadge } from "../components/statusBadge";
import { Card, Empty, ErrorBox, Loading, PageHeader, Stat } from "../components/ui";
import { formatDate, roleLabels, userLabel } from "../format";
import { useT } from "../i18n";
import { page } from "../lazyPage";

// Het dashboard zit in de eerste download; deze delen laden apart (backlog 281). De auditlog brengt de
// teksten voor elke soort gebeurtenis mee, Nieuw in deze versie en de Authentik-kaart zijn voor beheerders.
const AuditTable = page(() => import("../components/AuditTable"), "AuditTable");
const AuthentikEventsCard = page(() => import("../components/authentikEvents"), "AuthentikEventsCard");
const ReleaseNotice = page(() => import("./systemReleases"), "ReleaseNotice");

export function DashboardPage() {
  const t = useT();
  const { data: me } = useMe();
  const { data, error, isLoading } = useQuery({
    queryKey: ["dashboard"],
    queryFn: () => api.get<Dashboard>("/api/v1/dashboard"),
  });
  const npmOn = usePluginOn("npm");
  const authentikOn = usePluginOn("authentik");
  const systemOn = usePluginOn("systeemstatus");
  const catalog = useQuery({
    queryKey: ["catalog", "", ""],
    queryFn: () => api.get<Application[]>("/api/v1/catalog"),
    enabled: npmOn,
  });
  if (isLoading) return <Loading />;
  if (error || !data) return <ErrorBox error={error} />;
  const orgs = me?.memberships.filter((m) => m.team_id === null) ?? [];
  const apps = catalog.data ?? [];
  const protectedCount = apps.filter((a) => a.status === "protected").length;
  const severity = ["offline", "unprotected", "unknown", "restricted", "protected", "removed"];
  const attention = apps
    .filter((a) => ["unknown", "unprotected", "offline"].includes(a.status) || a.warning_count > 0)
    .sort((x, y) => severity.indexOf(x.status) - severity.indexOf(y.status) || y.warning_count - x.warning_count);
  return (
    <>
      <PageHeader title={t("nav.dashboard")} subtitle={me ? t("dashboard.welcome", { name: userLabel(me) }) : undefined} />
      {me?.is_admin ? (
        <div className="stats">
          <Stat label={t("dashboard.users")} value={data.users_total} hint={t("dashboard.active", { count: data.users_active })} />
          <Stat label={t("dashboard.admins")} value={data.admins} />
          <Stat label={t("dashboard.organizations")} value={data.organizations} />
          <Stat label={t("dashboard.teams")} value={data.teams} />
          <Stat label={t("dashboard.sessions")} value={data.active_sessions} />
          <Stat label={t("dashboard.logins24")} value={data.logins_24h} />
          <Stat label={t("dashboard.denied24")} value={data.denied_24h} />
          <Stat label={t("dashboard.apps")} value={apps.length} hint={t("dashboard.viaAuthentik", { count: protectedCount })} />
        </div>
      ) : (
        <div className="stats">
          <Stat label={t("dashboard.myOrganizations")} value={data.organizations} />
          <Stat label={t("dashboard.myTeams")} value={data.teams} />
          <Stat label={t("dashboard.apps")} value={apps.length} hint={t("dashboard.viaAuthentik", { count: protectedCount })} />
        </div>
      )}
      {me?.is_admin && systemOn && (
        <Suspense fallback={null}>
          <ReleaseNotice />
        </Suspense>
      )}
      {data.warnings.length > 0 && (
        <div className="warn-box">
          {data.warnings.map((w) => (
            <div key={`${w.kind}-${w.organization_id}-${w.message}`}>
              <strong>{w.message}</strong>
              {w.since && <> {t("dashboard.since", { date: formatDate(w.since) })}</>}
              {w.link && (
                <>
                  {" "}
                  <Link to={w.link}>{t("dashboard.view")}</Link>
                </>
              )}
            </div>
          ))}
        </div>
      )}
      {me?.is_admin && authentikOn && (
        <Suspense fallback={null}>
          <AuthentikEventsCard />
        </Suspense>
      )}
      {apps.length > 0 && (
        <Card
          title={t("dashboard.attention", { count: attention.length })}
          actions={<Link to="/catalog">{t("dashboard.openCatalog")}</Link>}
        >
          {attention.length === 0 ? (
            <Empty>{t("dashboard.allGood")}</Empty>
          ) : (
            <ul className="plain-list">
              {attention.slice(0, 8).map((a) => (
                <li key={a.id} className="row wrap">
                  <Link to={`/catalog/${a.organization_id}/${a.id}`}>{a.name}</Link>
                  <StatusBadge status={a.status} />
                  {a.warning_count > 0 && (
                    <span className="muted small">
                      {a.hosts.flatMap((h) => h.warnings).map((w) => w.message)[0]}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
      )}
      <div className="grid-2">
        <Card title={t("dashboard.memberships")}>
          {orgs.length === 0 ? (
            <Empty>{t("dashboard.noMemberships")}</Empty>
          ) : (
            <ul className="plain-list">
              {orgs.map((m) => (
                <li key={m.id}>
                  <Link to={`/organizations/${m.organization_id}`}>{m.organization_name}</Link>
                  <span className="muted"> · {roleLabels[m.role] ?? m.role}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title={t("dashboard.recent")} actions={<Link to="/audit">{t("dashboard.viewAll")}</Link>}>
          {data.recent_events.length === 0 ? (
            <Empty>{t("dashboard.noEvents")}</Empty>
          ) : (
            <Suspense fallback={<Loading />}>
              <AuditTable items={data.recent_events} compact />
            </Suspense>
          )}
        </Card>
      </div>
    </>
  );
}
