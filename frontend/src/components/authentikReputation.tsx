// Toegang > Mislukte aanmeldingen in Authentik (backlog 237): de reputatiescores van Authentik per IP-adres
// en gebruikersnaam (-1 per mislukte aanmelding, +1 per gelukte), de laagste eerst. Zo zie je wie op
// Authentik probeert te raden, en van waar. "Score wissen" begint die combinatie opnieuw bij 0; elke
// wissing staat in de auditlog. Enkel voor instantiebeheerders.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { api } from "../api/client";
import type { AuthentikReputation, AuthentikReputationScore } from "../api/types";
import { focusHeading } from "../focus";
import { formatDate, relative } from "../format";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";

const KEY = ["authentik-reputation"];
const BASE = "/api/v1/authentik-reputation";

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export function AuthentikReputationCard() {
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: KEY,
    queryFn: () => api.get<AuthentikReputation>(BASE),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });
  const [confirm, setConfirm] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  // De knop waarmee je wiste: zijn rij verdwijnt straks (backlog 230).
  const origin = useRef<HTMLElement | null>(null);
  const clear = useMutation({
    mutationFn: (s: AuthentikReputationScore) => api.delete(`${BASE}/${s.pk}`),
    onMutate: () => setDone(null),
    onSuccess: (_, s) => {
      setDone(`Score van ${s.identifier} op ${s.ip} gewist.`);
      // De rij verdwijnt: de focus naar de kop van de kaart, de melding leest een schermlezer voor.
      focusHeading(origin.current);
      void qc.invalidateQueries({ queryKey: KEY });
    },
    onSettled: () => setConfirm(null),
  });
  // Eerste klik: "Zeker?"; tweede klik op dezelfde knop wist.
  const ask = (s: AuthentikReputationScore, el: HTMLElement) => {
    if (confirm !== s.pk) {
      setConfirm(s.pk);
      return;
    }
    origin.current = el;
    clear.mutate(s);
  };
  return (
    <Card
      id="reputatie"
      title="Mislukte aanmeldingen in Authentik"
      actions={
        <button
          className="btn small"
          onClick={() => void q.refetch()}
          disabled={q.isFetching}
          aria-label="Opnieuw laden: mislukte aanmeldingen"
        >
          {q.isFetching ? "Bezig…" : "Opnieuw laden"}
        </button>
      }
    >
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error ?? clear.error} />
      {done && (
        <p className="info-box small" role="status">
          {done}
        </p>
      )}
      {q.data && <ReputationBody d={q.data} confirm={confirm} busy={clear.isPending} ask={ask} />}
    </Card>
  );
}

function ReputationBody({
  d,
  confirm,
  busy,
  ask,
}: {
  d: AuthentikReputation;
  confirm: string | null;
  busy: boolean;
  ask: (s: AuthentikReputationScore, el: HTMLElement) => void;
}) {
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
      {d.items.length === 0 ? (
        <Empty>Geen mislukte aanmeldingen: geen enkele combinatie van gebruikersnaam en IP-adres staat onder 0.</Empty>
      ) : (
        <>
          <p className="small">
            <strong>{count(d.items.length, "combinatie", "combinaties")}</strong> van gebruikersnaam en IP-adres met
            een negatieve score: {count(d.ips, "IP-adres", "IP-adressen")},{" "}
            {count(d.identifiers, "gebruikersnaam", "gebruikersnamen")}.
          </p>
          <div className="table-wrap">
            <table className="ak-reputation">
              <thead>
                <tr>
                  <th scope="col">IP-adres</th>
                  <th scope="col">Gebruikersnaam</th>
                  <th scope="col">Score</th>
                  <th scope="col">Laatste poging</th>
                  <th scope="col">
                    <span className="sr-only">Score wissen</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {d.items.map((s) => (
                  <tr key={s.pk}>
                    <td>
                      <code>{s.ip}</code>
                      {(s.place || s.network) && (
                        <div className="small muted">{[s.place, s.network].filter(Boolean).join(" · ")}</div>
                      )}
                    </td>
                    <td>{s.identifier || <span className="muted">(leeg)</span>}</td>
                    <td>
                      <Badge tone={s.score <= -5 ? "bad" : "warn"}>{s.score}</Badge>
                    </td>
                    <td title={formatDate(s.updated)}>{relative(s.updated)}</td>
                    <td>
                      <button
                        className={confirm === s.pk ? "btn small btn-danger" : "btn small"}
                        disabled={busy}
                        onClick={(e) => ask(s, e.currentTarget)}
                      >
                        {confirm === s.pk ? "Zeker? Wissen" : "Score wissen"}
                        <span className="sr-only">
                          : {s.identifier} op {s.ip}
                        </span>
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {d.truncated && <p className="small muted">Enkel de laagste 1000 scores zijn gelezen.</p>}
        </>
      )}
      <p className="small muted">
        Authentik verlaagt de score van een gebruikersnaam op een IP-adres met 1 bij elke mislukte aanmelding (ook voor
        een naam die niet bestaat) en verhoogt ze met 1 bij een gelukte. Met een <em>Reputation Policy</em> in je
        aanmeldflow vraagt Authentik vanaf een drempel een captcha of weigert het. Score wissen begint die combinatie
        opnieuw bij 0; elke wissing staat in de auditlog.
        {d.link && (
          <>
            {" "}
            <a href={d.link} target="_blank" rel="noreferrer">
              Openen in Authentik
            </a>
          </>
        )}
      </p>
    </>
  );
}
