// Toegang > Tokens die nooit verlopen (backlog 213): API-tokens en app-wachtwoorden in Authentik zonder
// vervaldatum of met een vervaldatum ver weg, met de eigenaar. Enkel voor instantiebeheerders, enkel lezen.
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AuthentikToken, AuthentikTokens } from "../api/types";
import { formatDate } from "../format";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";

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
      title="Tokens die nooit verlopen"
      actions={
        <button className="btn small" onClick={() => void q.refetch()} disabled={q.isFetching}>
          {q.isFetching ? "Bezig…" : "Opnieuw nakijken"}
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
        <p>Geef het VaultX-serviceaccount in Authentik dit recht (via zijn rol), of gebruik een token van een beheerder:</p>
        <ul>
          {d.missing_rights.map((r) => (
            <li key={r}>
              <code>{r}</code>
            </li>
          ))}
        </ul>
      </div>
    );
  if (!d.authentik) return <p className="small muted">{d.error ?? "Authentik is niet bereikbaar."}</p>;
  return (
    <>
      <p className="small">
        Van de {d.checked} API-tokens en app-wachtwoorden verlopen er <strong>{d.never} nooit</strong>
        {d.far > 0 && (
          <>
            {" "}
            en {d.far} pas over meer dan {d.far_days} dagen
          </>
        )}
        . Tokens van Authentik zelf (outposts) tellen niet mee.
      </p>
      {d.hint && <p className="warn-box small">{d.hint}</p>}
      {d.items.length === 0 ? (
        !d.hint && <Empty>Elk token verloopt binnen {d.far_days} dagen.</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th scope="col">Eigenaar</th>
                <th scope="col">Token</th>
                <th scope="col">Soort</th>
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
      {d.truncated && <p className="small muted">Enkel de eerste 2000 tokens per soort zijn nagekeken.</p>}
      <p className="small muted">
        Alleen lezen. In Authentik zet je bij het token <em>Expiring</em> aan met een datum (tot dan blijft het
        werken), of verwijder je het als niemand het nog gebruikt.
      </p>
    </>
  );
}

function TokenRow({ t }: { t: AuthentikToken }) {
  return (
    <tr>
      <td>
        {t.owner.username} {!t.owner.is_active && <Badge tone="neutral">uitgeschakeld</Badge>}{" "}
        {t.own && <Badge tone="warn">serviceaccount van VaultX</Badge>}
        {t.owner.name && t.owner.name !== t.owner.username && <div className="small muted">{t.owner.name}</div>}
      </td>
      <td>
        <code>{t.identifier}</code>
        {t.description && <div className="small muted">{t.description}</div>}
      </td>
      <td>{t.kind}</td>
      <td>
        {t.never ? (
          <Badge tone="bad">nooit</Badge>
        ) : (
          <span title={formatDate(t.expires)}>over {t.days_left} dagen</span>
        )}
      </td>
      <td>
        {t.link && (
          <a href={t.link} target="_blank" rel="noreferrer">
            Openen in Authentik<span className="sr-only">: {t.owner.username}</span>
          </a>
        )}
      </td>
    </tr>
  );
}
