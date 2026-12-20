import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { api } from "../api/client";
import { canManageOrg, isOrgOwner, useMe, usePluginOn } from "../api/hooks";
import type { AuditPage, AuditVerify, Organization, Team } from "../api/types";
import { AuditTable } from "../components/AuditTable";
import { EntityForm, type EntityValues } from "../components/EntityForm";
import { Members } from "../components/Members";
import { Badge, Card, Empty, ErrorBox, Loading, Modal, PageHeader } from "../components/ui";
import { AuthentikGroupCard } from "../components/authentikGroup";
import { InviteCard } from "../components/authentikInvites";
import { t as tx } from "../i18n";

export function OrganizationDetailPage() {
  const { orgId = "" } = useParams();
  const { data: me } = useMe();
  const invitesOn = usePluginOn("uitnodigen");
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [editing, setEditing] = useState(false);
  const [creatingTeam, setCreatingTeam] = useState(false);
  const base = `/api/v1/organizations/${orgId}`;
  const manage = canManageOrg(me, orgId);
  const owner = isOrgOwner(me, orgId);

  const org = useQuery({ queryKey: ["org", orgId], queryFn: () => api.get<Organization>(base) });
  const teams = useQuery({ queryKey: ["teams", orgId], queryFn: () => api.get<Team[]>(`${base}/teams`) });
  const audit = useQuery({
    queryKey: ["audit", "org", orgId],
    queryFn: () => api.get<AuditPage>("/api/v1/audit", { organization_id: orgId, limit: 15 }),
    enabled: manage,
  });
  const verify = useMutation({
    mutationFn: () => api.get<AuditVerify>("/api/v1/audit/verify", { organization_id: orgId }),
  });
  const update = useMutation({
    mutationFn: (v: EntityValues) => api.patch(base, { name: v.name, description: v.description || null }),
    onSuccess: () => {
      setEditing(false);
      void qc.invalidateQueries({ queryKey: ["org", orgId] });
      void qc.invalidateQueries({ queryKey: ["orgs"] });
    },
  });
  const remove = useMutation({
    mutationFn: () => api.delete(base),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["orgs"] });
      void qc.invalidateQueries({ queryKey: ["me"] });
      navigate("/organizations");
    },
  });
  const createTeam = useMutation({
    mutationFn: (v: EntityValues) => api.post<Team>(`${base}/teams`, { ...v, description: v.description || null }),
    onSuccess: (t) => {
      setCreatingTeam(false);
      void qc.invalidateQueries({ queryKey: ["teams", orgId] });
      navigate(`/organizations/${orgId}/teams/${t.id}`);
    },
  });

  if (org.isLoading) return <Loading />;
  if (!org.data) return <ErrorBox error={org.error} />;
  const o = org.data;
  return (
    <>
      <PageHeader
        title={o.name}
        subtitle={
          <>
            <span className="mono">{o.slug}</span> {o.description && `· ${o.description}`}
          </>
        }
        actions={
          <>
            {manage && (
              <button className="btn" onClick={() => setEditing(true)}>
                {tx("ui.organizationDetail.edit")}
              </button>
            )}
            {owner && (
              <button
                className="btn btn-danger"
                onClick={() => {
                  if (confirm(tx("ui.organizationDetail.deleteOrganizationNameAndAll", { name: o.name }))) remove.mutate();
                }}
              >
                {tx("ui.organizationDetail.delete")}
              </button>
            )}
          </>
        }
      />
      <ErrorBox error={remove.error} />
      <div className="grid-2">
        <Members basePath={base} roles={["owner", "admin", "member"]} canManage={manage} canGrantOwner={owner} />
        <Card
          title={`Teams${teams.data ? ` (${teams.data.length})` : ""}`}
          actions={
            manage && (
              <button className="btn btn-primary" onClick={() => setCreatingTeam(true)}>
                {tx("ui.organizationDetail.newTeam")}
              </button>
            )
          }
        >
          {!teams.data?.length ? (
            <Empty>{tx("ui.organizationDetail.noTeamsYet")}</Empty>
          ) : (
            <ul className="plain-list">
              {teams.data.map((t) => (
                <li key={t.id}>
                  <Link to={`/organizations/${orgId}/teams/${t.id}`}>{t.name}</Link>
                  <span className="muted"> · {t.member_count} {tx("ui.organizationDetail.members")}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      {manage && <AuthentikGroupCard orgId={orgId} />}
      {manage && invitesOn && <InviteCard orgId={orgId} />}
      {manage && (
        <Card
          title={tx("ui.organizationDetail.auditLogOfThisOrganization")}
          actions={
            <div className="row">
              {verify.data &&
                (verify.data.valid ? (
                  <Badge tone="good">{tx("ui.organizationDetail.chainIntact")}{verify.data.entries_checked})</Badge>
                ) : (
                  <Badge tone="bad">
                    {tx("ui.organizationDetail.chainBrokenAt")}{verify.data.broken_at_id}: {verify.data.reason}
                  </Badge>
                ))}
              <button className="btn" onClick={() => verify.mutate()} disabled={verify.isPending}>
                {tx("ui.organizationDetail.verifyChain")}
              </button>
              <Link to={`/audit?organization_id=${orgId}`}>{tx("ui.organizationDetail.all")}</Link>
            </div>
          }
        >
          {audit.data?.items.length ? <AuditTable items={audit.data.items} /> : <Empty>{tx("ui.organizationDetail.noEvents")}</Empty>}
        </Card>
      )}
      <Modal title={tx("ui.organizationDetail.editOrganization")} open={editing} onClose={() => setEditing(false)}>
        <EntityForm
          editing
          initial={{ name: o.name, slug: o.slug, description: o.description ?? "" }}
          onSubmit={(v) => update.mutate(v)}
          error={update.error}
          pending={update.isPending}
        />
      </Modal>
      <Modal title={tx("ui.organizationDetail.newTeam")} open={creatingTeam} onClose={() => setCreatingTeam(false)}>
        <EntityForm
          onSubmit={(v) => createTeam.mutate(v)}
          error={createTeam.error}
          pending={createTeam.isPending}
          slugHelp={tx("ui.organizationDetail.authentikGroupVaultxSlugSlug", { slug: o.slug })}
        />
      </Modal>
    </>
  );
}
