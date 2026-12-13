// Toegang > Tweede factor in Authentik (backlog 200): de actieve Authentik-gebruikers zonder TOTP,
// WebAuthn of ander MFA-toestel, beheerders eerst. Enkel voor instantiebeheerders, enkel lezen.
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AuthentikMfa, AuthentikMfaUser } from "../api/types";
import { formatDate, relative } from "../format";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";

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
      title="Tweede factor in Authentik"
      actions={
        <button className="btn small" onClick={() => void q.refetch()} disabled={q.isFetching}>
          {q.isFetching ? "Bezig…" : "Opnieuw nakijken"}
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
        <p>Geef het VaultX-serviceaccount in Authentik deze rechten (via zijn rol), of gebruik een token van een beheerder:</p>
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
  const kinds = Object.entries(d.kinds)
    .map(([k, n]) => `${k} ${n}`)
    .join(" · ");
  return (
    <>
      <p className="small">
        <strong>
          {d.with_mfa} van {d.checked}
        </strong>{" "}
        actieve gebruikers hebben een tweede factor{kinds ? ` (${kinds})` : ""}. Serviceaccounts tellen niet mee,
        herstelcodes alleen ook niet.
      </p>
      {d.without.length === 0 ? (
        <Empty>Iedereen heeft een tweede factor.</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Gebruiker</th>
                <th>Laatst aangemeld</th>
                <th>Opmerking</th>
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
      {d.truncated && <p className="small muted">Enkel de eerste 500 gebruikers zijn nagekeken.</p>}
      <p className="small muted">
        Alleen lezen. Een tweede factor verplichten doe je in Authentik: in de MFA-stap van de aanmeldflow zet je{" "}
        <em>Not configured action</em> op <em>Force the user to configure an authenticator</em>.
      </p>
    </>
  );
}

function MfaRow({ u }: { u: AuthentikMfaUser }) {
  const notes = [
    u.recovery_only && "enkel herstelcodes",
    u.unconfirmed && "inschrijving van een toestel niet afgemaakt",
  ].filter(Boolean);
  return (
    <tr>
      <td>
        {u.username}{" "}
        {u.is_superuser && <Badge tone="bad">beheerder</Badge>}
        {u.name && u.name !== u.username && <div className="small muted">{u.name}</div>}
      </td>
      <td title={u.last_login ? formatDate(u.last_login) : undefined}>{relative(u.last_login)}</td>
      <td className="small">{notes.join(", ") || "geen toestel"}</td>
      <td>
        {u.link && (
          <a href={u.link} target="_blank" rel="noreferrer">
            Openen in Authentik<span className="sr-only">: {u.username}</span>
          </a>
        )}
      </td>
    </tr>
  );
}
