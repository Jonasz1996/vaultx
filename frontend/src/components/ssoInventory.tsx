// SSO-inventaris (punt 2, 30/11): alle apps op één blad, met wat elke app kent (OIDC, SAML, LDAP,
// proxy-header, geen login) en de doelmethode. Ook als CSV, om naast je homelab-documentatie te leggen.

import { useState } from "react";
import type { SsoMethod, SsoMigration } from "../api/types";
import { t as translate } from "../i18n/core";
import { useT } from "../i18n";
import { Badge, Card } from "./ui";

const TARGETS: SsoMethod[] = ["oidc", "ldap", "forward_auth", "keep_local"];

/** Hoe de app nu binnenkomt (lokaal, OIDC, ...), in de taal van de gebruiker; de server geeft
 * het Nederlands mee als current_label. */
export function currentLabel(r: Pick<SsoMigration, "current_method" | "current_label">): string {
  const key = `ssoMigration.current.${r.current_method}`;
  const text = translate(key);
  return text === key ? r.current_label : text;
}

function csvCell(v: string) {
  return /[",;\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
}

export function inventoryCsv(items: SsoMigration[]): string {
  const head = ["app", "url", "kind", "capabilities", "current", "recommended", "target", "status", "reason"].map((c) =>
    translate(`ssoMigration.ssoInventory.csv.${c}`),
  );
  const rows = items.map((r) => [
    r.name,
    r.url ?? "",
    r.kind_label ?? r.kind ?? "",
    r.capabilities.join(" "),
    currentLabel(r),
    r.recommended_method,
    r.target_method,
    r.status,
    r.recommended_reason,
  ]);
  return [head, ...rows].map((row) => row.map(csvCell).join(";")).join("\n") + "\n";
}

export function SsoInventory({ items }: { items: SsoMigration[] }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  if (!items.length) return null;
  const count = (m: SsoMethod) => items.filter((r) => r.target_method === m).length;
  const todo = (m: SsoMethod) => items.filter((r) => r.target_method === m && r.status === "local").length;
  const unknown = items.filter((r) => !r.kind_label).length;
  const label = (m: string) => {
    const key = `ssoMigration.ssoInventory.targets.${m}.label`;
    const text = t(key);
    return text === key ? m : text;
  };

  const download = () => {
    const blob = new Blob([inventoryCsv(items)], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `${t("ssoMigration.ssoInventory.fileName")}-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <Card
      title={t("ssoMigration.ssoInventory.title")}
      actions={
        <>
          <button className="btn btn-ghost" onClick={() => setOpen(!open)}>
            {open ? t("ssoMigration.ssoInventory.hide") : t("ssoMigration.ssoInventory.showAll")}
          </button>
          <button className="btn" onClick={download}>
            {t("ssoMigration.ssoInventory.downloadCsv")}
          </button>
        </>
      }
    >
      <p className="muted small" style={{ marginTop: 0 }}>
        {t("ssoMigration.ssoInventory.intro")}
        {unknown > 0 && ` ${t("ssoMigration.ssoInventory.unknown", { unknown })}`}
      </p>
      <div className="stats">
        {TARGETS.map((m) => (
          <div key={m} className="stat" title={t(`ssoMigration.ssoInventory.targets.${m}.hint`)}>
            <div className="stat-value">{count(m)}</div>
            <div className="stat-label">
              {label(m)}
              {todo(m) > 0 && m !== "keep_local" ? ` · ${t("ssoMigration.ssoInventory.todo", { todo: todo(m) })}` : ""}
            </div>
          </div>
        ))}
      </div>
      {open && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("ssoMigration.ssoInventory.csv.app")}</th>
                <th>{t("ssoMigration.ssoInventory.csv.kind")}</th>
                <th>{t("ssoMigration.ssoInventory.csv.capabilities")}</th>
                <th>{t("ssoMigration.ssoInventory.csv.current")}</th>
                <th>{t("ssoMigration.ssoInventory.csv.target")}</th>
              </tr>
            </thead>
            <tbody>
              {items.map((r) => (
                <tr key={r.application_id}>
                  <td>
                    <strong>{r.name}</strong>
                    {r.url && <div className="mono small muted">{r.url}</div>}
                  </td>
                  <td>{r.kind_label ?? <span className="muted">{t("ssoMigration.ssoInventory.unknownKind")}</span>}</td>
                  <td>
                    {r.capabilities.length ? (
                      r.capabilities.map((c) => <Badge key={c}>{c}</Badge>)
                    ) : (
                      <span className="muted">{t("ssoMigration.ssoInventory.ownLoginOnly")}</span>
                    )}
                  </td>
                  <td>{currentLabel(r)}</td>
                  <td title={r.recommended_reason}>
                    {label(r.target_method)}
                    {r.target_overridden && <span className="muted small"> {t("ssoMigration.ssoInventory.chosen")}</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}
