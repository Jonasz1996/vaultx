import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useLocation, useParams, useSearchParams } from "react-router";
import { api } from "../api/client";
import { useMe } from "../api/hooks";
import type { AuditPage, Session, UserDetail } from "../api/types";
import { PasswordForm } from "../components/accounts";
import { AuditTable } from "../components/AuditTable";
import { ApiKeys } from "../components/apiKeys";
import { type DeactivateOutcome, DeactivateDialog, logoutInAuthentik } from "../components/deactivateUser";
import { AuthentikIdentities } from "../components/identities";
import { LoginSecurityKeys } from "../components/loginKeys";
import { LoginAuthenticatorApp } from "../components/loginTotp";
import { Badge, Card, Empty, ErrorBox, Loading, Modal, PageHeader, SourceBadge } from "../components/ui";
import { formatDate, relative, roleLabels, userLabel } from "../format";
import { useT } from "../i18n";

export function UserDetailPage() {
  const { userId = "" } = useParams();
  const t = useT();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const isSelf = me?.id === userId;
  const [params] = useSearchParams();
  const restored = isSelf && params.has("hersteld");
  const { hash } = useLocation();
  const user = useQuery({ queryKey: ["user", userId], queryFn: () => api.get<UserDetail>(`/api/v1/users/${userId}`) });
  // Vanuit de vraag bovenaan voor beheerders zonder MFA: meteen naar de tweede stap.
  const loaded = !!user.data;
  useEffect(() => {
    if (hash === "#tweestap" && loaded) document.getElementById("tweestap")?.scrollIntoView({ block: "start" });
  }, [hash, loaded]);
  const sessions = useQuery({
    queryKey: ["user", userId, "sessions"],
    queryFn: () => api.get<Session[]>(`/api/v1/users/${userId}/sessions`),
  });
  const audit = useQuery({
    queryKey: ["audit", "actor", userId],
    queryFn: () => api.get<AuditPage>("/api/v1/audit", { actor_user_id: userId, limit: 20 }),
    enabled: !!me?.is_admin,
  });
  const toggle = useMutation({
    mutationFn: (is_active: boolean) => api.patch(`/api/v1/users/${userId}`, { is_active }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["user", userId] }),
  });
  const [deactivateOpen, setDeactivateOpen] = useState(false);
  const [outcome, setOutcome] = useState<DeactivateOutcome | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [pwOpen, setPwOpen] = useState<null | "admin" | "own">(null);
  const [pwDone, setPwDone] = useState<string | null>(null);
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["user", userId] });
    void qc.invalidateQueries({ queryKey: ["me"] });
  };
  const setAdmin = useMutation({
    mutationFn: (is_admin: boolean) => api.patch(`/api/v1/users/${userId}`, { is_admin }),
    onSuccess: refresh,
  });
  const setPassword = useMutation({
    mutationFn: (password: string) => api.put(`/api/v1/users/${userId}/password`, { password }),
    onSuccess: () => {
      refresh();
      setPwOpen(null);
      setPwDone(
        isSelf
          ? t("users.detail.pwSetSelf")
          : t("users.detail.pwSetOther"),
      );
    },
  });
  const removePassword = useMutation({
    mutationFn: () => api.delete(`/api/v1/users/${userId}/password`),
    onSuccess: refresh,
  });
  const changeOwn = useMutation({
    mutationFn: (v: { current_password: string; new_password: string }) => api.post("/api/v1/me/password", v),
    onSuccess: () => {
      refresh();
      setPwOpen(null);
      setPwDone(t("users.detail.pwChanged"));
    },
  });
  // Backlog 275: op je eigen pagina blijft je huidige sessie staan (alle andere afmelden).
  const revoke = useMutation({
    mutationFn: () => api.post(`/api/v1/users/${userId}/sessions/revoke${isSelf ? "?keep_current=true" : ""}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["user", userId, "sessions"] }),
  });
  const revokeOne = useMutation({
    mutationFn: (sessionId: string) => api.delete(`/api/v1/users/${userId}/sessions/${sessionId}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["user", userId, "sessions"] }),
  });

  if (user.isLoading) return <Loading />;
  if (!user.data) return <ErrorBox error={user.error} />;
  const u = user.data;
  const locked = !!u.locked_until && new Date(u.locked_until) > new Date();
  const adminViaGroup = u.is_admin && !u.admin_granted;
  return (
    <>
      <PageHeader
        title={userLabel(u)}
        subtitle={
          <>
            {u.email} {u.is_admin && <Badge tone="info">{t("users.detail.adminBadge")}</Badge>}{" "}
            {u.is_active ? (
              <Badge tone="good">{t("common.active")}</Badge>
            ) : (
              <Badge tone="bad">{t("common.deactivated")}</Badge>
            )}
          </>
        }
        actions={
          me?.is_admin &&
          !isSelf && (
            <button
              className={u.is_active ? "btn btn-danger" : "btn"}
              onClick={() => {
                setOutcome(null);
                if (u.is_active) setDeactivateOpen(true);
                else toggle.mutate(true);
              }}
              disabled={toggle.isPending}
            >
              {u.is_active ? t("users.detail.deactivate") : t("users.detail.activate")}
            </button>
          )
        }
      />
      <ErrorBox error={toggle.error ?? revoke.error ?? revokeOne.error ?? setAdmin.error ?? removePassword.error} />
      {outcome && (
        <div className={outcome.tone === "warn" ? "warn-box" : "info-box"} role="status">
          {outcome.text}
          {outcome.retry && (
            <div className="actions-inline">
              <button
                className="btn"
                disabled={retrying}
                onClick={() => {
                  setRetrying(true);
                  void logoutInAuthentik(userId, userLabel(u)).then((o) => {
                    setOutcome(o);
                    setRetrying(false);
                  });
                }}
              >
                {t("users.detail.retryLogout")}
              </button>
            </div>
          )}
        </div>
      )}
      {pwDone && <div className="info-box">{pwDone}</div>}
      {restored && (
        <div className="info-box">
          <strong>{t("users.detail.restored.title")}</strong> {t("users.detail.restored.before")}{" "}
          <em>{t("users.detail.restored.keys")}</em>
          {t("users.detail.restored.middle")} <Link to="/vault/settings">{t("users.detail.restored.link")}</Link>
          {t("users.detail.restored.after")}
        </div>
      )}
      <div className="grid-2">
        <Card title={t("users.detail.identity")}>
          <dl className="kv">
            <dt>{t("users.detail.username")}</dt>
            <dd>{u.username}</dd>
            <dt>{t("users.detail.login")}</dt>
            <dd>
              {u.has_authentik && <Badge tone="info">Authentik</Badge>}{" "}
              {u.has_password && <Badge>{t("users.detail.passwordBadge")}</Badge>}
              {locked && (
                <Badge tone="bad" title={t("users.detail.lockedTitle")}>
                  {t("users.detail.lockedUntil", { date: formatDate(u.locked_until) })}
                </Badge>
              )}
            </dd>
            {u.has_authentik && (
              <>
                <dt>Issuer</dt>
                <dd className="mono small">{u.oidc_issuer}</dd>
                <dt>Subject</dt>
                <dd className="mono small">{u.oidc_subject}</dd>
                <dt>{t("users.detail.groups")}</dt>
                <dd>{u.idp_groups?.length ? u.idp_groups.map((g) => <Badge key={g}>{g}</Badge>) : "—"}</dd>
              </>
            )}
            {u.has_password && (
              <>
                <dt>{t("users.detail.pwChangedAt")}</dt>
                <dd>{formatDate(u.password_changed_at)}</dd>
              </>
            )}
            <dt>{t("users.detail.lastLogin")}</dt>
            <dd>{formatDate(u.last_login_at)}</dd>
            <dt>{t("users.detail.created")}</dt>
            <dd>{formatDate(u.created_at)}</dd>
          </dl>
        </Card>
        <Card title={t("users.detail.memberships")}>
          {u.memberships.length === 0 ? (
            <Empty>{t("users.detail.noMemberships")}</Empty>
          ) : (
            <ul className="plain-list">
              {u.memberships.map((m) => (
                <li key={m.id}>
                  <Link to={`/organizations/${m.organization_id}`}>{m.organization_name}</Link>
                  {m.team_name && (
                    <>
                      {" / "}
                      <Link to={`/organizations/${m.organization_id}/teams/${m.team_id}`}>{m.team_name}</Link>
                    </>
                  )}
                  <span className="muted"> · {roleLabels[m.role] ?? m.role} </span>
                  <SourceBadge source={m.source} />
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      {(me?.is_admin || (isSelf && u.has_password)) && (
        <Card title={t("users.detail.access")}>
          <dl className="kv">
            <dt>{t("users.detail.pwLogin")}</dt>
            <dd>
              {u.has_password ? t("users.detail.pwCan") : t("users.detail.pwNone")}
              <div className="actions-inline">
                {isSelf && u.has_password && (
                  <button className="btn" onClick={() => setPwOpen("own")}>
                    {t("users.detail.changeOwn")}
                  </button>
                )}
                {me?.is_admin && (
                  <button className="btn" onClick={() => setPwOpen("admin")}>
                    {u.has_password ? t("users.detail.reset") : t("users.detail.set")}
                  </button>
                )}
                {me?.is_admin && u.has_password && u.has_authentik && (
                  <button
                    className="btn btn-danger"
                    disabled={removePassword.isPending}
                    onClick={() => {
                      if (confirm(t("users.detail.removeConfirm"))) {
                        removePassword.mutate();
                      }
                    }}
                  >
                    {t("users.detail.remove")}
                  </button>
                )}
              </div>
            </dd>
            {me?.is_admin && (
              <>
                <dt>{t("users.detail.adminRights")}</dt>
                <dd>
                  {u.admin_granted
                    ? t("users.detail.adminGranted")
                    : adminViaGroup
                      ? t("users.detail.adminViaGroup")
                      : t("users.detail.adminNone")}
                  {!(isSelf && u.admin_granted && !adminViaGroup) && (
                    <div className="actions-inline">
                      <button
                        className={u.admin_granted ? "btn btn-danger" : "btn"}
                        disabled={setAdmin.isPending}
                        onClick={() => setAdmin.mutate(!u.admin_granted)}
                      >
                        {u.admin_granted ? t("users.detail.revokeAdmin") : t("users.detail.makeAdmin")}
                      </button>
                    </div>
                  )}
                </dd>
              </>
            )}
          </dl>
        </Card>
      )}
      {isSelf && u.has_password && (
        <div id="tweestap">
          <LoginAuthenticatorApp />
          <LoginSecurityKeys />
        </div>
      )}
      {isSelf && <AuthentikIdentities justLinked={params.get("gekoppeld")} />}
      {isSelf && <ApiKeys isAdmin={!!u.is_admin} />}
      {me?.is_admin && !isSelf && (
        <DeactivateDialog
          user={u}
          open={deactivateOpen}
          onClose={() => setDeactivateOpen(false)}
          onDone={(o) => {
            setDeactivateOpen(false);
            setOutcome(o);
            void qc.invalidateQueries({ queryKey: ["user", userId] });
            void qc.invalidateQueries({ queryKey: ["audit", "actor", userId] });
          }}
        />
      )}
      <Modal
        title={pwOpen === "own" ? t("users.detail.changeOwn") : u.has_password ? t("users.detail.reset") : t("users.detail.set")}
        open={pwOpen !== null}
        onClose={() => setPwOpen(null)}
      >
        {pwOpen === "admin" && !u.has_password && u.has_authentik && (
          <p className="muted small">
            {t("users.detail.pwHint", { name: userLabel(u), username: u.username ?? u.email ?? "" })}
          </p>
        )}
        <PasswordForm
          own={pwOpen === "own"}
          submitLabel={pwOpen === "own" ? t("users.detail.change") : t("common.save")}
          error={pwOpen === "own" ? changeOwn.error : setPassword.error}
          pending={pwOpen === "own" ? changeOwn.isPending : setPassword.isPending}
          onSubmit={(v) =>
            pwOpen === "own"
              ? changeOwn.mutate({ current_password: v.current_password, new_password: v.password })
              : setPassword.mutate(v.password)
          }
        />
      </Modal>
      <Card
        title={t("users.detail.sessions")}
        actions={
          isSelf ? (
            (sessions.data ?? []).some((s) => !s.current) && (
              <button className="btn" onClick={() => revoke.mutate()} disabled={revoke.isPending}>
                {t("users.detail.signOutOthers")}
              </button>
            )
          ) : (
            (sessions.data?.length ?? 0) > 0 && (
              <button className="btn" onClick={() => revoke.mutate()} disabled={revoke.isPending}>
                {t("users.detail.revokeAll")}
              </button>
            )
          )
        }
      >
        {sessions.data?.length ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("users.detail.columns.started")}</th>
                  <th>{t("users.detail.columns.via")}</th>
                  <th>{t("users.detail.columns.lastActive")}</th>
                  <th>{t("users.detail.columns.expires")}</th>
                  <th>IP</th>
                  <th>{t("users.detail.columns.browser")}</th>
                  <th>
                    <span className="sr-only">{t("users.detail.signOut")}</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {sessions.data.map((s) => (
                  <tr key={s.id}>
                    <td>
                      {formatDate(s.created_at)} {s.current && <Badge tone="info">{t("users.detail.thisSession")}</Badge>}
                    </td>
                    <td>{s.auth_method === "password" ? t("users.detail.viaPassword") : "Authentik"}</td>
                    <td>{relative(s.last_seen_at)}</td>
                    <td>{formatDate(s.expires_at)}</td>
                    <td className="mono small">{s.ip_address}</td>
                    <td className="small truncate">{s.user_agent}</td>
                    <td>
                      {!s.current && (
                        <button
                          className="btn small"
                          onClick={() => revokeOne.mutate(s.id)}
                          disabled={revokeOne.isPending}
                          aria-label={t("users.detail.signOutSession", { date: formatDate(s.created_at) })}
                        >
                          {t("users.detail.signOut")}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>{t("users.detail.noSessions")}</Empty>
        )}
      </Card>
      {me?.is_admin && (
        <Card title={t("users.detail.activity")}>
          {audit.data?.items.length ? <AuditTable items={audit.data.items} /> : <Empty>{t("users.detail.noActivity")}</Empty>}
        </Card>
      )}
    </>
  );
}
