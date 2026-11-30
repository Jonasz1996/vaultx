/**
 * Noodtoegang (backlog 24): een vertrouwd persoon kan na een wachttijd je kluis bekijken.
 *
 * Toegang geven: je browser versleutelt je user key met de publieke sleutel van die persoon (na je
 * master password). De server geeft die blob pas vrij als je een aanvraag goedkeurt, of na de
 * wachttijd als je niet weigert. De vertrouwde persoon ontsleutelt alles in de eigen browser.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import { Badge, Empty, ErrorBox, Loading, Modal } from "../components/ui";
import { formatDate } from "../format";
import { openOrgKey, openPrivateKey, type UserKey } from "./crypto";
import { decryptCipher, type ItemView, type RawCipher } from "./items";
import { useWebVault } from "./webSession";

export const EMERGENCY_KEY = ["webvault", "emergency"];
const BASE = "/api/v1/me/vault/emergency";
export const WAIT_CHOICES = [1, 2, 3, 7, 14, 30];

export interface EmergencyRow {
  id: string;
  user_id: string;
  name: string;
  email: string | null;
  wait_days: number;
  status: "confirmed" | "requested" | "approved";
  requested_at: string | null;
  auto_approve_at: string | null;
  approved_at: string | null;
  last_viewed_at: string | null;
  key_valid: boolean;
  created_at: string;
}

interface Overview {
  granted: EmergencyRow[];
  trusted: EmergencyRow[];
}

interface Candidate {
  user_id: string;
  name: string;
  email: string;
  public_key: string;
  fingerprint: string;
  phrase: string;
}

function days(n: number): string {
  return n === 1 ? "1 dag" : `${n} dagen`;
}

/** Statuslabel vanuit het standpunt van de eigenaar of van de vertrouwde persoon. */
export function statusLabel(row: EmergencyRow, side: "granted" | "trusted"): { text: string; tone: "neutral" | "warn" | "bad" | "good" } {
  if (!row.key_valid)
    return side === "granted"
      ? { text: "opnieuw bevestigen", tone: "warn" }
      : { text: "wacht op nieuwe bevestiging", tone: "warn" };
  if (row.status === "approved") return { text: "heeft toegang", tone: "bad" };
  if (row.status === "requested") return { text: `aangevraagd, vrij op ${formatDate(row.auto_approve_at)}`, tone: "warn" };
  return { text: `klaar, wachttijd ${days(row.wait_days)}`, tone: "neutral" };
}

function useOverview(fresh = false) {
  // De melding kijkt elke minuut opnieuw; het venster haalt altijd de laatste stand op.
  return useQuery({
    queryKey: EMERGENCY_KEY,
    queryFn: () => api.get<Overview>(BASE),
    refetchInterval: fresh ? false : 60_000,
    refetchOnMount: fresh ? "always" : true,
  });
}

/** Melding bovenaan de webkluis: iemand vraagt noodtoegang tot jouw kluis. */
export function EmergencyBanner({ onOpen }: { onOpen: () => void }) {
  const qc = useQueryClient();
  const overview = useOverview();
  const decide = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) => api.post(`${BASE}/${id}/decision`, { approve }),
    onSettled: () => qc.invalidateQueries({ queryKey: EMERGENCY_KEY }),
  });
  const asking = (overview.data?.granted ?? []).filter((r) => r.status !== "confirmed");
  if (!asking.length) return null;
  return (
    <div className="warn-box wv-pending" role="alert">
      {asking.map((r) => (
        <div key={r.id} className="row wrap">
          <span>
            {r.status === "approved" ? (
              <>
                <strong>{r.name}</strong> heeft noodtoegang tot je kluis.
              </>
            ) : (
              <>
                <strong>{r.name}</strong> vraagt noodtoegang tot je kluis. Zonder weigering kan die erbij vanaf{" "}
                {formatDate(r.auto_approve_at)}.
              </>
            )}
          </span>
          <span className="row">
            <button className="btn" disabled={decide.isPending} onClick={() => decide.mutate({ id: r.id, approve: false })}>
              {r.status === "approved" ? "Toegang dichtzetten" : "Weigeren"}
            </button>
            {r.status === "requested" && (
              <button className="btn btn-ghost" disabled={decide.isPending} onClick={() => decide.mutate({ id: r.id, approve: true })}>
                Nu goedkeuren
              </button>
            )}
            <button className="btn-link" onClick={onOpen}>
              details
            </button>
          </span>
        </div>
      ))}
      <ErrorBox error={decide.error} />
    </div>
  );
}

export function EmergencyDialog({
  userKey,
  privateKey,
  onClose,
}: {
  userKey: UserKey;
  privateKey: string | null;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const overview = useOverview(true);
  const [viewing, setViewing] = useState<EmergencyRow | null>(null);
  const [regrant, setRegrant] = useState<EmergencyRow | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: EMERGENCY_KEY });
  const act = useMutation({
    mutationFn: async ({ row, what }: { row: EmergencyRow; what: "revoke" | "request" | "approve" | "reject" }) => {
      if (what === "revoke") return api.delete(`${BASE}/${row.id}`);
      if (what === "request") return api.post(`${BASE}/${row.id}/request`, {});
      return api.post(`${BASE}/${row.id}/decision`, { approve: what === "approve" });
    },
    onSettled: refresh,
  });

  if (viewing) {
    return (
      <Modal title={`Kluis van ${viewing.name}`} open onClose={onClose} wide>
        <button className="btn-link" onClick={() => setViewing(null)}>
          ← terug naar noodtoegang
        </button>
        <EmergencyVault row={viewing} userKey={userKey} privateKey={privateKey} />
      </Modal>
    );
  }

  const data = overview.data;
  return (
    <Modal title="Noodtoegang" open onClose={onClose} wide>
      <p className="small muted">
        Geef een vertrouwd persoon toegang tot je kluis voor als jou iets overkomt. Die persoon vraagt toegang aan; jij
        kan weigeren tot de wachttijd om is. Daarna kan die je items <strong>bekijken</strong> (niet wijzigen). Alles
        blijft versleuteld: je sleutel wordt in je browser versleuteld voor die persoon alleen.
      </p>
      {overview.isLoading && <Loading />}
      <ErrorBox error={overview.error ?? act.error} />
      {data && (
        <>
          <section className="stack">
            <h3>Wie mag bij mijn kluis</h3>
            {data.granted.length === 0 ? (
              <Empty>Nog niemand.</Empty>
            ) : (
              <ul className="plain-list">
                {data.granted.map((r) => {
                  const label = statusLabel(r, "granted");
                  return (
                    <li key={r.id} className="row wrap">
                      <span>
                        {r.name} {r.email && <span className="muted small">({r.email})</span>}{" "}
                        <Badge tone={label.tone}>{label.text}</Badge>
                        {r.last_viewed_at && <span className="muted small"> laatst bekeken {formatDate(r.last_viewed_at)}</span>}
                      </span>
                      <span className="row">
                        {r.status === "requested" && (
                          <button className="btn" onClick={() => act.mutate({ row: r, what: "approve" })}>
                            Nu goedkeuren
                          </button>
                        )}
                        {r.status !== "confirmed" && (
                          <button className="btn" onClick={() => act.mutate({ row: r, what: "reject" })}>
                            {r.status === "approved" ? "Dichtzetten" : "Weigeren"}
                          </button>
                        )}
                        {!r.key_valid && (
                          <button className="btn" onClick={() => setRegrant(r)}>
                            Opnieuw bevestigen
                          </button>
                        )}
                        <button
                          className="btn btn-ghost"
                          aria-label={`Noodtoegang van ${r.name} intrekken`}
                          onClick={() => act.mutate({ row: r, what: "revoke" })}
                        >
                          Intrekken
                        </button>
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
            <GrantForm again={regrant} onDone={() => setRegrant(null)} />
          </section>

          <section className="stack">
            <h3>Bij wie mag ik</h3>
            {data.trusted.length === 0 ? (
              <Empty>Niemand koos jou als vertrouwd persoon.</Empty>
            ) : (
              <ul className="plain-list">
                {data.trusted.map((r) => {
                  const label = statusLabel(r, "trusted");
                  return (
                    <li key={r.id} className="row wrap">
                      <span>
                        {r.name} {r.email && <span className="muted small">({r.email})</span>}{" "}
                        <Badge tone={label.tone === "bad" ? "good" : label.tone}>{label.text}</Badge>
                      </span>
                      <span className="row">
                        {r.status === "confirmed" && r.key_valid && (
                          <button className="btn" onClick={() => act.mutate({ row: r, what: "request" })}>
                            Toegang aanvragen
                          </button>
                        )}
                        {r.status === "approved" && r.key_valid && (
                          <button className="btn btn-primary" onClick={() => setViewing(r)}>
                            Kluis bekijken
                          </button>
                        )}
                        <button className="btn btn-ghost" onClick={() => act.mutate({ row: r, what: "revoke" })}>
                          Afzien
                        </button>
                      </span>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>
        </>
      )}
    </Modal>
  );
}

function GrantForm({ again, onDone }: { again: EmergencyRow | null; onDone: () => void }) {
  const qc = useQueryClient();
  const { wrapUserKey } = useWebVault();
  const [email, setEmail] = useState("");
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [wait, setWait] = useState(7);
  const [password, setPassword] = useState("");
  const target = again?.email ?? email;

  const lookup = useMutation({
    mutationFn: (addr: string) => api.get<Candidate>(`${BASE}/lookup`, { email: addr }),
    onSuccess: (c) => setCandidate(c),
  });
  const grant = useMutation({
    mutationFn: async () => {
      if (!candidate) return;
      const key = await wrapUserKey(password, candidate.public_key);
      await api.post(BASE, {
        grantee_id: candidate.user_id,
        wait_days: again?.wait_days ?? wait,
        key_encrypted: key,
        fingerprint: candidate.fingerprint,
      });
    },
    onSuccess: async () => {
      setCandidate(null);
      setEmail("");
      setPassword("");
      onDone();
      await qc.invalidateQueries({ queryKey: EMERGENCY_KEY });
    },
  });

  const search = (e: FormEvent) => {
    e.preventDefault();
    if (target.trim()) lookup.mutate(target.trim());
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (password) grant.mutate();
  };

  return (
    <div className="stack">
      <h4>{again ? `${again.name} opnieuw bevestigen` : "Vertrouwd persoon toevoegen"}</h4>
      {!candidate ? (
        <form className="row wrap" onSubmit={search}>
          {!again && (
            <label>
              E-mailadres van de kluis
              <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
            </label>
          )}
          <button className="btn">{again ? "Sleutel ophalen" : "Zoeken"}</button>
        </form>
      ) : (
        <form className="stack" onSubmit={submit}>
          <p>
            <strong>{candidate.name}</strong> ({candidate.email})<br />
            <span className="small muted">
              Vingerafdruk van de sleutel: <code>{candidate.phrase}</code>. Vergelijk ze eventueel met wat die persoon in
              de eigen noodtoegang ziet.
            </span>
          </p>
          {!again && (
            <label>
              Wachttijd
              <select aria-label="Wachttijd" value={wait} onChange={(e) => setWait(Number(e.target.value))}>
                {WAIT_CHOICES.map((d) => (
                  <option key={d} value={d}>
                    {days(d)}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label>
            Je master password
            <input
              type="password"
              aria-label="Master password voor noodtoegang"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <div className="row">
            <button className="btn btn-primary" disabled={grant.isPending || !password}>
              {grant.isPending ? "Bezig…" : "Toegang geven"}
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setCandidate(null)}>
              Annuleren
            </button>
          </div>
        </form>
      )}
      <ErrorBox error={lookup.error ?? grant.error} />
    </div>
  );
}

/** De kluis van de eigenaar, enkel lezen, ontsleuteld in deze browser. */
function EmergencyVault({ row, userKey, privateKey }: { row: EmergencyRow; userKey: UserKey; privateKey: string | null }) {
  const [shown, setShown] = useState<Set<string>>(new Set());
  const vault = useQuery({
    queryKey: [...EMERGENCY_KEY, row.id, "vault"],
    staleTime: 0,
    gcTime: 0,
    queryFn: async () => {
      if (!privateKey) throw new Error("Je kluis mist een sleutelpaar; log eens in met een Bitwarden-app.");
      const data = await api.get<{ key_encrypted: string; ciphers: RawCipher[] }>(`${BASE}/${row.id}/vault`);
      const key = await openOrgKey(data.key_encrypted, await openPrivateKey(privateKey, userKey));
      const items: ItemView[] = [];
      for (const raw of data.ciphers) items.push(await decryptCipher(raw, key));
      return items.sort((a, b) => a.name.localeCompare(b.name));
    },
  });
  if (vault.isLoading) return <Loading />;
  if (vault.error) return <ErrorBox error={vault.error} />;
  const items = vault.data ?? [];
  if (!items.length) return <Empty>Deze kluis is leeg.</Empty>;
  const toggle = (id: string) =>
    setShown((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  return (
    <div className="table-wrap">
    <table>
      <thead>
        <tr>
          <th>Naam</th>
          <th>Gebruikersnaam</th>
          <th>Wachtwoord</th>
          <th>Website of notitie</th>
        </tr>
      </thead>
      <tbody>
        {items.map((i) => (
          <tr key={i.id}>
            <td>{i.name}</td>
            <td className="mono">{i.login.username}</td>
            <td className="mono">
              {i.login.password && (
                <>
                  {shown.has(i.id) ? i.login.password : "••••••••"}{" "}
                  <button className="btn-link" onClick={() => toggle(i.id)} aria-label={`Wachtwoord van ${i.name} tonen`}>
                    {shown.has(i.id) ? "verbergen" : "tonen"}
                  </button>
                </>
              )}
            </td>
            <td className="small">{i.login.uris[0]?.uri || i.notes.slice(0, 80)}</td>
          </tr>
        ))}
      </tbody>
    </table>
    </div>
  );
}
