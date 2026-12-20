// Toegang > Tokens die nooit verlopen (backlog 213): API-tokens en app-wachtwoorden in Authentik zonder
// vervaldatum of met een vervaldatum ver weg, met de eigenaar. Enkel voor instantiebeheerders, enkel lezen.
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AuthentikToken, AuthentikTokens } from "../api/types";
import { formatDate } from "../format";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";
import { t as tx } from "../i18n";

export function AuthentikTokensCard() {
  const q = useQuery({
    queryKey: ["authentik-tokens"],
    queryFn: () => api.get<AuthentikTokens>("/api/v1/authentik-tokens"),
    staleTime: 60_000,
    refetchOnWindowFocus: false,
  });
  return (
    <Card
      id="tokens"
      title={tx("authentikUi.authentikTokens.tokensThatNeverExpire")}
      actions={
        <button className="btn small" onClick={() => void q.refetch()} disabled={q.isFetching}>
          {q.isFetching ? tx("authentikUi.authentikTokens.working") : tx("authentikUi.authentikTokens.checkAgain")}
        </button>
      }
    >
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error} />
      {q.data && <TokensBody d={q.data} />}
    </Card>
  );
}

function TokensBody({ d }: { d: AuthentikTokens }) {
  if (d.missing_rights.length > 0)
    return (
      <div className="warn-box small">
        <p>{d.error}</p>
        <p>{tx("authentikUi.authentikTokens.giveTheVaultxServiceAccount")}</p>
        <ul>
          {d.missing_rights.map((r) => (
            <li key={r}>
              <code>{r}</code>
            </li>
          ))}
        </ul>
      </div>
    );
  if (!d.authentik) return <p className="small muted">{d.error ?? tx("authentikUi.authentikTokens.authentikIsNotReachable")}</p>;
  return (
    <>
      <p className="small">
        {tx("authentikUi.authentikTokens.ofThe")} {d.checked} {tx("authentikUi.authentikTokens.apiTokensAndAppPasswords")} <strong>{d.never} {tx("authentikUi.authentikTokens.never")}</strong>
        {d.far > 0 && (
          <>
            {" "}
            {tx("authentikUi.authentikTokens.and")} {d.far} {tx("authentikUi.authentikTokens.onlyInMoreThan")} {d.far_days} {tx("authentikUi.authentikTokens.days")}
          </>
        )}
        {tx("authentikUi.authentikTokens.expireTokensOfAuthentikItself")}
      </p>
      {d.hint && <p className="warn-box small">{d.hint}</p>}
      {d.items.length === 0 ? (
        !d.hint && <Empty>{tx("authentikUi.authentikTokens.everyTokenExpiresWithin")} {d.far_days} {tx("authentikUi.authentikTokens.days2")}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">{tx("authentikUi.authentikTokens.owner")}</th>
                <th scope="col">Token</th>
                <th scope="col">{tx("authentikUi.authentikTokens.kind")}</th>
                <th scope="col">Verloopt</th>
                <th scope="col">
                  <span className="sr-only">In Authentik</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {d.items.map((t) => (
                <TokenRow key={`${t.owner.username}/${t.identifier}`} t={t} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      {d.truncated && <p className="small muted">{tx("authentikUi.authentikTokens.onlyTheFirst2000Tokens")}</p>}
      <p className="small muted">
        {tx("authentikUi.authentikTokens.readOnlyInAuthentikYou")} <em>Expiring</em> {tx("authentikUi.authentikTokens.forTheTokenWithA")}
      </p>
    </>
  );
}

function TokenRow({ t }: { t: AuthentikToken }) {
  return (
    <tr>
      <td>
        {t.owner.username} {!t.owner.is_active && <Badge tone="neutral">{tx("authentikUi.authentikTokens.disabled")}</Badge>}{" "}
        {t.own && <Badge tone="warn">{tx("authentikUi.authentikTokens.vaultxServiceAccount")}</Badge>}
        {t.owner.name && t.owner.name !== t.owner.username && <div className="small muted">{t.owner.name}</div>}
      </td>
      <td>
        <code>{t.identifier}</code>
        {t.description && <div className="small muted">{t.description}</div>}
      </td>
      <td>{t.kind}</td>
      <td>
        {t.never ? (
          <Badge tone="bad">{tx("authentikUi.authentikTokens.never")}</Badge>
        ) : (
          <span title={formatDate(t.expires)}>{tx("authentikUi.authentikTokens.in")} {t.days_left} {tx("authentikUi.authentikTokens.days")}</span>
        )}
      </td>
      <td>
        {t.link && (
          <a href={t.link} target="_blank" rel="noreferrer">
            {tx("authentikUi.authentikTokens.openInAuthentik")}<span className="sr-only">: {t.owner.username}</span>
          </a>
        )}
      </td>
    </tr>
  );
}
