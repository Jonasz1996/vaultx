// Toegang > Lang niet aangemeld bij Authentik (backlog 278): actieve Authentik-gebruikers zonder aanmelding
// in 90 dagen of nooit, beheerders eerst, met hun VaultX-account en een link naar Authentik. Enkel voor
// instantiebeheerders, enkel lezen: er verandert niets.
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api/client";
import type { AuthentikInactive, AuthentikInactiveUser } from "../api/types";
import { useLocale, useT } from "../i18n";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";

export function AuthentikInactiveCard() {
  const t = useT();
  const q = useQuery({
    queryKey: ["authentik-inactive"],
    queryFn: () => api.get<AuthentikInactive>("/api/v1/authentik-inactive"),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
  return (
    <Card
      id="lang-niet-aangemeld"
      title={t("access.inactive.title")}
      actions={
        <button className="btn small" onClick={() => void q.refetch()} disabled={q.isFetching}>
          {q.isFetching ? t("common.busy") : t("access.inactive.refresh")}
        </button>
      }
    >
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error} />
      {q.data && <InactiveBody d={q.data} />}
    </Card>
  );
}

function InactiveBody({ d }: { d: AuthentikInactive }) {
  const t = useT();
  if (d.missing_rights.length > 0)
    return (
      <div className="warn-box small">
        <p>{d.error}</p>
        <p>{t("access.inactive.rights")}</p>
        <ul>
          {d.missing_rights.map((r) => (
            <li key={r}>
              <code>{r}</code>
            </li>
          ))}
        </ul>
      </div>
    );
  if (!d.authentik) return <p className="small muted">{d.error ?? t("access.inactive.unreachable")}</p>;
  return (
    <>
      <p className="small">
        <strong>{t("access.inactive.summary", { count: d.inactive.length, checked: d.checked, days: d.days })}</strong>
        {d.never > 0 && <> {t("access.inactive.never", { count: d.never })}</>} {t("access.inactive.service")}
      </p>
      {d.inactive.length === 0 ? (
        <Empty>{t("access.inactive.empty", { days: d.days })}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("access.inactive.user")}</th>
                <th>{t("access.inactive.lastLogin")}</th>
                <th>{t("access.inactive.account")}</th>
                <th>{t("access.inactive.note")}</th>
                <th>
                  <span className="sr-only">{t("access.inactive.inAuthentik")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {d.inactive.map((u) => (
                <InactiveRow key={u.pk} u={u} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {d.truncated && <p className="small muted">{t("access.inactive.truncated")}</p>}
      <p className="small muted">{t("access.inactive.readOnly")}</p>
    </>
  );
}

function InactiveRow({ u }: { u: AuthentikInactiveUser }) {
  const t = useT();
  const lang = useLocale();
  const day = new Intl.DateTimeFormat(lang, { dateStyle: "medium" });
  const note = u.default_admin
    ? t("access.inactive.defaultAdmin")
    : u.is_superuser
      ? t("access.inactive.adminRights")
      : "";
  return (
    <tr>
      <td>
        {u.username} {u.is_superuser && <Badge tone="bad">{t("access.inactive.admin")}</Badge>}
        {u.name && u.name !== u.username && <div className="small muted">{u.name}</div>}
      </td>
      <td>
        {u.last_login ? (
          <>
            {day.format(new Date(u.last_login))}
            {u.days !== null && <div className="small muted">{t("access.inactive.daysAgo", { count: u.days })}</div>}
          </>
        ) : (
          t("access.inactive.neverShort")
        )}
      </td>
      <td>
        {u.vaultx ? (
          <>
            <Link to={`/users/${u.vaultx.id}`}>{u.vaultx.label}</Link>
            {!u.vaultx.active && <div className="small muted">{t("access.inactive.deactivated")}</div>}
          </>
        ) : (
          <span className="muted">{t("access.inactive.noAccount")}</span>
        )}
      </td>
      <td className="small">{note}</td>
      <td>
        {u.link && (
          <a href={u.link} target="_blank" rel="noreferrer">
            {t("access.inactive.open")}
            <span className="sr-only">: {u.username}</span>
          </a>
        )}
      </td>
    </tr>
  );
}
