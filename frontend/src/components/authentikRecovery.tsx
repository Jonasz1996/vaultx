// Toegang > Herstellink voor een gebruiker (backlog 227): een eenmalige link van Authentik waarmee iemand
// een nieuw wachtwoord of een nieuwe tweede factor instelt (bv. gsm kwijt). Enkel voor
// instantiebeheerders. De link staat enkel in het geheugen van deze pagina: VaultX bewaart of logt hem nooit.
import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { AuthentikRecovery, AuthentikRecoveryLink, AuthentikRecoveryUser } from "../api/types";
import { focusHeading, moveFocus } from "../focus";
import { formatDate, relative } from "../format";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";

const RECOVERY = "/api/v1/authentik-recovery";

export function AuthentikRecoveryCard() {
  const status = useQuery({
    queryKey: ["authentik-recovery"],
    queryFn: () => api.get<AuthentikRecovery>(RECOVERY),
    staleTime: 60_000,
  });
  return (
    <Card id="herstellink" title="Herstellink voor een gebruiker">
      {status.isLoading && <Loading />}
      <ErrorBox error={status.error} />
      {status.data && !status.data.authentik && (
        <p className="small muted">{status.data.error ?? "Authentik is niet bereikbaar."}</p>
      )}
      {status.data?.authentik && !status.data.flow && (
        <div className="warn-box small">
          <p>{status.data.error}</p>
        </div>
      )}
      {status.data?.authentik && status.data.flow && <RecoveryBody />}
    </Card>
  );
}

function RecoveryBody() {
  const [search, setSearch] = useState("");
  const [term, setTerm] = useState("");
  const [made, setMade] = useState<AuthentikRecoveryLink | null>(null);
  const [copied, setCopied] = useState<"ja" | "zelf" | null>(null);
  const field = useRef<HTMLInputElement>(null);
  // De knop "Herstellink maken" waarop je drukte: Verbergen zet de focus daar terug (backlog 230).
  const origin = useRef<HTMLElement | null>(null);
  const users = useQuery({
    queryKey: ["authentik-recovery", "users", term],
    queryFn: () => api.get<AuthentikRecoveryUser[]>(`${RECOVERY}/users`, { search: term }),
    enabled: term !== "",
    staleTime: 0,
  });
  const create = useMutation({
    mutationFn: (u: AuthentikRecoveryUser) => api.post<AuthentikRecoveryLink>(`${RECOVERY}/users/${u.pk}`),
    onMutate: () => setMade(null),
    onSuccess: (r) => {
      setMade(r);
      setCopied(null);
    },
  });

  // Een nieuwe link: meteen in het veld en geselecteerd, klaar om te kopiëren (backlog 230).
  useEffect(() => {
    if (made) moveFocus(field.current, origin.current?.closest("section.card"));
  }, [made]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.reset();
    setMade(null);
    setTerm(search.trim());
  };

  const copy = async () => {
    if (!made) return;
    try {
      await navigator.clipboard.writeText(made.link);
      setCopied("ja");
    } catch {
      // Geen klembord (bv. http op het LAN): de link selecteren, dan kopieert Ctrl+C hem.
      field.current?.select();
      setCopied("zelf");
    }
  };

  return (
    <>
      <p className="small">
        Iemand is zijn wachtwoord of zijn tweede factor kwijt? Maak een <strong>eenmalige link van Authentik</strong>{" "}
        waarmee die persoon via de herstelflow een nieuw wachtwoord of een nieuw toestel instelt. VaultX toont de link
        één keer en bewaart of logt hem nooit; de auditlog krijgt enkel voor wie.
      </p>
      <form className="row wrap" onSubmit={submit} role="search" aria-label="Gebruiker zoeken in Authentik">
        <input
          className="search"
          value={search}
          maxLength={100}
          placeholder="Gebruikersnaam, naam of e-mailadres"
          aria-label="Gebruiker in Authentik"
          onChange={(e) => setSearch(e.target.value)}
        />
        <button className="btn" disabled={!search.trim() || users.isFetching}>
          {users.isFetching ? "Zoeken…" : "Zoeken"}
        </button>
      </form>
      <ErrorBox error={users.error ?? create.error} />
      {made && (
        <div className="info-box stack">
          <strong>Herstellink voor {made.username}</strong>
          <div className="share-url">
            <input
              ref={field}
              readOnly
              aria-label={`Herstellink voor ${made.username}`}
              value={made.link}
              onFocus={(e) => e.currentTarget.select()}
            />
            <button className="btn" type="button" onClick={() => void copy()}>
              {copied === "ja" ? "Gekopieerd" : "Kopiëren"}
            </button>
            <button
              className="btn btn-ghost"
              type="button"
              onClick={(e) => {
                // Het veld en deze knop verdwijnen: terug naar de knop van die gebruiker, anders de kop.
                if (!moveFocus(origin.current, e.currentTarget)) focusHeading(e.currentTarget);
                setMade(null);
              }}
            >
              Verbergen
            </button>
          </div>
          <span className="small" role="status">
            {copied === "zelf"
              ? "Kopiëren lukte niet vanzelf: de link is geselecteerd, kopieer hem met Ctrl+C (⌘C)."
              : `Werkt één keer. Hoe lang, bepaalt Authentik (Default token duration); een nieuwe link voor ${made.username} vervangt deze. Wie de link heeft, stelt een nieuw wachtwoord of een nieuwe tweede factor in: geef hem enkel aan die persoon, via een veilig kanaal.`}
          </span>
        </div>
      )}
      {term && users.isLoading && <Loading />}
      {term && users.data && users.data.length === 0 && <Empty>Geen actieve gebruiker gevonden voor "{term}".</Empty>}
      {users.data && users.data.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Gebruiker</th>
                <th>Laatst aangemeld</th>
                <th>
                  <span className="sr-only">Herstellink</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {users.data.map((u) => (
                <tr key={u.pk}>
                  <td>
                    {u.username} {u.is_superuser && <Badge tone="bad">beheerder</Badge>}
                    {(u.name || u.email) && (
                      <div className="small muted">{[u.name !== u.username && u.name, u.email].filter(Boolean).join(" · ")}</div>
                    )}
                  </td>
                  <td title={u.last_login ? formatDate(u.last_login) : undefined}>{relative(u.last_login)}</td>
                  <td>
                    <button
                      className="btn small"
                      disabled={create.isPending}
                      aria-label={`Herstellink maken: ${u.username}`}
                      onClick={(e) => {
                        origin.current = e.currentTarget;
                        create.mutate(u);
                      }}
                    >
                      Herstellink maken
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
