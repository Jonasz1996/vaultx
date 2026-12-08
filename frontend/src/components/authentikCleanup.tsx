// SSO-migratie > Opruimen in Authentik (backlog 201): applicaties waarvan de host uit NPM weg is,
// providers zonder applicatie en applicaties zonder aanmelding in 90 dagen. Enkel lezen, enkel voor
// instantiebeheerders; verwijderen gebeurt in Authentik zelf.
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import type { AuthentikCleanup, CleanupItem, CleanupReason } from "../api/types";
import { formatDate } from "../format";
import { Card, Empty, ErrorBox, Loading } from "./ui";

export function AuthentikCleanupCard() {
  const q = useQuery({
    queryKey: ["sso-cleanup"],
    queryFn: () => api.get<AuthentikCleanup>("/api/v1/sso-migration/opruimen"),
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
  });
  return (
    <Card
      title="Opruimen in Authentik"
      actions={
        <button className="btn small" onClick={() => void q.refetch()} disabled={q.isFetching}>
          {q.isFetching ? "Bezig…" : "Opnieuw nakijken"}
        </button>
      }
    >
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error} />
      {q.data && <CleanupBody d={q.data} />}
    </Card>
  );
}

function CleanupBody({ d }: { d: AuthentikCleanup }) {
  if (!d.authentik) return <p className="small muted">{d.error ?? "Authentik is niet bereikbaar."}</p>;
  return (
    <>
      {d.warnings.length > 0 && (
        <div className="warn-box small">
          {d.warnings.map((w) => (
            <div key={w}>{w}</div>
          ))}
        </div>
      )}
      {d.items.length === 0 ? (
        <Empty>
          Niets op te ruimen: elke applicatie staat nog in NPM of had een aanmelding in de laatste {d.days} dagen, en
          elke provider hangt aan een applicatie.
        </Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Naam</th>
                <th>Soort</th>
                <th>Waarom</th>
                <th>
                  <span className="sr-only">In Authentik</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {d.items.map((i) => (
                <CleanupRow key={`${i.type}-${i.slug ?? i.provider_pk}`} i={i} />
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="small muted">
        Alleen lezen: verwijderen doe je in Authentik zelf, en kijk eerst na of niemand de app nog gebruikt.
        Nagekeken: {d.checked.applications} applicaties, waarvan {d.checked.with_events} met aanmeldingen (een
        LDAP-app geeft geen aanmeldingen door). De applicatie waarmee je in VaultX aanmeldt en wat Authentik zelf
        meebrengt, staan hier nooit.
      </p>
    </>
  );
}

function when(r: CleanupReason): string {
  if (!r.since) return "";
  return r.code === "host_weg" ? `sinds ${formatDate(r.since)}` : `laatste aanmelding ${formatDate(r.since)}`;
}

function CleanupRow({ i }: { i: CleanupItem }) {
  return (
    <tr>
      <td>
        {i.name}
        {i.slug && i.slug !== i.name && <div className="small muted mono">{i.slug}</div>}
      </td>
      <td className="small">
        {i.type === "application" ? "Applicatie" : "Provider"} · {i.method_label}
      </td>
      <td className="small">
        {i.reasons.map((r) => (
          <div key={r.code}>
            {r.message}
            {r.since && <span className="muted"> ({when(r)})</span>}
          </div>
        ))}
      </td>
      <td>
        {i.link && (
          <a href={i.link} target="_blank" rel="noreferrer">
            Openen in Authentik<span className="sr-only">: {i.name}</span>
          </a>
        )}
      </td>
    </tr>
  );
}
