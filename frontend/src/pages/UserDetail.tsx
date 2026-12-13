import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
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

export function UserDetailPage() {
  const { userId = "" } = useParams();
  const qc = useQueryClient();
  const { data: me } = useMe();
  const isSelf = me?.id === userId;
  const [params] = useSearchParams();
  const restored = isSelf && params.has("hersteld");
  const user = useQuery({ queryKey: ["user", userId], queryFn: () => api.get<UserDetail>(`/api/v1/users/${userId}`) });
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
          ? "Je wachtwoord is ingesteld. Je kan nu ook zonder Authentik inloggen."
          : "Het wachtwoord is ingesteld. Bezorg het veilig aan de gebruiker.",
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
      setPwDone("Je wachtwoord is gewijzigd. Andere sessies die met je wachtwoord inlogden, zijn afgemeld.");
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
            {u.email} {u.is_admin && <Badge tone="info">instantiebeheerder</Badge>}{" "}
            {u.is_active ? <Badge tone="good">actief</Badge> : <Badge tone="bad">gedeactiveerd</Badge>}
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
              {u.is_active ? "Deactiveren…" : "Activeren"}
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
                Opnieuw afmelden in Authentik
              </button>
            </div>
          )}
        </div>
      )}
      {pwDone && <div className="info-box">{pwDone}</div>}
      {restored && (
        <div className="info-box">
          <strong>Je account is hersteld.</strong> Je nieuwe wachtwoord is ingesteld. Stel nu je tweestapsverificatie
          opnieuw in: een beveiligingssleutel of passkey voor je login (hieronder, bij{" "}
          <em>Beveiligingssleutels voor het wachtwoordlogin</em>) en de tweestapsverificatie van je kluis op{" "}
          <Link to="/vault/settings">Mijn kluis</Link>. Je kluis zelf en je master password zijn niet gewijzigd.
        </div>
      )}
      <div className="grid-2">
        <Card title="Identiteit">
          <dl className="kv">
            <dt>Gebruikersnaam</dt>
            <dd>{u.username}</dd>
            <dt>Inloggen</dt>
            <dd>
              {u.has_authentik && <Badge tone="info">Authentik</Badge>}{" "}
              {u.has_password && <Badge>VaultX-wachtwoord</Badge>}
              {locked && (
                <Badge tone="bad" title="Te veel foute wachtwoorden">
                  vergrendeld tot {formatDate(u.locked_until)}
                </Badge>
              )}
            </dd>
            {u.has_authentik && (
              <>
                <dt>Issuer</dt>
                <dd className="mono small">{u.oidc_issuer}</dd>
                <dt>Subject</dt>
                <dd className="mono small">{u.oidc_subject}</dd>
                <dt>Authentik-groepen</dt>
                <dd>{u.idp_groups?.length ? u.idp_groups.map((g) => <Badge key={g}>{g}</Badge>) : "—"}</dd>
              </>
            )}
            {u.has_password && (
              <>
                <dt>Wachtwoord gewijzigd</dt>
                <dd>{formatDate(u.password_changed_at)}</dd>
              </>
            )}
            <dt>Laatste login</dt>
            <dd>{formatDate(u.last_login_at)}</dd>
            <dt>Aangemaakt</dt>
            <dd>{formatDate(u.created_at)}</dd>
          </dl>
        </Card>
        <Card title="Lidmaatschappen">
          {u.memberships.length === 0 ? (
            <Empty>Geen lidmaatschappen.</Empty>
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
        <Card title="Toegang">
          <dl className="kv">
            <dt>Wachtwoordlogin</dt>
            <dd>
              {u.has_password ? "Kan inloggen met gebruikersnaam of e-mail en wachtwoord." : "Geen VaultX-wachtwoord."}
              <div className="actions-inline">
                {isSelf && u.has_password && (
                  <button className="btn" onClick={() => setPwOpen("own")}>
                    Mijn wachtwoord wijzigen
                  </button>
                )}
                {me?.is_admin && (
                  <button className="btn" onClick={() => setPwOpen("admin")}>
                    {u.has_password ? "Wachtwoord resetten" : "Wachtwoord instellen"}
                  </button>
                )}
                {me?.is_admin && u.has_password && u.has_authentik && (
                  <button
                    className="btn btn-danger"
                    disabled={removePassword.isPending}
                    onClick={() => {
                      if (confirm("Wachtwoordlogin weghalen? Inloggen kan dan enkel nog via Authentik.")) {
                        removePassword.mutate();
                      }
                    }}
                  >
                    Wachtwoordlogin weghalen
                  </button>
                )}
              </div>
            </dd>
            {me?.is_admin && (
              <>
                <dt>Beheerdersrechten</dt>
                <dd>
                  {u.admin_granted
                    ? "Instantiebeheerder, toegekend in VaultX."
                    : adminViaGroup
                      ? "Instantiebeheerder via een Authentik-groep."
                      : "Geen instantiebeheerder."}
                  {!(isSelf && u.admin_granted && !adminViaGroup) && (
                    <div className="actions-inline">
                      <button
                        className={u.admin_granted ? "btn btn-danger" : "btn"}
                        disabled={setAdmin.isPending}
                        onClick={() => setAdmin.mutate(!u.admin_granted)}
                      >
                        {u.admin_granted ? "Rechten intrekken in VaultX" : "Beheerder maken in VaultX"}
                      </button>
                    </div>
                  )}
                </dd>
              </>
            )}
          </dl>
        </Card>
      )}
      {isSelf && u.has_password && <LoginAuthenticatorApp />}
      {isSelf && u.has_password && <LoginSecurityKeys />}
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
        title={pwOpen === "own" ? "Mijn wachtwoord wijzigen" : u.has_password ? "Wachtwoord resetten" : "Wachtwoord instellen"}
        open={pwOpen !== null}
        onClose={() => setPwOpen(null)}
      >
        {pwOpen === "admin" && !u.has_password && u.has_authentik && (
          <p className="muted small">
            Daarna kan {userLabel(u)} ook zonder Authentik inloggen, met gebruikersnaam {u.username ?? u.email} en dit
            wachtwoord. Het blijft hetzelfde account, met dezelfde kluis en notities.
          </p>
        )}
        <PasswordForm
          own={pwOpen === "own"}
          submitLabel={pwOpen === "own" ? "Wijzigen" : "Opslaan"}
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
        title="Actieve sessies"
        actions={
          isSelf ? (
            (sessions.data ?? []).some((s) => !s.current) && (
              <button className="btn" onClick={() => revoke.mutate()} disabled={revoke.isPending}>
                Alle andere afmelden
              </button>
            )
          ) : (
            (sessions.data?.length ?? 0) > 0 && (
              <button className="btn" onClick={() => revoke.mutate()} disabled={revoke.isPending}>
                Alle sessies intrekken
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
                  <th>Gestart</th>
                  <th>Via</th>
                  <th>Laatst actief</th>
                  <th>Verloopt</th>
                  <th>IP</th>
                  <th>Browser</th>
                  <th>
                    <span className="sr-only">Afmelden</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {sessions.data.map((s) => (
                  <tr key={s.id}>
                    <td>
                      {formatDate(s.created_at)} {s.current && <Badge tone="info">deze sessie</Badge>}
                    </td>
                    <td>{s.auth_method === "password" ? "wachtwoord" : "Authentik"}</td>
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
                          aria-label={`Sessie van ${formatDate(s.created_at)} afmelden`}
                        >
                          Afmelden
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <Empty>Geen actieve sessies.</Empty>
        )}
      </Card>
      {me?.is_admin && (
        <Card title="Recente activiteit">
          {audit.data?.items.length ? <AuditTable items={audit.data.items} /> : <Empty>Geen activiteit.</Empty>}
        </Card>
      )}
    </>
  );
}
