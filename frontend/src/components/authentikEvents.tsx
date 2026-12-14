// N5: mislukte logins en geweigerde toegang uit Authentik, op het dashboard (enkel beheerders).
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { formatDate } from "../format";
import { labels, useT } from "../i18n";
import { Card, Empty, ErrorBox, Loading } from "./ui";
import { serverText } from "../i18n/server";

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

const KIND = labels("access.events.kind", ["login_failed", "denied", "suspicious"]);

function Counts({
  title,
  subject,
  items,
  others,
  empty,
}: {
  title: string;
  subject: string;
  items: EventCount[];
  others: string;
  empty: string;
}) {
  const t = useT();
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
                <th>
                  <span className="sr-only">{subject}</span>
                </th>
                <th>{t("access.events.count")}</th>
                <th>{t("access.events.last")}</th>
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
  const t = useT();
  const [hours, setHours] = useState(24);
  const q = useQuery({
    queryKey: ["authentik-events", hours],
    queryFn: () => api.get<AuthentikEvents>(`/api/v1/authentik-events?hours=${hours}`),
    refetchOnWindowFocus: false,
  });
  const d = q.data;
  return (
    <Card
      title={t("access.events.title")}
      actions={
        <select
          value={hours}
          onChange={(e) => setHours(Number(e.target.value))}
          aria-label={t("access.events.period")}
        >
          <option value={24}>{t("access.events.last24h")}</option>
          <option value={168}>{t("access.events.last7d")}</option>
        </select>
      }
    >
      {q.isLoading ? (
        <Loading />
      ) : q.error ? (
        <ErrorBox error={q.error} />
      ) : !d ? null : d.error ? (
        <p className="muted">{t("access.events.notRead", { error: serverText(d.error) })}</p>
      ) : (
        <>
          {d.truncated && (
            <p className="muted small">{t("access.events.truncated")}</p>
          )}
          <div className="grid-2">
            <Counts
              title={t("access.events.failedByUser")}
              subject={t("access.events.user")}
              items={d.failed_by_user}
              others={t("access.events.fromIp")}
              empty={t("access.events.noFailed")}
            />
            <Counts
              title={t("access.events.deniedByApp")}
              subject={t("access.events.app")}
              items={d.denied_by_app}
              others={t("access.events.users")}
              empty={t("access.events.noDenied")}
            />
          </div>
          <Counts
            title={t("access.events.openedByApp")}
            subject={t("access.events.app")}
            items={d.opened_by_app}
            others={t("access.events.users")}
            empty={t("access.events.noOpened")}
          />
          {d.recent.length > 0 && (
            <>
              <h3>{t("access.events.recent")}</h3>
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
