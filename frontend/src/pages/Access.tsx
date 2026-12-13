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

const DOOR_LABEL: Record<string, string> = {
  forward_auth: "Authentik voor NPM",
  oidc: "Aanmelden via Authentik (OIDC)",
  ldap: "LDAP via Authentik",
  access_list: "NPM access list",
  open: "Geen Authentik",
};

const ACCESS_BADGE: Record<string, { label: string; tone: "good" | "warn" | "bad" | "neutral" }> = {
  authentik: { label: "via Authentik", tone: "good" },
  mixed: { label: "deels zonder Authentik", tone: "warn" },
  open: { label: "zonder Authentik", tone: "bad" },
  none: { label: "geen host", tone: "neutral" },
};

function who(d: AccessDoor): string {
  if (d.kind === "open") return "iedereen die het adres kent (de app beslist)";
  if (d.kind === "access_list") return d.note ?? "";
  if (d.everyone) return "iedereen met een Authentik-account (geen bindings)";
  const parts = [
    ...d.groups.map((g) => `groep ${g}`),
    ...d.users.map((u) => `gebruiker ${u}`),
    ...d.policies.map((p) => `policy ${p}`),
  ];
  const joined = parts.join(d.mode === "all" ? " én " : ", ");
  return joined || d.note || "niemand";
}

function Cell({ app, user }: { app: AppAccess; user: string }) {
  if (app.members.includes(user)) {
    return <td title={`${user} kan in ${app.name}`}>✓</td>;
  }
  if (app.access === "open" || app.access === "mixed") {
    return (
      <td className="muted" title="Bereikbaar zonder Authentik: enkel de login van de app beslist">
        open
      </td>
    );
  }
  if (app.uncertain) {
    return (
      <td className="muted" title="Hangt af van een policy of een applicatie die VaultX niet vond">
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
          { id: "tweede-factor", label: "Tweede factor in Authentik" },
          { id: "tweede-factor-per-app", label: "Tweede factor per app" },
          { id: "lang-niet-aangemeld", label: "Lang niet aangemeld" },
          { id: "herstellink", label: "Herstellink" },
          { id: "sessies", label: "Sessies in Authentik" },
          { id: "tokens", label: "Tokens die nooit verlopen" },
          { id: "reputatie", label: "Mislukte aanmeldingen" },
        ]
      : []),
    ...(orgId ? [{ id: "aanvragen", label: "Toegangsaanvragen" }] : []),
    ...(matrix ? [{ id: "gebruikers-en-apps", label: "Gebruikers en apps" }] : []),
    ...(ov ? [{ id: "per-app", label: "Per app" }] : []),
  ];
  return (
    <>
      <PageHeader
        title="Toegang"
        subtitle="Wie kan in welke app, volgens de bindings in Authentik en de proxy hosts in NPM. Er verandert niets."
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
      {!orgId && <Empty>Je beheert geen organisatie.</Empty>}
      {orgId && <AccessRequestsCard orgId={orgId} />}
      {data.isLoading && <Loading />}
      <ErrorBox error={data.error} />
      {ov && !ov.authentik && (
        <div className="warn-box">
          {ov.error
            ? `Authentik is niet bereikbaar (${ov.error}). Je ziet enkel wat NPM weet.`
            : "De Authentik-API is niet ingesteld (Integraties > Authentik-API). Je ziet enkel wat NPM weet."}
        </div>
      )}
      {ov && matrix && (
        <Card id="gebruikers-en-apps" title={`Gebruikers en apps (${ov.users.length} × ${apps.length})`}>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Gebruiker</th>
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
            ✓ = mag binnen via Authentik · open = bereikbaar zonder Authentik · ? = hangt af van een policy · · = geen
            toegang
          </p>
        </Card>
      )}
      {ov && (
        <Card id="per-app" title="Per app">
          {apps.length === 0 ? (
            <Empty>Geen apps met een proxy host of Authentik-login in deze organisatie.</Empty>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>App</th>
                  <th>Deur</th>
                  <th>Wie</th>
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
