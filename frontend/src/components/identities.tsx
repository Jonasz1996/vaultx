// Mijn account > Authentik-accounts: meerdere Authentik-identiteiten (bv. jonas en akadmin) komen
// in hetzelfde VaultX-account. Koppelen gaat via een gewone Authentik-login met ?link=1.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { formatDate, relative } from "../format";
import { useT } from "../i18n";
import { Badge, Card, Empty, ErrorBox } from "./ui";

interface Identities {
  primary: { issuer: string; username: string | null; email: string | null } | null;
  linked: {
    id: string;
    username: string | null;
    email: string | null;
    created_at: string;
    last_login_at: string | null;
  }[];
}

export function AuthentikIdentities({ justLinked }: { justLinked: string | null }) {
  const t = useT();
  const qc = useQueryClient();
  const methods = useQuery({
    queryKey: ["auth", "methods"],
    queryFn: () => api.get<{ authentik: boolean }>("/auth/methods"),
  });
  const authentik = !!methods.data?.authentik;
  const q = useQuery({ queryKey: ["me", "identities"], queryFn: () => api.get<Identities>("/api/v1/me/identities") });
  const unlink = useMutation({
    mutationFn: (id: string) => api.delete(`/api/v1/me/identities/${id}`),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["me", "identities"] }),
  });
  const here = window.location.pathname;
  const linkHref = `/auth/login?${new URLSearchParams({ link: "1", next: here })}`;
  const data = q.data;
  return (
    <Card
      title={t("users.identities.title")}
      actions={
        authentik && (
          <a className="btn" href={linkHref}>
            {t("users.identities.link")}
          </a>
        )
      }
    >
      <ErrorBox error={q.error ?? unlink.error} />
      {methods.data && !authentik && (
        <div className="info-box small">{t("users.identities.onlyThere")}</div>
      )}
      {justLinked === "1" && <div className="info-box small">{t("users.identities.linked")}</div>}
      {justLinked === "eigen" && (
        <div className="warn-box small">
          {t("users.identities.own")}
        </div>
      )}
      <p className="muted small">
        {t("users.identities.intro")}
      </p>
      {data && !data.primary && !data.linked.length && <Empty>{t("users.identities.none")}</Empty>}
      {data && (data.primary || data.linked.length > 0) && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("users.identities.columns.account")}</th>
                <th>{t("users.identities.columns.linked")}</th>
                <th>{t("users.identities.columns.lastUsed")}</th>
                <th>
                  <span className="sr-only">{t("users.identities.columns.actions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.primary && (
                <tr>
                  <td>
                    {data.primary.username ?? data.primary.email} <Badge tone="info">{t("users.identities.ownBadge")}</Badge>
                  </td>
                  <td className="muted">—</td>
                  <td className="muted">—</td>
                  <td />
                </tr>
              )}
              {data.linked.map((i) => (
                <tr key={i.id}>
                  <td>
                    {i.username ?? i.email}
                    {i.email && i.username && <span className="muted small"> {i.email}</span>}
                  </td>
                  <td>{formatDate(i.created_at)}</td>
                  <td>{i.last_login_at ? relative(i.last_login_at) : t("format.never")}</td>
                  <td>
                    <button
                      className="btn btn-ghost small"
                      onClick={() => unlink.mutate(i.id)}
                      disabled={unlink.isPending}
                    >
                      {t("users.identities.unlink")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
