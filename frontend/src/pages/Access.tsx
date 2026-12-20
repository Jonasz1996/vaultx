// Toegangsoverzicht "wie kan waar in" (N3): per organisatie een matrix van gebruikers en apps,
// uit de Authentik-bindings en de proxy hosts in NPM. Enkel lezen.

import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router";
import { api } from "../api/client";
import { canManageOrg, useMe } from "../api/hooks";
import type { AccessDoor, AccessOverview, AppAccess, Organization, Page } from "../api/types";
import { AccessRequestsCard } from "../components/accessRequests";
import { AuthentikAppMfaCard } from "../components/authentikAppMfa";
import { AuthentikInactiveCard } from "../components/authentikInactive";
import { AuthentikMfaCard } from "../components/authentikMfa";
import { AuthentikRecoveryCard } from "../components/authentikRecovery";
import { AuthentikReputationCard } from "../components/authentikReputation";
import { AuthentikSessionsCard } from "../components/authentikSessions";
import { AuthentikTokensCard } from "../components/authentikTokens";
import { PageToc, useHashScroll, type TocItem } from "../components/pageToc";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { t } from "../i18n";

const DOOR_LABEL: Record<string, string> = {
  get forward_auth() { return t("authentikUi.access.authentikForNpm"); },
  get oidc() { return t("authentikUi.access.signInThroughAuthentikOidc"); },
  ldap: "LDAP via Authentik",
  access_list: "NPM access list",
  get open() { return t("authentikUi.access.noAuthentik"); },
};

const ACCESS_BADGE: Record<string, { label: string; tone: "good" | "warn" | "bad" | "neutral" }> = {
  authentik: { label: "via Authentik", tone: "good" },
  mixed: { get label() { return t("authentikUi.access.partlyWithoutAuthentik"); }, tone: "warn" },
  open: { get label() { return t("authentikUi.access.withoutAuthentik"); }, tone: "bad" },
  none: { get label() { return t("authentikUi.access.noHost"); }, tone: "neutral" },
};

function who(d: AccessDoor): string {
  if (d.kind === "open") return t("authentikUi.access.everyoneWhoKnowsTheAddress");
  if (d.kind === "access_list") return d.note ?? "";
  if (d.everyone) return t("authentikUi.access.everyoneWithAnAuthentikAccount");
  const parts = [
    ...d.groups.map((g) => t("authentikUi.access.groupG", { g })),
    ...d.users.map((u) => t("authentikUi.access.userU", { u })),
    ...d.policies.map((p) => `policy ${p}`),
  ];
  const joined = parts.join(d.mode === "all" ? ` ${t("authentikUi.access.andAlso")} ` : ", ");
  return joined || d.note || t("authentikUi.access.nobody");
}

function Cell({ app, user }: { app: AppAccess; user: string }) {
  if (app.members.includes(user)) {
    return <td title={t("authentikUi.access.userCanGetIntoName", { user, name: app.name })}>✓</td>;
  }
  if (app.access === "open" || app.access === "mixed") {
    return (
      <td className="muted" title={t("authentikUi.access.reachableWithoutAuthentikOnlyThe")}>
        open
      </td>
    );
  }
  if (app.uncertain) {
    return (
      <td className="muted" title={t("authentikUi.access.dependsOnAPolicyOr")}>
        ?
      </td>
    );
  }
  return <td className="muted">·</td>;
}

export function AccessPage() {
  const { data: me } = useMe();
  const [params, setParams] = useSearchParams();
  useHashScroll();
  const orgs = useQuery({
    queryKey: ["orgs"],
    queryFn: () => api.get<Page<Organization>>("/api/v1/organizations", { limit: 200 }),
  });
  const manageable = (orgs.data?.items ?? []).filter((o) => canManageOrg(me, o.id));
  const orgId = params.get("organization_id") || manageable[0]?.id || "";
  const data = useQuery({
    queryKey: ["access-overview", orgId],
    queryFn: () => api.get<AccessOverview>(`/api/v1/organizations/${orgId}/access-overview`),
    enabled: Boolean(orgId),
  });
  if (orgs.isLoading) return <Loading />;
  if (orgs.error) return <ErrorBox error={orgs.error} />;
  const ov = data.data;
  const apps = ov?.apps.filter((a) => a.access !== "none") ?? [];
  const matrix = Boolean(ov && apps.length > 0 && ov.users.length > 0);
  // Inhoud bovenaan (backlog 241), in de volgorde van de kaarten; elke kaart heeft een eigen adres.
  const toc: TocItem[] = [
    ...(me?.is_admin
      ? [
          { id: "tweede-factor", label: t("authentikUi.access.secondFactorInAuthentik") },
          { id: "tweede-factor-per-app", label: t("authentikUi.access.secondFactorPerApp") },
          { id: "lang-niet-aangemeld", label: t("authentikUi.access.notSignedInForA") },
          { id: "herstellink", label: t("authentikUi.access.recoveryLink") },
          { id: "sessies", label: t("authentikUi.access.sessionsInAuthentik") },
          { id: "tokens", label: t("authentikUi.access.tokensThatNeverExpire") },
          { id: "reputatie", label: t("authentikUi.access.failedSignIns") },
        ]
      : []),
    ...(orgId ? [{ id: "aanvragen", label: t("authentikUi.access.accessRequests") }] : []),
    ...(matrix ? [{ id: "gebruikers-en-apps", label: t("authentikUi.access.usersAndApps") }] : []),
    ...(ov ? [{ id: "per-app", label: "Per app" }] : []),
  ];
  return (
    <>
      <PageHeader
        title={t("authentikUi.access.access")}
        subtitle={t("authentikUi.access.whoCanGetIntoWhich")}
        actions={
          manageable.length > 1 && (
            <select
              value={orgId}
              onChange={(e) => {
                const next = new URLSearchParams(params);
                next.set("organization_id", e.target.value);
                setParams(next);
              }}
            >
              {manageable.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </select>
          )
        }
      />
      <PageToc items={toc} />
      {me?.is_admin && <AuthentikMfaCard />}
      {me?.is_admin && <AuthentikAppMfaCard />}
      {me?.is_admin && <AuthentikInactiveCard />}
      {me?.is_admin && <AuthentikRecoveryCard />}
      {me?.is_admin && <AuthentikSessionsCard />}
      {me?.is_admin && <AuthentikTokensCard />}
      {me?.is_admin && <AuthentikReputationCard />}
      {!orgId && <Empty>{t("authentikUi.access.youDonTManageAny")}</Empty>}
      {orgId && <AccessRequestsCard orgId={orgId} />}
      {data.isLoading && <Loading />}
      <ErrorBox error={data.error} />
      {ov && !ov.authentik && (
        <div className="warn-box">
          {ov.error
            ? t("authentikUi.access.authentikIsNotReachableError", { error: ov.error })
            : t("authentikUi.access.theAuthentikApiIsNot")}
        </div>
      )}
      {ov && matrix && (
        <Card id="gebruikers-en-apps" title={t("authentikUi.access.usersAndAppsUserscountAppscount", { usersCount: ov.users.length, appsCount: apps.length })}>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("authentikUi.access.user")}</th>
                  {apps.map((a) => (
                    <th key={a.application_id} title={a.doors.map((d) => d.label).join(", ")}>
                      {a.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {ov.users.map((u) => (
                  <tr key={u}>
                    <td>{u}</td>
                    {apps.map((a) => (
                      <Cell key={a.application_id} app={a} user={u} />
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="small muted">
            {t("authentikUi.access.mayGetInThroughAuthentik")}
          </p>
        </Card>
      )}
      {ov && (
        <Card id="per-app" title="Per app">
          {apps.length === 0 ? (
            <Empty>{t("authentikUi.access.noAppsWithAProxy")}</Empty>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>App</th>
                  <th>{t("authentikUi.access.door")}</th>
                  <th>{t("authentikUi.access.who")}</th>
                </tr>
              </thead>
              <tbody>
                {apps.flatMap((a) =>
                  a.doors.map((d, i) => (
                    <tr key={`${a.application_id}-${i}`}>
                      <td>
                        {i === 0 && (
                          <>
                            <Link to={`/catalog/${orgId}/${a.application_id}`}>{a.name}</Link>{" "}
                            <Badge tone={ACCESS_BADGE[a.access].tone}>{ACCESS_BADGE[a.access].label}</Badge>
                          </>
                        )}
                      </td>
                      <td>
                        {DOOR_LABEL[d.kind] ?? d.kind}
                        <div className="small muted">
                          {d.label}
                          {d.authentik_slug && d.authentik_slug !== d.label ? ` · ${d.authentik_slug}` : ""}
                        </div>
                      </td>
                      <td>
                        {who(d)}
                        {d.kind !== "open" && d.kind !== "access_list" && d.members.length > 0 && (
                          <div className="small muted">{d.members.join(", ")}</div>
                        )}
                        {d.uncertain && d.note && <div className="small muted">{d.note}</div>}
                      </td>
                    </tr>
                  )),
                )}
              </tbody>
            </table>
          )}
        </Card>
      )}
    </>
  );
}
