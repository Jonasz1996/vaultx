import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api } from "../api/client";
import { canManageOrg, useMe } from "../api/hooks";
import type { Application, AuditPage, Organization } from "../api/types";
import { AuditTable } from "../components/AuditTable";
import { AutoLoginCard } from "../components/autoLogin";
import { ApplicationForm, type ApplicationValues, AuthLabel, HostLink, StatusBadge, Warnings } from "../components/catalog";
import { Badge, Card, Empty, ErrorBox, Loading, Modal, PageHeader } from "../components/ui";
import { formatDate, relative, statusInfo } from "../format";
import { HeaderLoginCard } from "../components/headerLogin";
import { MaintenanceDialog } from "../components/npmMaintenance";
import { useT } from "../i18n";

export function ApplicationDetailPage() {
  const { orgId = "", appId = "" } = useParams();
  const { data: me } = useMe();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [editing, setEditing] = useState(false);
  const [maintain, setMaintain] = useState<{ connId: string; npmId: number; label: string } | null>(null);
  const t = useT();
  const base = `/api/v1/organizations/${orgId}/applications/${appId}`;
  const manage = canManageOrg(me, orgId);

  const app = useQuery({ queryKey: ["app", appId], queryFn: () => api.get<Application>(base) });
  const org = useQuery({
    queryKey: ["org", orgId],
    queryFn: () => api.get<Organization>(`/api/v1/organizations/${orgId}`),
  });
  const audit = useQuery({
    queryKey: ["audit", "app", appId],
    queryFn: () => api.get<AuditPage>("/api/v1/audit", { organization_id: orgId, target_id: appId, limit: 25 }),
    enabled: manage,
  });
  const refresh = (a: Application) => {
    qc.setQueryData(["app", appId], a);
    void qc.invalidateQueries({ queryKey: ["catalog"] });
    void qc.invalidateQueries({ queryKey: ["audit", "app", appId] });
  };
  const update = useMutation({
    mutationFn: (v: Partial<ApplicationValues> & { auto_update?: boolean }) => api.patch<Application>(base, v),
    onSuccess: (a) => {
      setEditing(false);
      refresh(a);
    },
  });
  const remove = useMutation({
    mutationFn: () => api.delete(base),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["catalog"] });
      navigate("/catalog");
    },
  });

  if (app.isLoading) return <Loading />;
  if (!app.data) return <ErrorBox error={app.error} />;
  const a = app.data;
  return (
    <>
      <PageHeader
        title={a.name}
        subtitle={
          <>
            <Link to="/catalog">Catalogus</Link> · <Link to={`/organizations/${orgId}`}>{org.data?.name ?? "…"}</Link>
            {a.description && ` · ${a.description}`}
          </>
        }
        actions={
          manage && (
            <>
              <button className="btn" onClick={() => setEditing(true)}>
                Bewerken
              </button>
              <button
                className="btn btn-danger"
                disabled={a.auto_login}
                title={a.auto_login ? "Haal eerst de automatische login weg" : undefined}
                onClick={() => {
                  const extra = a.hosts.length
                    ? " De gekoppelde NPM-hosts worden genegeerd, zodat de sync hem niet terugzet."
                    : "";
                  if (confirm(`'${a.name}' uit de catalogus verwijderen?${extra}`)) remove.mutate();
                }}
              >
                Verwijderen
              </button>
            </>
          )
        }
      />
      <ErrorBox error={remove.error ?? update.error} />
      <div className="grid-2">
        <Card title="Overzicht">
          <dl className="kv">
            <dt>Status</dt>
            <dd>
              <StatusBadge status={a.status} />
              <span className="muted small">{statusInfo[a.status]?.hint}</span>
            </dd>
            <dt>Aanmelding</dt>
            <dd>
              <AuthLabel method={a.auth_method} />
              {a.auto_login && <Badge tone="good">automatische login</Badge>}
            </dd>
            <dt>URL</dt>
            <dd>
              {a.url ? (
                <a href={a.url} target="_blank" rel="noreferrer">
                  {a.url}
                </a>
              ) : (
                "—"
              )}
            </dd>
            <dt>Type</dt>
            <dd className="mono">{a.app_type ?? "—"}</dd>
            <dt>Tags</dt>
            <dd>{a.tags.length ? a.tags.map((t) => <Badge key={t}>{t}</Badge>) : "—"}</dd>
            <dt>Bron</dt>
            <dd>
              {a.source === "npm" ? <Badge tone="info">NPM</Badge> : <Badge>Manueel</Badge>}
              {a.source === "npm" && (
                <span className="muted small">
                  {a.auto_update ? "Sync houdt dit item bij." : "Handmatig aangepast: de sync laat het met rust."}
                </span>
              )}
            </dd>
            <dt>Aangemaakt</dt>
            <dd>{formatDate(a.created_at)}</dd>
            <dt>Gewijzigd</dt>
            <dd>{relative(a.updated_at)}</dd>
          </dl>
          {manage && a.source === "npm" && (
            <div className="row" style={{ marginTop: 12 }}>
              <button
                className="btn"
                disabled={update.isPending}
                onClick={() => update.mutate({ auto_update: !a.auto_update })}
              >
                {a.auto_update ? "Automatisch bijwerken uitzetten" : "Weer automatisch laten bijwerken"}
              </button>
            </div>
          )}
        </Card>
        <Card title={`Proxy hosts (${a.hosts.length})`}>
          {!a.hosts.length ? (
            <Empty>Geen NPM-host gekoppeld. Dit item is manueel.</Empty>
          ) : (
            <ul className="plain-list">
              {a.hosts.map((h) => (
                <li key={h.id}>
                  <div className="row wrap">
                    {h.domain_names.map((d) => (
                      <HostLink key={d} domain={d} ssl={h.ssl} />
                    ))}
                    {h.removed_at && <Badge>verdwenen</Badge>}
                    {!h.enabled && <Badge tone="bad">uitgeschakeld</Badge>}
                    {h.forward_auth && <Badge tone="good">forward auth</Badge>}
                  </div>
                  <div className="muted small">
                    → <span className="mono">{h.forward}</span> · via{" "}
                    <Link to={`/npm/${orgId}/${h.connection_id}`}>{h.connection_name}</Link>
                  </div>
                  {h.check_at && !h.removed_at && (
                    <div className="small muted">
                      Laatste controle {formatDate(h.check_at)}:{" "}
                      {h.check_ok ? (
                        h.check_message
                      ) : (
                        <span className="badge badge-bad">
                          {h.check_message}
                          {h.check_failing_since ? ` (sinds ${formatDate(h.check_failing_since)})` : ""}
                        </span>
                      )}
                    </div>
                  )}
                  {h.cert_expires_at && !h.removed_at && <CertExpiry name={h.cert_name} at={h.cert_expires_at} />}
                  {h.warnings.length > 0 && <Warnings items={h.warnings} />}
                  {manage && !h.removed_at && h.npm_id != null && (
                    <div className="row">
                      <button
                        className="btn btn-ghost small"
                        onClick={() =>
                          setMaintain({
                            connId: h.connection_id,
                            npmId: h.npm_id ?? 0,
                            label: h.domain_names[0] ?? `#${String(h.npm_id)}`,
                          })
                        }
                      >
                        {t("npm.maintenance.action")}
                      </button>
                    </div>
                  )}
                  {manage && h.forward_auth && h.vaultx_managed && !h.removed_at && h.npm_id != null && (
                    <HeaderLoginCard
                      base={`/api/v1/organizations/${orgId}/npm-connections/${h.connection_id}`}
                      npmId={h.npm_id}
                    />
                  )}
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      <AutoLoginCard orgId={orgId} app={a} manage={manage} />
      {manage && (
        <Card title="Geschiedenis">
          {audit.data?.items.length ? <AuditTable items={audit.data.items} /> : <Empty>Geen gebeurtenissen.</Empty>}
        </Card>
      )}
      {maintain && (
        <MaintenanceDialog
          base={`/api/v1/organizations/${orgId}/npm-connections/${maintain.connId}`}
          npmId={maintain.npmId}
          label={maintain.label}
          onClose={() => setMaintain(null)}
          onDone={() => void qc.invalidateQueries({ queryKey: ["app", appId] })}
        />
      )}
      <Modal title="Applicatie bewerken" open={editing} onClose={() => setEditing(false)}>
        <ApplicationForm
          initial={a}
          onSubmit={(v) => update.mutate(v)}
          error={update.error}
          pending={update.isPending}
          note={
            a.source === "npm" && a.auto_update
              ? "Na opslaan zet VaultX automatisch bijwerken uit, zodat de volgende sync je keuzes niet overschrijft."
              : undefined
          }
        />
      </Modal>
    </>
  );
}

const CERT_WARN_MS = 14 * 24 * 3600 * 1000;

function CertExpiry({ name, at }: { name?: string | null; at: string }) {
  const left = new Date(at).getTime() - Date.now();
  const text = `Certificaat ${name ? `'${name}' ` : ""}${left <= 0 ? "verlopen op" : "geldig tot"} ${formatDate(at)}`;
  return <div className="small muted">{left < CERT_WARN_MS ? <span className="badge badge-bad">{text}</span> : text}</div>;
}
