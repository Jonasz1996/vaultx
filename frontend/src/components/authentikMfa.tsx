// Toegang > Tweede factor in Authentik (backlog 200): de actieve Authentik-gebruikers zonder TOTP,
// WebAuthn of ander MFA-toestel, beheerders eerst. Enkel voor instantiebeheerders, enkel lezen.
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AuthentikMfa, AuthentikMfaUser } from "../api/types";
import { formatDate, relative } from "../format";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";
import { t } from "../i18n";

export function AuthentikMfaCard() {
  const q = useQuery({
    queryKey: ["authentik-mfa"],
    queryFn: () => api.get<AuthentikMfa>("/api/v1/authentik-mfa"),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
  return (
    <Card
      id="tweede-factor"
      title={t("authentikUi.authentikMfa.secondFactorInAuthentik")}
      actions={
        <button className="btn small" onClick={() => void q.refetch()} disabled={q.isFetching}>
          {q.isFetching ? t("authentikUi.authentikMfa.working") : t("authentikUi.authentikMfa.checkAgain")}
        </button>
      }
    >
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error} />
      {q.data && <MfaBody d={q.data} />}
    </Card>
  );
}

function MfaBody({ d }: { d: AuthentikMfa }) {
  if (d.missing_rights.length > 0)
    return (
      <div className="warn-box small">
        <p>{d.error}</p>
        <p>{t("authentikUi.authentikMfa.giveTheVaultxServiceAccount")}</p>
        <ul>
          {d.missing_rights.map((r) => (
            <li key={r}>
              <code>{r}</code>
            </li>
          ))}
        </ul>
      </div>
    );
  if (!d.authentik) return <p className="small muted">{d.error ?? t("authentikUi.authentikMfa.authentikIsNotReachable")}</p>;
  const kinds = Object.entries(d.kinds)
    .map(([k, n]) => `${k} ${n}`)
    .join(" · ");
  return (
    <>
      <p className="small">
        <strong>
          {t("authentikUi.authentikMfa.xOfY", { x: d.with_mfa, y: d.checked })}
        </strong>{" "}
        {t("authentikUi.authentikMfa.activeUsersHaveASecond")}{kinds ? ` (${kinds})` : ""}{t("authentikUi.authentikMfa.serviceAccountsDonTCount")}
      </p>
      {d.without.length === 0 ? (
        <Empty>{t("authentikUi.authentikMfa.everyoneHasASecondFactor")}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("authentikUi.authentikMfa.user")}</th>
                <th>{t("authentikUi.authentikMfa.lastSignedIn")}</th>
                <th>{t("authentikUi.authentikMfa.note")}</th>
                <th>
                  <span className="sr-only">In Authentik</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {d.without.map((u) => (
                <MfaRow key={u.pk} u={u} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {d.truncated && <p className="small muted">{t("authentikUi.authentikMfa.onlyTheFirst500Users")}</p>}
      <p className="small muted">
        {t("authentikUi.authentikMfa.readOnlyYouMakeA")}{" "}
        <em>Not configured action</em> {t("authentikUi.authentikMfa.on")} <em>Force the user to configure an authenticator</em>.
      </p>
    </>
  );
}

function MfaRow({ u }: { u: AuthentikMfaUser }) {
  const notes = [
    u.recovery_only && t("authentikUi.authentikMfa.onlyRecoveryCodes"),
    u.unconfirmed && t("authentikUi.authentikMfa.enrollmentOfADeviceNot"),
  ].filter(Boolean);
  return (
    <tr>
      <td>
        {u.username}{" "}
        {u.is_superuser && <Badge tone="bad">{t("authentikUi.authentikMfa.administrator")}</Badge>}
        {u.name && u.name !== u.username && <div className="small muted">{u.name}</div>}
      </td>
      <td title={u.last_login ? formatDate(u.last_login) : undefined}>{relative(u.last_login)}</td>
      <td className="small">{notes.join(", ") || t("authentikUi.authentikMfa.noDevice")}</td>
      <td>
        {u.link && (
          <a href={u.link} target="_blank" rel="noreferrer">
            {t("authentikUi.authentikMfa.openInAuthentik")}<span className="sr-only">: {u.username}</span>
          </a>
        )}
      </td>
    </tr>
  );
}
