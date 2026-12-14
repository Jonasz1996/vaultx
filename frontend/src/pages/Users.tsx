import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router";
import { api } from "../api/client";
import type { Page, User, UserDetail } from "../api/types";
import { CreateAccountForm, type NewAccount } from "../components/accounts";
import { Badge, Card, ErrorBox, Loading, Modal, PageHeader } from "../components/ui";
import { relative, userLabel } from "../format";
import { useT } from "../i18n";

const PAGE = 25;

export function UsersPage() {
  const t = useT();
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const [creating, setCreating] = useState(false);
  const qc = useQueryClient();
  const navigate = useNavigate();
  const methods = useQuery({
    queryKey: ["auth-methods"],
    queryFn: () => api.get<{ password: boolean }>("/auth/methods"),
  });
  const create = useMutation({
    mutationFn: (v: NewAccount) => api.post<UserDetail>("/api/v1/users", v),
    onSuccess: (u) => {
      void qc.invalidateQueries({ queryKey: ["users"] });
      setCreating(false);
      navigate(`/users/${u.id}`);
    },
  });
  const { data, error, isLoading } = useQuery({
    queryKey: ["users", q, offset],
    queryFn: () => api.get<Page<User>>("/api/v1/users", { q, limit: PAGE, offset }),
    placeholderData: keepPreviousData,
  });
  return (
    <>
      <PageHeader
        title={t("users.title")}
        subtitle={t("users.subtitle")}
        actions={
          methods.data?.password && (
            <button className="btn btn-primary" onClick={() => setCreating(true)}>
              {t("users.create")}
            </button>
          )
        }
      />
      <Modal title={t("users.createTitle")} open={creating} onClose={() => setCreating(false)}>
        <CreateAccountForm onSubmit={(v) => create.mutate(v)} error={create.error} pending={create.isPending} />
      </Modal>
      <Card
        actions={
          <input
            className="search"
            placeholder={t("common.search")}
            aria-label={t("common.searchLabel")}
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setOffset(0);
            }}
          />
        }
      >
        <ErrorBox error={error} />
        {isLoading ? (
          <Loading />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("users.columns.name")}</th>
                  <th>{t("users.columns.email")}</th>
                  <th>{t("users.columns.status")}</th>
                  <th>{t("users.columns.login")}</th>
                  <th>{t("users.columns.groups")}</th>
                  <th>{t("users.columns.lastLogin")}</th>
                </tr>
              </thead>
              <tbody>
                {data?.items.map((u) => (
                  <tr key={u.id}>
                    <td>
                      <Link to={`/users/${u.id}`}>{userLabel(u)}</Link>
                      {u.is_admin && <Badge tone="info">{t("users.adminBadge")}</Badge>}
                    </td>
                    <td>{u.email}</td>
                    <td>
                      {u.is_active ? (
                        <Badge tone="good">{t("common.active")}</Badge>
                      ) : (
                        <Badge tone="bad">{t("common.deactivated")}</Badge>
                      )}
                    </td>
                    <td className="nowrap">
                      {u.has_authentik && <Badge tone="info">Authentik</Badge>}{" "}
                      {u.has_password && <Badge>{t("users.passwordBadge")}</Badge>}
                    </td>
                    <td className="small">{u.idp_groups?.join(", ")}</td>
                    <td className="nowrap">{relative(u.last_login_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data && data.total > PAGE && (
          <div className="pager">
            <button className="btn" disabled={offset === 0} onClick={() => setOffset(offset - PAGE)}>
              {t("common.previous")}
            </button>
            <span className="muted">
              {t("common.range", { from: offset + 1, to: Math.min(offset + PAGE, data.total), total: data.total })}
            </span>
            <button className="btn" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>
              {t("common.next")}
            </button>
          </div>
        )}
      </Card>
    </>
  );
}
