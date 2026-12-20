import {
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../api/client";
import { canManageOrg, useMe } from "../api/hooks";
import type {
  NpmConnection,
  Organization,
  Page,
  SyncResult,
} from "../api/types";
import { ConnectionForm, type ConnectionValues } from "../components/catalog";
import {
  Badge,
  Card,
  Empty,
  ErrorBox,
  Loading,
  Modal,
  PageHeader,
} from "../components/ui";
import { formatDate, relative } from "../format";
import { t } from "../i18n";

export function SyncStatus({ c }: { c: NpmConnection }) {
  if (!c.last_sync_status) return <Badge>{t("npmUi.npmConnections.notSynchronizedYet")}</Badge>;
  return c.last_sync_status === "ok" ? (
    <Badge tone="good" title={c.last_sync_at ?? ""}>
      OK · {relative(c.last_sync_at)}
    </Badge>
  ) : (
    <Badge tone="bad" title={c.last_sync_error ?? ""}>
      {t("npmUi.npmConnections.error")} {relative(c.last_sync_at)}
    </Badge>
  );
}

/** Shown when NPM returned no proxy hosts at all (usually missing rights). */
export function zeroHostsHint(): string {
  return t("npmUi.npmConnections.zeroHostsHint");
}

export function syncSummary(r: SyncResult): string {
  const text =
    t("npmUi.npmConnections.hostsTotalHostsReadHosts", { hosts_total: r.hosts_total, hosts_new: r.hosts_new, hosts_updated: r.hosts_updated, hosts_removed: r.hosts_removed }) +
    t("npmUi.npmConnections.applicationsCreatedApplicationsCreatedApplications", { applications_created: r.applications_created, applications_updated: r.applications_updated });
  return r.hosts_total === 0 ? `${text} ${zeroHostsHint()}` : text;
}

/** Tijdstip, resultaat of fout van de laatste keer uitlezen, voor in een tabelcel of detailpagina. */
export function LastSync({
  c,
  result,
}: {
  c: NpmConnection;
  result?: string | null;
}) {
  return (
    <>
      <SyncStatus c={c} />
      {c.last_sync_at && (
        <div className="muted small">{formatDate(c.last_sync_at)}</div>
      )}
      {c.last_sync_status === "error" ? (
        <div className="small" style={{ color: "var(--bad-fg)" }}>
          {c.last_sync_error}
        </div>
      ) : result ? (
        <div className="small">{result}</div>
      ) : (
        c.last_sync_status === "ok" &&
        c.host_count === 0 && (
          <div className="small muted">{zeroHostsHint()}</div>
        )
      )}
    </>
  );
}

export function NpmConnectionsPage() {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const [createOrg, setCreateOrg] = useState("");
  const [lastSync, setLastSync] = useState<{ id: string; text: string } | null>(
    null,
  );

  const orgs = useQuery({
    queryKey: ["orgs"],
    queryFn: () =>
      api.get<Page<Organization>>("/api/v1/organizations", { limit: 200 }),
  });
  const orgList = orgs.data?.items ?? [];
  const conns = useQueries({
    queries: orgList.map((o) => ({
      queryKey: ["npm", o.id],
      queryFn: () =>
        api.get<NpmConnection[]>(
          `/api/v1/organizations/${o.id}/npm-connections`,
        ),
    })),
  });
  const manageable = orgList.filter((o) => canManageOrg(me, o.id));

  const create = useMutation({
    mutationFn: (v: ConnectionValues) =>
      api.post<NpmConnection>(
        `/api/v1/organizations/${createOrg}/npm-connections`,
        v,
      ),
    onSuccess: (c) => {
      setCreating(false);
      void qc.invalidateQueries({ queryKey: ["npm", c.organization_id] });
      navigate(`/npm/${c.organization_id}/${c.id}`);
    },
  });
  const sync = useMutation({
    mutationFn: (c: NpmConnection) =>
      api.post<SyncResult>(
        `/api/v1/organizations/${c.organization_id}/npm-connections/${c.id}/sync`,
      ),
    onMutate: () => setLastSync(null),
    onSuccess: (r) =>
      setLastSync({ id: r.connection_id, text: syncSummary(r) }),
    onSettled: (_r, _e, c) => {
      void qc.invalidateQueries({ queryKey: ["npm", c.organization_id] });
      void qc.invalidateQueries({ queryKey: ["catalog"] });
    },
  });

  return (
    <>
      <PageHeader
        title="Nginx Proxy Manager"
        subtitle={t("npmUi.npmConnections.vaultxReadsTheProxyHosts")}
        actions={
          manageable.length > 0 && (
            <button
              className="btn btn-primary"
              onClick={() => {
                setCreateOrg(manageable[0].id);
                setCreating(true);
              }}
            >
              {t("npmUi.npmConnections.connectNpm")}
            </button>
          )
        }
      />
      {orgs.isLoading && <Loading />}
      <ErrorBox error={orgs.error ?? sync.error} />
      {!orgs.isLoading && orgList.length === 0 && (
        <Card>
          <Empty>
            {t("npmUi.npmConnections.youArenTAMember")}
          </Empty>
        </Card>
      )}
      {orgList.map((o, i) => {
        const list = conns[i]?.data ?? [];
        const manage = canManageOrg(me, o.id);
        return (
          <Card key={o.id} title={o.name}>
            {conns[i]?.isLoading ? (
              <Loading />
            ) : !list.length ? (
              <Empty>{t("npmUi.npmConnections.noNpmConnectionForThis")}</Empty>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>{t("npmUi.npmConnections.connection")}</th>
                      <th>NPM</th>
                      <th>Hosts</th>
                      <th>{t("npmUi.npmConnections.lastSync")}</th>
                      <th><span className="sr-only">{t("npmUi.npmConnections.actions")}</span></th>
                    </tr>
                  </thead>
                  <tbody>
                    {list.map((c) => (
                      <tr key={c.id}>
                        <td>
                          <Link to={`/npm/${o.id}/${c.id}`}>
                            <strong>{c.name}</strong>
                          </Link>
                          {!c.enabled && <Badge>{t("npmUi.npmConnections.automaticOff")}</Badge>}
                          <div className="mono small muted">{c.base_url}</div>
                        </td>
                        <td>
                          {c.npm_version ? (
                            <span className="mono">{c.npm_version}</span>
                          ) : (
                            <span className="muted">—</span>
                          )}
                        </td>
                        <td>{c.host_count}</td>
                        <td>
                          <LastSync
                            c={c}
                            result={
                              lastSync?.id === c.id ? lastSync.text : null
                            }
                          />
                        </td>
                        <td className="right">
                          {manage && (
                            <button
                              className="btn"
                              disabled={
                                sync.isPending && sync.variables?.id === c.id
                              }
                              onClick={() => sync.mutate(c)}
                            >
                              {sync.isPending && sync.variables?.id === c.id
                                ? t("npmUi.npmConnections.working")
                                : t("npmUi.npmConnections.readAgainNow")}
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        );
      })}
      <Card title="Labels in NPM">
        <p className="muted" style={{ marginTop: 0 }}>
          {t("npmUi.npmConnections.npmDoesnTKnowLabels")}{" "}
          <em>Advanced</em> {t("npmUi.npmConnections.ofAProxyHostOr")}
        </p>
        <pre className="snippet">{t("npmUi.npmConnections.vaultxAppGrafanaVaultxAuth")}</pre>
        <p className="muted small">
          {t("npmUi.npmConnections.withoutALabelVaultxRecognizes")}
          <code>auth_request</code> {t("npmUi.npmConnections.toTheOutpostAndNpm")}
        </p>
      </Card>
      <Modal
        title={t("npmUi.npmConnections.connectNpm")}
        open={creating}
        onClose={() => setCreating(false)}
      >
        {manageable.length > 1 && (
          <label className="field" style={{ marginBottom: 12 }}>
            <span>{t("npmUi.npmConnections.organization")}</span>
            <select
              value={createOrg}
              onChange={(e) => setCreateOrg(e.target.value)}
            >
              {manageable.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <ConnectionForm
          orgId={createOrg}
          onSubmit={(v) => create.mutate(v)}
          error={create.error}
          pending={create.isPending}
        />
      </Modal>
    </>
  );
}
