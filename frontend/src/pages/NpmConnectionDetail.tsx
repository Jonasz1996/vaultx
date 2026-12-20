import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api } from "../api/client";
import { canManageOrg, useMe } from "../api/hooks";
import type {
  AuthentikOutposts,
  DiscoveredHost,
  NpmConnection,
  Organization,
  ProtectionAction,
  SyncResult,
} from "../api/types";
import { AuthLabel, ConnectionForm, type ConnectionValues, HostLink, Warnings } from "../components/catalog";
import { NetworkChangeCard } from "../components/networkChange";
import { AccessDialog } from "../components/npmAccess";
import { BulkProtectionDialog } from "../components/npmBulkProtection";
import { canProtect } from "../components/npmBulkModel";
import { ChangeJournal, ProtectionDialog } from "../components/npmProtection";
import { PublishDialog, UnpublishDialog } from "../components/publish";
import { Badge, Card, Empty, ErrorBox, Loading, Modal, PageHeader } from "../components/ui";
import { moveFocus } from "../focus";
import { formatDate, relative } from "../format";
import { t as tx, useT } from "../i18n";
import { SyncStatus, syncSummary } from "./NpmConnections";

export function NpmConnectionDetailPage() {
  const { orgId = "", connId = "" } = useParams();
  const { data: me } = useMe();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [editing, setEditing] = useState(false);
  const [showRemoved, setShowRemoved] = useState(false);
  const [summary, setSummary] = useState<string | null>(null);
  const [protecting, setProtecting] = useState<{ host: DiscoveredHost; action: ProtectionAction } | null>(null);
  const [changingAccess, setChangingAccess] = useState<DiscoveredHost | null>(null);
  // Meerdere hosts tegelijk beschermen (backlog 251): de aangevinkte hosts, en de momentopname voor het venster.
  const [picked, setPicked] = useState<ReadonlySet<string>>(() => new Set());
  const [bulk, setBulk] = useState<DiscoveredHost[] | null>(null);
  const pickAll = useRef<HTMLInputElement | null>(null);
  const bulkOpen = useRef(false);
  // Na het venster: de focus terug bij de vinkjes (het venster verdwijnt, de browser liet ze op <body>).
  useEffect(() => {
    if (bulk) bulkOpen.current = true;
    else if (bulkOpen.current) {
      bulkOpen.current = false;
      moveFocus(pickAll.current);
    }
  }, [bulk]);
  const t = useT();
  const [publishing, setPublishing] = useState(false);
  const [unpublishing, setUnpublishing] = useState<DiscoveredHost | null>(null);
  const base = `/api/v1/organizations/${orgId}/npm-connections/${connId}`;
  const manage = canManageOrg(me, orgId);

  const conn = useQuery({ queryKey: ["npm-conn", connId], queryFn: () => api.get<NpmConnection>(base) });
  const hosts = useQuery({ queryKey: ["npm-hosts", connId], queryFn: () => api.get<DiscoveredHost[]>(`${base}/hosts`) });
  const org = useQuery({
    queryKey: ["org", orgId],
    queryFn: () => api.get<Organization>(`/api/v1/organizations/${orgId}`),
  });
  const outposts = useQuery({
    queryKey: ["authentik-outposts", orgId],
    queryFn: () => api.get<AuthentikOutposts>(`/api/v1/organizations/${orgId}/authentik/outposts`),
    enabled: manage && !!conn.data?.authentik_outpost_pk,
    staleTime: 60_000,
  });
  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ["npm-conn", connId] });
    void qc.invalidateQueries({ queryKey: ["npm-hosts", connId] });
    void qc.invalidateQueries({ queryKey: ["npm", orgId] });
    void qc.invalidateQueries({ queryKey: ["catalog"] });
    void qc.invalidateQueries({ queryKey: ["npm-changes", base] });
  };
  const sync = useMutation({
    mutationFn: () => api.post<SyncResult>(`${base}/sync`),
    onSuccess: (r) => setSummary(syncSummary(r)),
    onSettled: invalidate,
  });
  const update = useMutation({
    mutationFn: (v: ConnectionValues) => api.patch<NpmConnection>(base, v),
    onSuccess: () => {
      setEditing(false);
      invalidate();
    },
  });
  const remove = useMutation({
    mutationFn: () => api.delete(base),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["npm", orgId] });
      navigate("/npm");
    },
  });
  const ignore = useMutation({
    mutationFn: (h: DiscoveredHost) => api.patch<DiscoveredHost>(`${base}/hosts/${h.id}`, { ignored: !h.ignored }),
    onSuccess: invalidate,
  });

  if (conn.isLoading) return <Loading />;
  if (!conn.data) return <ErrorBox error={conn.error} />;
  const c = conn.data;
  const all = hosts.data ?? [];
  const removedCount = all.filter((h) => h.removed_at).length;
  const shown = showRemoved ? all : all.filter((h) => !h.removed_at);
  const selectable = manage && c.write_enabled ? shown.filter(canProtect) : [];
  const pickedHosts = selectable.filter((h) => picked.has(h.id));
  const allPicked = selectable.length > 0 && pickedHosts.length === selectable.length;
  const pick = (ids: string[], on: boolean) =>
    setPicked((now) => {
      const next = new Set(now);
      for (const id of ids) {
        if (on) next.add(id);
        else next.delete(id);
      }
      return next;
    });
  return (
    <>
      <PageHeader
        title={c.name}
        subtitle={
          <>
            <Link to="/npm">NPM</Link> · <Link to={`/organizations/${orgId}`}>{org.data?.name ?? "…"}</Link> ·{" "}
            <span className="mono">{c.base_url}</span>
          </>
        }
        actions={
          manage && (
            <>
              <Link className="btn" to={`/npm/${orgId}/${connId}/beheer`}>
                {tx("npmUi.npmConnectionDetail.manageNpm")}
              </Link>
              {c.write_enabled && (
                <button className="btn btn-primary" onClick={() => setPublishing(true)}>
                  {tx("npmUi.npmConnectionDetail.publishApp")}
                </button>
              )}
              <button className="btn" onClick={() => sync.mutate()} disabled={sync.isPending}>
                {sync.isPending ? tx("npmUi.npmConnectionDetail.working") : tx("npmUi.npmConnectionDetail.readAgainNow")}
              </button>
              <button className="btn" onClick={() => setEditing(true)}>
                {tx("npmUi.npmConnectionDetail.edit")}
              </button>
              <button
                className="btn btn-danger"
                onClick={() => {
                  if (confirm(tx("npmUi.npmConnectionDetail.deleteConnectionNameTheCatalog", { name: c.name })))
                    remove.mutate();
                }}
              >
                {tx("npmUi.npmConnectionDetail.delete")}
              </button>
            </>
          )
        }
      />
      <ErrorBox error={sync.error ?? remove.error ?? ignore.error} />
      {summary && !sync.error && <div className="info-box">{summary}</div>}
      <Card title={tx("npmUi.npmConnectionDetail.connection")}>
        <dl className="kv">
          <dt>{tx("npmUi.npmConnectionDetail.lastSync")}</dt>
          <dd>
            <SyncStatus c={c} />
            {c.last_sync_at && <span className="muted small">{formatDate(c.last_sync_at)}</span>}
          </dd>
          {c.last_sync_error && (
            <>
              <dt>{tx("npmUi.npmConnectionDetail.error")}</dt>
              <dd style={{ color: "var(--bad-fg)" }}>{c.last_sync_error}</dd>
            </>
          )}
          <dt>{tx("npmUi.npmConnectionDetail.npmVersion")}</dt>
          <dd className="mono">{c.npm_version ?? "—"}</dd>
          <dt>Account</dt>
          <dd>{c.identity}</dd>
          <dt>{tx("npmUi.npmConnectionDetail.checkTls")}</dt>
          <dd>{c.verify_tls ? tx("npmUi.npmConnectionDetail.yes") : <Badge tone="warn">{tx("npmUi.npmConnectionDetail.no")}</Badge>}</dd>
          <dt>{tx("npmUi.npmConnectionDetail.automatic")}</dt>
          <dd>{c.enabled ? tx("npmUi.npmConnectionDetail.yesPeriodically") : tx("npmUi.npmConnectionDetail.noOnlyByHand")}</dd>
          <dt>Wijzigen in NPM</dt>
          <dd>
            {c.write_enabled ? (
              <Badge tone="info">{tx("npmUi.npmConnectionDetail.on")}</Badge>
            ) : (
              <span className="muted">{tx("npmUi.npmConnectionDetail.off")}{manage && tx("npmUi.npmConnectionDetail.turnOnThroughEdit")}</span>
            )}
          </dd>
          {(c.write_enabled || c.authentik_outpost_url) && (
            <>
              <dt>Authentik-outpost</dt>
              <dd className="mono">{c.authentik_outpost_url ?? <Badge tone="warn">{tx("npmUi.npmConnectionDetail.notSet")}</Badge>}</dd>
              <dt>{tx("npmUi.npmConnectionDetail.authentikSide")}</dt>
              <dd>
                {c.authentik_outpost_pk ? (
                  <>
                    {tx("npmUi.npmConnectionDetail.vaultxCreatesProviderAndApplication")}{" "}
                    <strong>
                      {outposts.data?.outposts.find((o) => o.pk === c.authentik_outpost_pk)?.name ??
                        c.authentik_outpost_pk}
                    </strong>
                  </>
                ) : (
                  <span className="muted">{tx("npmUi.npmConnectionDetail.byHandInAuthentik")}{manage && tx("npmUi.npmConnectionDetail.automaticThroughEdit")}</span>
                )}
              </dd>
              <dt>{tx("npmUi.npmConnectionDetail.checkAddress")}</dt>
              <dd className="mono">
                {c.probe_host ?? new URL(c.base_url).hostname}{tx("npmUi.npmConnectionDetail.port")} {c.probe_http_port} / {c.probe_https_port}
              </dd>
            </>
          )}
        </dl>
      </Card>
      <Card
        title={`Proxy hosts (${all.length - removedCount})`}
        actions={
          removedCount > 0 && (
            <label className="check">
              <input type="checkbox" checked={showRemoved} onChange={(e) => setShowRemoved(e.target.checked)} />
              {tx("npmUi.npmConnectionDetail.alsoN", { count: removedCount })} {tx("npmUi.npmConnectionDetail.removedHost")}{removedCount > 1 ? "s" : ""} {tx("npmUi.npmConnectionDetail.show")}
            </label>
          )
        }
      >
        {hosts.isLoading ? (
          <Loading />
        ) : !shown.length ? (
          <Empty>{c.last_sync_status ? tx("npmUi.npmConnectionDetail.noProxyHostsFound") : tx("npmUi.npmConnectionDetail.notSynchronizedYet")}</Empty>
        ) : (
          <>
            {selectable.length > 0 && (
              <div className="wv-bulk npm-bulk" role="region" aria-label={t("npm.bulk.region")}>
                <span role="status">
                  {pickedHosts.length ? t("npm.bulk.picked", { count: pickedHosts.length }) : t("npm.bulk.none")}
                </span>
                <button
                  className="btn btn-primary"
                  disabled={pickedHosts.length === 0}
                  onClick={() => setBulk(pickedHosts)}
                >
                  {t("npm.bulk.protect")}
                </button>
                {pickedHosts.length > 0 && (
                  <button
                    className="btn btn-ghost"
                    onClick={() => {
                      // Deze knop verdwijnt: de focus naar "alles aanvinken" (backlog 230).
                      pickAll.current?.focus();
                      setPicked(new Set());
                    }}
                  >
                    {t("npm.bulk.clear")}
                  </button>
                )}
              </div>
            )}
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    {selectable.length > 0 && (
                      <th className="pick">
                        <input
                          type="checkbox"
                          checked={allPicked}
                          ref={(el) => {
                            pickAll.current = el;
                            if (el) el.indeterminate = pickedHosts.length > 0 && !allPicked;
                          }}
                          onChange={(e) => pick(selectable.map((h) => h.id), e.target.checked)}
                          aria-label={t("npm.bulk.pickAll")}
                        />
                      </th>
                    )}
                    <th>Host</th>
                    <th>{tx("npmUi.npmConnectionDetail.target")}</th>
                    <th>{tx("npmUi.npmConnectionDetail.detected")}</th>
                    <th>{tx("npmUi.npmConnectionDetail.warnings")}</th>
                    <th>{tx("npmUi.npmConnectionDetail.catalog")}</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.map((h) => (
                    <tr key={h.id} className={h.removed_at || h.ignored ? "dim" : undefined}>
                      {selectable.length > 0 && (
                        <td className="pick">
                          {canProtect(h) && (
                            <input
                              type="checkbox"
                              checked={picked.has(h.id)}
                              onChange={(e) => pick([h.id], e.target.checked)}
                              aria-label={t("npm.bulk.pick", { domain: h.domain_names[0] ?? `#${h.npm_id}` })}
                            />
                          )}
                        </td>
                      )}
                      <td>
                        <div className="stack">
                          {h.domain_names.map((d) => (
                            <HostLink key={d} domain={d} ssl={h.ssl} />
                          ))}
                        </div>
                        <div className="row wrap small">
                          <span className="muted">#{h.npm_id}</span>
                          {h.removed_at && <Badge>{tx("npmUi.npmConnectionDetail.removed")} {relative(h.removed_at)}</Badge>}
                          {!h.enabled && <Badge tone="bad">{tx("npmUi.npmConnectionDetail.disabled")}</Badge>}
                          {!h.nginx_online && <Badge tone="bad">{tx("npmUi.npmConnectionDetail.nginxError")}</Badge>}
                          {h.ssl ? <Badge tone="good">TLS</Badge> : <Badge tone="warn">{tx("npmUi.npmConnectionDetail.noTls")}</Badge>}
                        </div>
                      </td>
                      <td className="mono small">
                        {h.forward_scheme}://{h.forward_host}:{h.forward_port}
                      </td>
                      <td>
                        <AuthLabel method={h.detected_auth} />
                        {h.vaultx_managed && (
                          <Badge tone="info" title={tx("npmUi.npmConnectionDetail.authentikConfigSetByVaultx")}>
                            {tx("npmUi.npmConnectionDetail.byVaultx")}
                          </Badge>
                        )}
                        {h.vaultx_published && (
                          <Badge tone="info" title={tx("npmUi.npmConnectionDetail.thisHostWasCreatedThrough")}>
                            {tx("npmUi.npmConnectionDetail.publishedByVaultx")}
                          </Badge>
                        )}
                        {h.access_list && <div className="muted small">access list: {h.access_list}</div>}
                        {h.detected_app_type && <div className="mono small muted">{h.detected_app_type}</div>}
                        {Object.keys(h.labels).length > 0 && (
                          <div className="row wrap">
                            {Object.entries(h.labels).map(([k, v]) => (
                              <Badge key={k} tone="info" title={tx("npmUi.npmConnectionDetail.labelFromAdvanced")}>
                                {k}={v}
                              </Badge>
                            ))}
                          </div>
                        )}
                        {manage && c.write_enabled && !h.removed_at && (
                          <div>
                            {h.vaultx_managed ? (
                              <>
                                {c.authentik_outpost_pk && (
                                  <button className="btn btn-ghost small" onClick={() => setChangingAccess(h)}>
                                    {t("npm.access.button")}
                                  </button>
                                )}
                                <button
                                  className="btn btn-ghost small btn-danger-text"
                                  onClick={() => setProtecting({ host: h, action: "unprotect" })}
                                >
                                  {tx("npmUi.npmConnectionDetail.removeProtection")}
                                </button>
                              </>
                            ) : (
                              h.detected_auth !== "forward_auth" && (
                                <button
                                  className="btn btn-ghost small"
                                  onClick={() => setProtecting({ host: h, action: "protect" })}
                                >
                                  {tx("npmUi.npmConnectionDetail.protectWithAuthentik")}
                                </button>
                              )
                            )}
                            {h.vaultx_published && (
                              <button
                                className="btn btn-ghost small btn-danger-text"
                                onClick={() => setUnpublishing(h)}
                              >
                                {tx("npmUi.npmConnectionDetail.unpublish")}
                              </button>
                            )}
                          </div>
                        )}
                      </td>
                      <td className="small">
                        <Warnings items={h.warnings} />
                      </td>
                      <td>
                        {h.application ? (
                          <Link to={`/catalog/${orgId}/${h.application.id}`}>{h.application.name}</Link>
                        ) : h.ignored ? (
                          <Badge>{tx("npmUi.npmConnectionDetail.ignored")}</Badge>
                        ) : h.labels.ignore ? (
                          <Badge title="Label vaultx.ignore">{tx("npmUi.npmConnectionDetail.ignoredLabel")}</Badge>
                        ) : (
                          <span className="muted">—</span>
                        )}
                        {manage && !h.removed_at && !h.labels.ignore && (
                          <div>
                            <button
                              className="btn btn-ghost small"
                              disabled={ignore.isPending}
                              onClick={() => {
                                if (
                                  h.ignored ||
                                  confirm(tx("npmUi.npmConnectionDetail.ignoreVAnAutomaticallyCreated", { v: h.domain_names[0] }))
                                )
                                  ignore.mutate(h);
                              }}
                            >
                              {h.ignored ? tx("npmUi.npmConnectionDetail.includeAgain") : tx("npmUi.npmConnectionDetail.ignore")}
                            </button>
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </Card>
      {manage && c.write_enabled && (
        <Card title={tx("npmUi.npmConnectionDetail.networkChange")}>
          <NetworkChangeCard base={base} onDone={invalidate} />
        </Card>
      )}
      {manage && (c.write_enabled || hasChanges(all)) && (
        <Card title={tx("npmUi.npmConnectionDetail.changesByVaultx")}>
          <ChangeJournal base={base} />
        </Card>
      )}
      {publishing && (
        <PublishDialog
          base={base}
          orgId={orgId}
          conn={c}
          onClose={() => setPublishing(false)}
          onDone={invalidate}
        />
      )}
      {unpublishing && (
        <UnpublishDialog base={base} host={unpublishing} onClose={() => setUnpublishing(null)} onDone={invalidate} />
      )}
      {changingAccess && (
        <AccessDialog
          base={base}
          orgId={orgId}
          host={changingAccess}
          onClose={() => setChangingAccess(null)}
          onDone={invalidate}
        />
      )}
      {bulk && (
        <BulkProtectionDialog
          base={base}
          orgId={orgId}
          authentik={!!c.authentik_outpost_pk}
          hosts={bulk}
          onClose={() => setBulk(null)}
          onDone={invalidate}
        />
      )}
      {protecting && (
        <ProtectionDialog
          base={base}
          orgId={orgId}
          authentik={!!c.authentik_outpost_pk}
          host={protecting.host}
          action={protecting.action}
          onClose={() => setProtecting(null)}
          onDone={invalidate}
        />
      )}
      <Modal title={tx("npmUi.npmConnectionDetail.editConnection")} open={editing} onClose={() => setEditing(false)}>
        <ConnectionForm
          orgId={orgId}
          initial={c}
          onSubmit={(v) => update.mutate(v)}
          error={update.error}
          pending={update.isPending}
        />
      </Modal>
    </>
  );
}

function hasChanges(hosts: DiscoveredHost[]): boolean {
  return hosts.some((h) => h.vaultx_managed || h.vaultx_published);
}
