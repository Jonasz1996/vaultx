// API-sleutels voor de lees-API (/api/v1/stats), bv. voor een eigen dashboard (eigen account).
// Een sleutel kan enkel tellingen lezen: geen kluisitems, notities of links, en niets wijzigen.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { formatDate, relative } from "../format";
import { useT } from "../i18n";
import { Badge, Card, ErrorBox } from "./ui";

const BASE = "/api/v1/me/api-keys";

interface ApiKey {
  id: string;
  name: string;
  prefix: string;
  created_at: string;
  expires_at: string | null;
  last_used_at: string | null;
  last_used_ip: string | null;
  warnings: string[];
}

// De server geeft de opmerkingen in het Nederlands (ook gebruikt door de doctor en Verloop); hier vertaald.
function warningText(t: (key: string, vars?: Record<string, string | number>) => string, warning: string): string {
  const days = /^(\d+) dagen niet gebruikt$/.exec(warning);
  if (days) return t("users.apiKeys.warnings.unused", { count: Number(days[1]) });
  const known: Record<string, string> = {
    "geen vervaldatum": "noExpiry",
    verlopen: "expired",
    "nooit gebruikt": "neverUsed",
  };
  return known[warning] ? t(`users.apiKeys.warnings.${known[warning]}`) : warning;
}

export function ApiKeys({ isAdmin }: { isAdmin: boolean }) {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["me", "api-keys"], queryFn: () => api.get<ApiKey[]>(BASE) });
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("Dashboard");
  const [days, setDays] = useState("90");
  const [token, setToken] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const refresh = () => void qc.invalidateQueries({ queryKey: ["me", "api-keys"] });
  const add = useMutation({
    mutationFn: () =>
      api.post<{ token: string }>(BASE, { name, expires_in_days: Number(days) }),
    onSuccess: (data) => {
      setToken(data.token);
      setCopied(false);
      setAdding(false);
      refresh();
    },
  });
  const revoke = useMutation({ mutationFn: (id: string) => api.delete(`${BASE}/${id}`), onSuccess: refresh });

  const keys = q.data ?? [];
  const example = `curl -H "Authorization: Bearer ${token ?? "vxk_..."}" ${window.location.origin}/api/v1/stats`;
  return (
    <Card
      title={t("users.apiKeys.title")}
      actions={
        !adding && (
          <button className="btn" onClick={() => setAdding(true)}>
            {t("users.apiKeys.create")}
          </button>
        )
      }
    >
      <ErrorBox error={q.error ?? add.error ?? revoke.error} />
      <p className="muted small">
        {t("users.apiKeys.intro.before")} <code className="mono">/api/v1/stats</code>
        {t("users.apiKeys.intro.after")} {isAdmin ? t("users.apiKeys.intro.admin") : t("users.apiKeys.intro.own")}{" "}
        {t("users.apiKeys.intro.readOnly")}
      </p>
      {token && (
        <div className="info-box">
          <p>
            <b>{t("users.apiKeys.copyNow")}</b> {t("users.apiKeys.copyNowText")}
          </p>
          <code className="mono recovery-code">{token}</code>{" "}
          <button
            className="btn btn-ghost small"
            onClick={() => void navigator.clipboard?.writeText(token).then(() => setCopied(true))}
          >
            {copied ? t("common.copied") : t("common.copy")}
          </button>
          <p className="muted small">{t("users.apiKeys.try")}</p>
          <code className="mono small">{example}</code>
        </div>
      )}
      {adding && (
        <form
          className="form"
          style={{ maxWidth: 520 }}
          onSubmit={(e) => {
            e.preventDefault();
            add.mutate();
          }}
        >
          <label className="field">
            <span>{t("users.keys.name")}</span>
            <input required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <label className="field">
            <span>{t("users.apiKeys.valid")}</span>
            <select value={days} onChange={(e) => setDays(e.target.value)}>
              <option value="7">{t("users.apiKeys.days", { count: 7 })}</option>
              <option value="30">{t("users.apiKeys.days", { count: 30 })}</option>
              <option value="90">{t("users.apiKeys.days", { count: 90 })}</option>
              <option value="365">{t("users.apiKeys.year")}</option>
            </select>
          </label>
          <p className="muted small">{t("users.apiKeys.expires")}</p>
          <div className="row">
            <button className="btn btn-primary" disabled={add.isPending}>
              {t("users.apiKeys.createShort")}
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setAdding(false)}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      )}
      {keys.some((k) => k.warnings.length) && (
        <p className="error-box small">
          {t("users.apiKeys.warning")}
        </p>
      )}
      {keys.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("users.keys.columns.name")}</th>
                <th>{t("users.apiKeys.columns.key")}</th>
                <th>{t("users.apiKeys.columns.created")}</th>
                <th>{t("users.apiKeys.columns.expires")}</th>
                <th>{t("users.keys.columns.lastUsed")}</th>
                <th><span className="sr-only">{t("users.keys.columns.actions")}</span></th>
              </tr>
            </thead>
            <tbody>
              {keys.map((k) => (
                <tr key={k.id}>
                  <td>
                    {k.name}{" "}
                    {k.warnings.map((w) => (
                      <Badge key={w} tone="warn">
                        {warningText(t, w)}
                      </Badge>
                    ))}
                  </td>
                  <td className="mono">{k.prefix}…</td>
                  <td>{formatDate(k.created_at)}</td>
                  <td>{k.expires_at ? formatDate(k.expires_at) : t("format.never")}</td>
                  <td>
                    {k.last_used_at
                      ? k.last_used_ip
                        ? t("users.apiKeys.usedFrom", { when: relative(k.last_used_at), ip: k.last_used_ip })
                        : relative(k.last_used_at)
                      : t("users.keys.notYet")}
                  </td>
                  <td className="right">
                    <button
                      className="btn btn-ghost btn-danger-text"
                      disabled={revoke.isPending}
                      onClick={() => revoke.mutate(k.id)}
                    >
                      {t("users.apiKeys.revoke")}
                    </button>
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
