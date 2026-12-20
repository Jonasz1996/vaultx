import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../api/client";
import { useMe } from "../api/hooks";
import type { Organization, Page } from "../api/types";
import { EntityForm, type EntityValues } from "../components/EntityForm";
import { Card, Empty, ErrorBox, Loading, Modal, PageHeader } from "../components/ui";
import { roleLabels } from "../format";
import { t } from "../i18n";

export function OrganizationsPage() {
  const { data: me } = useMe();
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [creating, setCreating] = useState(false);
  const { data, error, isLoading } = useQuery({
    queryKey: ["orgs"],
    queryFn: () => api.get<Page<Organization>>("/api/v1/organizations", { limit: 200 }),
  });
  const create = useMutation({
    mutationFn: (v: EntityValues) =>
      api.post<Organization>("/api/v1/organizations", { ...v, description: v.description || null }),
    onSuccess: (org) => {
      void qc.invalidateQueries({ queryKey: ["orgs"] });
      void qc.invalidateQueries({ queryKey: ["me"] });
      navigate(`/organizations/${org.id}`);
    },
  });
  return (
    <>
      <PageHeader
        title={t("ui.organizations.organizations")}
        subtitle={t("ui.organizations.tenantsWithinVaultxTeamsAnd")}
        actions={
          me?.is_admin && (
            <button className="btn btn-primary" onClick={() => setCreating(true)}>
              {t("ui.organizations.newOrganization")}
            </button>
          )
        }
      />
      <Card>
        <ErrorBox error={error} />
        {isLoading ? (
          <Loading />
        ) : !data?.items.length ? (
          <Empty>{me?.is_admin ? t("ui.organizations.noOrganizationsYetCreateOne") : t("ui.organizations.youArenTAMember")}</Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("ui.organizations.name")}</th>
                  <th>Slug</th>
                  <th>{t("ui.organizations.members")}</th>
                  <th>Teams</th>
                  <th>{t("ui.organizations.myRole")}</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((o) => (
                  <tr key={o.id}>
                    <td>
                      <Link to={`/organizations/${o.id}`}>{o.name}</Link>
                    </td>
                    <td className="mono small">{o.slug}</td>
                    <td>{o.member_count}</td>
                    <td>{o.team_count}</td>
                    <td>{o.my_role ? roleLabels[o.my_role] : <span className="muted">—</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <Modal title={t("ui.organizations.newOrganization")} open={creating} onClose={() => setCreating(false)}>
        <EntityForm
          onSubmit={(v) => create.mutate(v)}
          error={create.error}
          pending={create.isPending}
          slugHelp={t("ui.organizations.fixedAfterCreatingAuthentikGroup")}
        />
      </Modal>
    </>
  );
}
