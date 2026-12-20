// Toegang > Sessies in Authentik (backlog 212): per gebruiker de sessies in Authentik (laatst gebruikt,
// IP-adres, toestel, vervalt), met Afmelden per sessie of alles van die gebruiker. Enkel voor
// instantiebeheerders; elke afmelding komt in de auditlog.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api } from "../api/client";
import type { AuthentikSession, AuthentikSessionUser, AuthentikSessions, SessionsEnded } from "../api/types";
import { focusHeading } from "../focus";
import { formatDate, relative } from "../format";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";
import { t as tx } from "../i18n";

const KEY = ["authentik-sessions"];
const BASE = "/api/v1/authentik-sessions";

type Target =
  | { kind: "session"; user: AuthentikSessionUser; session: AuthentikSession }
  | { kind: "user"; user: AuthentikSessionUser };

const sessions = (n: number) => (n === 1 ? tx("authentikUi.authentikSessions.k1Session") : tx("authentikUi.authentikSessions.nSessions", { n }));

function device(s: AuthentikSession): string {
  const parts = [s.browser, s.os, s.device].filter(Boolean);
  return parts.length ? parts.join(" · ") : s.user_agent || tx("authentikUi.authentikSessions.unknownDevice");
}

export function AuthentikSessionsCard() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: KEY,
    queryFn: () => api.get<AuthentikSessions>(BASE),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });
  const [confirm, setConfirm] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  // De knop waarmee je afmeldde: zijn rij verdwijnt straks (backlog 230).
  const origin = useRef<HTMLElement | null>(null);
  const end = useMutation({
    mutationFn: async (t: Target): Promise<number> => {
      if (t.kind === "session") {
        await api.delete(`${BASE}/${t.session.uuid}`);
        return 1;
      }
      return (await api.post<SessionsEnded>(`${BASE}/users/${t.user.pk}/logout`)).ended;
    },
    onMutate: () => setDone(null),
    onSuccess: (n, t) => {
      setDone(
        t.kind === "session"
          ? tx("authentikUi.authentikSessions.sessionOfUsernameSignedOut", { username: t.user.username })
          : n > 0
            ? tx("authentikUi.authentikSessions.vOfUsernameSignedOut", { v: sessions(n), username: t.user.username })
            : tx("authentikUi.authentikSessions.usernameHadNoSessionsAny", { username: t.user.username }),
      );
      // De rij (of alle rijen van die gebruiker) verdwijnt: de focus naar de kop van de kaart; de
      // melding eronder leest een schermlezer voor (backlog 230).
      focusHeading(origin.current);
      void qc.invalidateQueries({ queryKey: KEY });
    },
    onSettled: () => setConfirm(null),
  });
  // Eerste klik: "Zeker?"; tweede klik op dezelfde knop meldt af.
  const ask = (key: string, t: Target, el: HTMLElement) => {
    if (confirm !== key) {
      setConfirm(key);
      return;
    }
    origin.current = el;
    end.mutate(t);
  };
  return (
    <Card
      id="sessies"
      title={tx("authentikUi.authentikSessions.sessionsInAuthentik")}
      actions={
        <button className="btn small" onClick={() => void q.refetch()} disabled={q.isFetching}>
          {q.isFetching ? tx("authentikUi.authentikSessions.working") : tx("authentikUi.authentikSessions.reload")}
        </button>
      }
    >
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error ?? end.error} />
      {done && (
        <p className="info-box small" role="status">
          {done}
        </p>
      )}
      {q.data && <SessionsBody d={q.data} confirm={confirm} busy={end.isPending} ask={ask} />}
    </Card>
  );
}

function SessionsBody({
  d,
  confirm,
  busy,
  ask,
}: {
  d: AuthentikSessions;
  confirm: string | null;
  busy: boolean;
  ask: (key: string, t: Target, el: HTMLElement) => void;
}) {
  if (d.missing_rights.length > 0)
    return (
      <div className="warn-box small">
        <p>{d.error}</p>
        <p>{tx("authentikUi.authentikSessions.giveTheVaultxServiceAccount")}</p>
        <ul>
          {d.missing_rights.map((r) => (
            <li key={r}>
              <code>{r}</code>
            </li>
          ))}
        </ul>
      </div>
    );
  if (!d.authentik) return <p className="small muted">{d.error ?? tx("authentikUi.authentikSessions.authentikIsNotReachable")}</p>;
  return (
    <>
      <p className="small">
        <strong>{sessions(d.total)}</strong> in Authentik
        {d.users.length > 0 && <>, {tx("authentikUi.authentikSessions.of")} {d.users.length === 1 ? tx("authentikUi.authentikSessions.k1User") : tx("authentikUi.authentikSessions.userscountUsers", { usersCount: d.users.length })}</>}.
      </p>
      {d.hint && <p className="warn-box small">{d.hint}</p>}
      {d.users.length === 0 ? (
        !d.hint && <Empty>{tx("authentikUi.authentikSessions.nobodyIsSignedInTo")}</Empty>
      ) : (
        <div className="table-wrap">
          <table className="ak-sessions">
            <thead>
              <tr>
                <th scope="col">{tx("authentikUi.authentikSessions.user")}</th>
                <th scope="col">{tx("authentikUi.authentikSessions.device")}</th>
                <th scope="col">{tx("authentikUi.authentikSessions.ipAddress")}</th>
                <th scope="col">{tx("authentikUi.authentikSessions.lastUsed")}</th>
                <th scope="col">{tx("authentikUi.authentikSessions.expires")}</th>
                <th scope="col">
                  <span className="sr-only">{tx("authentikUi.authentikSessions.signOut")}</span>
                </th>
              </tr>
            </thead>
            {d.users.map((u) => (
              <UserRows key={u.pk} u={u} confirm={confirm} busy={busy} ask={ask} />
            ))}
          </table>
        </div>
      )}
      {d.truncated && <p className="small muted">{tx("authentikUi.authentikSessions.onlyTheFirst2000Sessions")}</p>}
      <p className="small muted">
        {tx("authentikUi.authentikSessions.signingOutEndsTheSession")}
      </p>
    </>
  );
}

function UserRows({
  u,
  confirm,
  busy,
  ask,
}: {
  u: AuthentikSessionUser;
  confirm: string | null;
  busy: boolean;
  ask: (key: string, t: Target, el: HTMLElement) => void;
}) {
  const userKey = `u:${u.pk}`;
  return (
    <tbody>
      {u.sessions.map((s, i) => {
        const key = `s:${s.uuid}`;
        return (
          <tr key={s.uuid}>
            {i === 0 && (
              <th scope="rowgroup" rowSpan={u.sessions.length} className="ak-session-user">
                <div>
                  {u.username} {u.is_superuser && <Badge tone="bad">{tx("authentikUi.authentikSessions.administrator")}</Badge>}
                </div>
                {u.name && u.name !== u.username && <div className="small muted">{u.name}</div>}
                <div className="row wrap">
                  {u.sessions.length > 1 && (
                    <button
                      className={confirm === userKey ? "btn small btn-danger" : "btn small"}
                      disabled={busy}
                      onClick={(e) => ask(userKey, { kind: "user", user: u }, e.currentTarget)}
                    >
                      {confirm === userKey ? tx("authentikUi.authentikSessions.sureSignOutAllSessionscount", { sessionsCount: u.sessions.length }) : tx("authentikUi.authentikSessions.signOutAll")}
                      <span className="sr-only">: {u.username}</span>
                    </button>
                  )}
                  {u.link && (
                    <a href={u.link} target="_blank" rel="noreferrer" className="small">
                      {tx("authentikUi.authentikSessions.openInAuthentik")}<span className="sr-only">: {u.username}</span>
                    </a>
                  )}
                </div>
              </th>
            )}
            <td title={s.user_agent || undefined}>{device(s)}</td>
            <td>
              {s.last_ip ?? "—"}
              {(s.place || s.network) && (
                <div className="small muted">{[s.place, s.network].filter(Boolean).join(" · ")}</div>
              )}
            </td>
            <td title={s.last_used ? formatDate(s.last_used) : undefined}>{relative(s.last_used)}</td>
            <td title={s.expires ? formatDate(s.expires) : undefined}>{s.expires ? relative(s.expires) : tx("authentikUi.authentikSessions.never")}</td>
            <td>
              <button
                className={confirm === key ? "btn small btn-danger" : "btn btn-ghost small"}
                disabled={busy}
                onClick={(e) => ask(key, { kind: "session", user: u, session: s }, e.currentTarget)}
              >
                {confirm === key ? tx("authentikUi.authentikSessions.sureSignOut") : tx("authentikUi.authentikSessions.signOut")}
                <span className="sr-only">
                  : {u.username}, {device(s)}
                </span>
              </button>
            </td>
          </tr>
        );
      })}
    </tbody>
  );
}
