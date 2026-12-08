// Verloopoverzicht (plugin verloopoverzicht): alles wat verloopt op één pagina. De server kent van
// kluisitems enkel id en datum; de naam zoekt deze pagina op in de ontgrendelde webkluis.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api/client";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { formatDate } from "../format";
import { EXPIRY_FIELD, useExpiryMarksSync } from "../vault/expiry";
import { useWebVault } from "../vault/webSession";
import { loadWebVault, SYNC_KEY } from "./VaultItems";

export interface ExpiryRow {
  key: string;
  kind: "npm-certificaat" | "authentik-certificaat" | "authentik-token" | "api-sleutel" | "kluisitem" | "noodtoegang";
  label: string;
  name: string;
  detail: string;
  expires_at: string | null;
  days_left: number | null;
  status: "verlopen" | "dringend" | "binnenkort" | "ok" | "nooit";
  link: string;
  reminders: boolean;
  /** Herinneringen komen van ClusterForge (infra, rolverdeling van de meldingen). */
  reminders_by?: "clusterforge";
  cipher_id: string | null;
  source: "veld" | "kaart" | null;
}

export interface ExpiryOverview {
  items: ExpiryRow[];
  errors: string[];
  is_admin: boolean;
  reminders: boolean;
  vault_marks_updated_at: string | null;
}

const KEY = ["verloop"];

const STATUS: Record<ExpiryRow["status"], { label: string; tone: "bad" | "warn" | "info" | "good" | "neutral" }> = {
  verlopen: { label: "verlopen", tone: "bad" },
  dringend: { label: "binnen 7 dagen", tone: "warn" },
  binnenkort: { label: "binnen 30 dagen", tone: "info" },
  ok: { label: "in orde", tone: "good" },
  nooit: { label: "verloopt niet", tone: "neutral" },
};

const dateOnly = new Intl.DateTimeFormat("nl-BE", { dateStyle: "medium" });

function when(row: ExpiryRow): string {
  if (!row.expires_at || row.days_left === null) return "—";
  const day = dateOnly.format(new Date(row.expires_at));
  if (row.days_left <= 0) return `${day} (${row.kind === "noodtoegang" ? "open" : "verlopen"})`;
  return `${day} (nog ${row.days_left} dag${row.days_left === 1 ? "" : "en"})`;
}

/** Noodtoegang verloopt niet maar gaat open: andere woorden bij dezelfde kleuren. */
function statusOf(row: ExpiryRow): { label: string; tone: "bad" | "warn" | "info" | "good" | "neutral" } {
  const st = STATUS[row.status];
  if (row.kind !== "noodtoegang") return st;
  if (row.status === "verlopen") return { ...st, label: "open" };
  return { ...st, label: row.status === "dringend" || row.status === "binnenkort" ? "gaat open" : "wacht" };
}

export function VerloopPage() {
  const qc = useQueryClient();
  const data = useQuery({ queryKey: KEY, queryFn: () => api.get<ExpiryOverview>("/api/v1/verloop") });
  const { key, request } = useWebVault();
  const vault = useQuery({
    queryKey: SYNC_KEY,
    queryFn: () => loadWebVault(request, key!),
    enabled: Boolean(key),
    staleTime: 30_000,
  });
  // Met de kluis open: meteen de vervaldata doorgeven (enkel id en datum) en daarna opnieuw tonen.
  useExpiryMarksSync(vault.data?.items, () => void qc.invalidateQueries({ queryKey: KEY }));
  const names = vault.data ? new Map(vault.data.items.map((i) => [i.id, i.name])) : null;
  const d = data.data;
  const rows = d?.items ?? [];
  const soon = rows.filter((r) => r.status === "verlopen" || r.status === "dringend").length;

  return (
    <>
      <PageHeader
        title="Verloopoverzicht"
        subtitle="Alles wat verloopt: certificaten, het Authentik-token van VaultX, API-sleutels en kluisitems met een vervaldatum. Herinneringen gaan 30, 7 en 1 dag vooraf via ntfy, en als het vernieuwd is volgt Opgelost. Certificaten zijn infra: die meldt ClusterForge."
        actions={
          <button
            className="btn"
            disabled={data.isFetching}
            onClick={() => void qc.fetchQuery({ queryKey: KEY, queryFn: () => api.get<ExpiryOverview>("/api/v1/verloop", { vernieuwen: true }) })}
          >
            {data.isFetching ? "Controleren…" : "Opnieuw controleren"}
          </button>
        }
      />
      {data.isLoading && <Loading />}
      <ErrorBox error={data.error} />
      {d && d.errors.length > 0 && (
        <div className="warn-box small">
          Niet alles was te lezen:
          <ul>
            {d.errors.map((e) => (
              <li key={e}>{e}</li>
            ))}
          </ul>
        </div>
      )}
      {d && d.is_admin && !d.reminders && (
        <div className="info-box small">
          Herinneringen gaan via ntfy, en dat staat nog niet aan. Stel het in bij{" "}
          <Link to="/instellingen/integraties">Integraties &gt; Meldingen (ntfy)</Link>.
        </div>
      )}
      {d && !d.is_admin && (
        <p className="small muted">
          Je ziet je eigen API-sleutels en kluisitems. Herinneringen via ntfy gaan enkel naar de beheerder van deze
          VaultX, dus over zijn eigen dingen.
        </p>
      )}
      {!key && (
        <div className="info-box small">
          Kluisitems: ontgrendel je kluis op <Link to="/vault">Mijn kluis</Link> om hun namen te zien en nieuwe
          vervaldata door te geven. Een vervaldatum zet je met het eigen veld <code>{EXPIRY_FIELD}</code> (bv.
          2027-03-31 of 31/03/2027) of als vervaldatum van een kaart. VaultX krijgt enkel het id van het item en de
          datum, nooit de naam of inhoud.
        </div>
      )}
      {d && (
        <Card title={`Alles (${rows.length})${soon > 0 ? `, waarvan ${soon} binnen 7 dagen of verlopen` : ""}`}>
          {rows.length === 0 ? (
            <Empty>Niets dat verloopt.</Empty>
          ) : (
            <table>
              <thead>
                <tr>
                  <th>Verloopt</th>
                  <th>Wat</th>
                  <th>Status</th>
                  <th>Uitleg</th>
                  <th>
                    <span className="sr-only">Acties</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const st = statusOf(r);
                  const name =
                    r.kind === "kluisitem"
                      ? (r.cipher_id && names?.get(r.cipher_id)) || "(kluis vergrendeld)"
                      : r.name;
                  return (
                    <tr key={r.key}>
                      <td>{when(r)}</td>
                      <td>
                        <div>{r.label}</div>
                        {name && <div className="small">{name}</div>}
                        {r.kind === "kluisitem" && (
                          <div className="small muted">{r.source === "kaart" ? "vervaldatum van de kaart" : EXPIRY_FIELD}</div>
                        )}
                      </td>
                      <td>
                        <Badge tone={st.tone}>{st.label}</Badge>
                        {!r.reminders && r.expires_at && (
                          <div className="small muted">
                            {r.reminders_by === "clusterforge" ? "meldt ClusterForge" : "geen herinneringen"}
                          </div>
                        )}
                      </td>
                      <td className="small">{r.kind === "kluisitem" ? "Een item in je kluis." : r.detail}</td>
                      <td>
                        {r.link !== "/verloop" && (
                          <Link className="btn btn-ghost" to={r.link}>
                            Openen
                          </Link>
                        )}
                        {r.kind === "kluisitem" && (
                          <Link className="btn btn-ghost" to="/vault">
                            Mijn kluis
                          </Link>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </Card>
      )}
      {d?.vault_marks_updated_at && (
        <p className="small muted">Vervaldata van je kluisitems laatst doorgegeven: {formatDate(d.vault_marks_updated_at)}.</p>
      )}
    </>
  );
}
