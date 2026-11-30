// SSO-inventaris (punt 2, 30/11): alle apps op één blad, met wat elke app kent (OIDC, SAML, LDAP,
// proxy-header, geen login) en de doelmethode. Ook als CSV, om naast je homelab-documentatie te leggen.

import { useState } from "react";
import type { SsoMethod, SsoMigration } from "../api/types";
import { Badge, Card } from "./ui";

const TARGETS: { method: SsoMethod; label: string; hint: string }[] = [
  { method: "oidc", label: "OIDC", hint: "De app meldt zelf aan via Authentik" },
  { method: "ldap", label: "LDAP-outpost", hint: "De app bindt op de LDAP-outpost van Authentik" },
  { method: "forward_auth", label: "forward-auth", hint: "Authentik voor de proxy host in NPM" },
  { method: "keep_local", label: "lokaal laten", hint: "Bewust niet omzetten" },
];

function csvCell(v: string) {
  return /[",;\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v;
}

export function inventoryCsv(items: SsoMigration[]): string {
  const head = ["App", "URL", "Herkend als", "Kent", "Nu", "Aanbevolen", "Doel", "Status", "Reden"];
  const rows = items.map((r) => [
    r.name,
    r.url ?? "",
    r.kind_label ?? r.kind ?? "",
    r.capabilities.join(" "),
    r.current_label,
    r.recommended_method,
    r.target_method,
    r.status,
    r.recommended_reason,
  ]);
  return [head, ...rows].map((row) => row.map(csvCell).join(";")).join("\n") + "\n";
}

export function SsoInventory({ items }: { items: SsoMigration[] }) {
  const [open, setOpen] = useState(false);
  if (!items.length) return null;
  const count = (m: SsoMethod) => items.filter((r) => r.target_method === m).length;
  const todo = (m: SsoMethod) => items.filter((r) => r.target_method === m && r.status === "local").length;
  const unknown = items.filter((r) => !r.kind_label).length;

  const download = () => {
    const blob = new Blob([inventoryCsv(items)], { type: "text/csv;charset=utf-8" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = `sso-inventaris-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  return (
    <Card
      title="SSO-inventaris"
      actions={
        <>
          <button className="btn btn-ghost" onClick={() => setOpen(!open)}>
            {open ? "Verbergen" : "Alle apps tonen"}
          </button>
          <button className="btn" onClick={download}>
            CSV downloaden
          </button>
        </>
      }
    >
      <p className="muted small" style={{ marginTop: 0 }}>
        Voor elke app in de catalogus: OIDC waar de app het kent, anders de LDAP-outpost, anders forward-auth via NPM
        (ook voor apps zonder eigen login). Apps die SAML kennen, staan erbij; VaultX maakt zelf geen SAML-providers.
        {unknown > 0 &&
          ` ${unknown} app(s) herkent VaultX niet: die krijgen forward-auth. Zet een label # vaultx.type = <app> in NPM of kies zelf een doel.`}
      </p>
      <div className="stats">
        {TARGETS.map((t) => (
          <div key={t.method} className="stat" title={t.hint}>
            <div className="stat-value">{count(t.method)}</div>
            <div className="stat-label">
              {t.label}
              {todo(t.method) > 0 && t.method !== "keep_local" ? ` · ${todo(t.method)} te doen` : ""}
            </div>
          </div>
        ))}
      </div>
      {open && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>App</th>
                <th>Herkend als</th>
                <th>Kent</th>
                <th>Nu</th>
                <th>Doel</th>
              </tr>
            </thead>
            <tbody>
              {items.map((r) => (
                <tr key={r.application_id}>
                  <td>
                    <strong>{r.name}</strong>
                    {r.url && <div className="mono small muted">{r.url}</div>}
                  </td>
                  <td>{r.kind_label ?? <span className="muted">onbekend</span>}</td>
                  <td>
                    {r.capabilities.length ? (
                      r.capabilities.map((c) => <Badge key={c}>{c}</Badge>)
                    ) : (
                      <span className="muted">enkel eigen login</span>
                    )}
                  </td>
                  <td>{r.current_label}</td>
                  <td title={r.recommended_reason}>
                    {TARGETS.find((t) => t.method === r.target_method)?.label ?? r.target_method}
                    {r.target_overridden && <span className="muted small"> (zelf gekozen)</span>}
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
