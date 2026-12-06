// N5: mislukte logins en geweigerde toegang uit Authentik, op het dashboard (enkel beheerders).
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { formatDate } from "../format";
import { Card, Empty, ErrorBox, Loading } from "./ui";

interface EventCount {
  key: string;
  count: number;
  last: string | null;
  others: string[];
}

interface EventRow {
  created: string;
  kind: "login_failed" | "denied" | "suspicious";
  user: string;
  app: string | null;
  ip: string | null;
  message: string;
}

interface AuthentikEvents {
  hours: number;
  since: string;
  error: string | null;
  truncated: boolean;
  failed_by_user: EventCount[];
  denied_by_app: EventCount[];
  opened_by_app: EventCount[];
  recent: EventRow[];
}

const KIND: Record<EventRow["kind"], string> = {
  login_failed: "mislukte login",
  denied: "geweigerd",
  suspicious: "verdacht",
};

function Counts({
  title,
  items,
  others,
  empty,
}: {
  title: string;
  items: EventCount[];
  others: string;
  empty: string;
}) {
  return (
    <div>
      <h3>{title}</h3>
      {items.length === 0 ? (
        <Empty>{empty}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th><span className="sr-only">Acties</span></th>
                <th>Aantal</th>
                <th>Laatst</th>
                <th>{others}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((c) => (
                <tr key={c.key}>
                  <td>
                    <strong>{c.key}</strong>
                  </td>
                  <td>{c.count}</td>
                  <td className="small">{formatDate(c.last)}</td>
                  <td className="small mono">{c.others.join(", ")}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export function AuthentikEventsCard() {
  const [hours, setHours] = useState(24);
  const q = useQuery({
    queryKey: ["authentik-events", hours],
    queryFn: () => api.get<AuthentikEvents>(`/api/v1/authentik-events?hours=${hours}`),
    refetchOnWindowFocus: false,
  });
  const d = q.data;
  return (
    <Card
      title="Authentik: mislukte logins en geweigerde toegang"
      actions={
        <select value={hours} onChange={(e) => setHours(Number(e.target.value))} aria-label="Periode">
          <option value={24}>laatste 24 uur</option>
          <option value={168}>laatste 7 dagen</option>
        </select>
      }
    >
      {q.isLoading ? (
        <Loading />
      ) : q.error ? (
        <ErrorBox error={q.error} />
      ) : !d ? null : d.error ? (
        <p className="muted">Authentik niet gelezen: {d.error}</p>
      ) : (
        <>
          {d.truncated && (
            <p className="muted small">
              Veel gebeurtenissen: VaultX telde enkel de laatste 200 per soort. Kies een kortere periode.
            </p>
          )}
          <div className="grid-2">
            <Counts
              title="Mislukte logins per gebruiker"
              items={d.failed_by_user}
              others="Vanaf IP"
              empty="Geen mislukte logins."
            />
            <Counts
              title="Geweigerde toegang per app"
              items={d.denied_by_app}
              others="Gebruikers"
              empty="Niemand geweigerd (Authentik logt dit enkel voor policies met Execution logging aan)."
            />
          </div>
          <Counts
            title="Geopend per app (ter vergelijking)"
            items={d.opened_by_app}
            others="Gebruikers"
            empty="Geen apps geopend via Authentik."
          />
          {d.recent.length > 0 && (
            <>
              <h3>Laatste gebeurtenissen</h3>
              <div className="table-wrap">
                <table>
                  <tbody>
                    {d.recent.map((e, i) => (
                      <tr key={`${e.created}-${String(i)}`}>
                        <td className="small">{formatDate(e.created)}</td>
                        <td>
                          <span className={e.kind === "login_failed" ? "badge" : "badge badge-bad"}>
                            {KIND[e.kind]}
                          </span>
                        </td>
                        <td>{e.user}</td>
                        <td>{e.app ?? ""}</td>
                        <td className="small mono">{e.ip ?? ""}</td>
                        <td className="small">{e.message}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </>
      )}
    </Card>
  );
}
