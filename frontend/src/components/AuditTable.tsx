import { Link } from "react-router";
import type { AuditEntry } from "../api/types";
import { describeAudit, outcomeLabels } from "../auditText";
import { formatDate } from "../format";
import { useNamespaces, useT } from "../i18n";
import { Badge, Loading } from "./ui";

const outcomeTone = { success: "good", failure: "warn", denied: "bad" } as const;

export function AuditTable({ items, compact = false }: { items: AuditEntry[]; compact?: boolean }) {
  // De zinnen per actie staan in de naamruimte audit; die laadt hier, want de tabel staat ook op het
  // dashboard en bij gebruikers, organisaties en apps.
  const ready = useNamespaces("audit");
  const t = useT();
  if (!ready) return <Loading />;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>{t("audit.table.time")}</th>
            <th>{t("audit.table.what")}</th>
            <th>{t("audit.table.actor")}</th>
            <th>{t("audit.table.outcome")}</th>
            {!compact && <th>{t("audit.table.target")}</th>}
            {!compact && <th>{t("audit.table.ip")}</th>}
            {!compact && <th>{t("audit.table.details")}</th>}
          </tr>
        </thead>
        <tbody>
          {items.map((e) => {
            // Leesbare zin (backlog 138) met de technische actie eronder; onbekend = enkel de code.
            const what = describeAudit(e);
            return (
              <tr key={e.id}>
                <td className="nowrap">{formatDate(e.occurred_at)}</td>
                <td>
                  {what && <div>{what}</div>}
                  <code className={what ? "small muted" : undefined}>{e.action}</code>
                </td>
                <td>
                  {e.actor_user_id ? (
                    <Link to={`/users/${e.actor_user_id}`}>{e.actor_label ?? e.actor_user_id}</Link>
                  ) : (
                    <span className="muted">
                      {e.actor_type}
                      {e.actor_label ? `: ${e.actor_label}` : ""}
                    </span>
                  )}
                </td>
                <td>
                  <Badge tone={outcomeTone[e.outcome]}>{outcomeLabels[e.outcome] ?? e.outcome}</Badge>
                </td>
                {!compact && (
                  <td className="small">
                    {e.target_type && (
                      <>
                        {e.target_type} <span className="muted mono">{e.target_id?.slice(0, 8)}</span>
                      </>
                    )}
                  </td>
                )}
                {!compact && <td className="small mono">{e.ip_address}</td>}
                {!compact && (
                  <td>
                    {Object.keys(e.details).length > 0 && (
                      <details>
                        <summary>{t("audit.table.show")}</summary>
                        <pre>{JSON.stringify(e.details, null, 2)}</pre>
                        <div className="muted small mono">{t("audit.table.hash", { hash: e.hash.slice(0, 16) })}</div>
                      </details>
                    )}
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
