// F4: toegang aanvragen (gebruiker) en goedkeuren, weigeren of intrekken (beheerder). Teksten in de
// namespace apps; de pagina Toegang laadt die niet zelf, dus laadt dit onderdeel ze (useNamespaces).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { formatDate } from "../format";
import { useNamespaces, useT } from "../i18n";
import { Badge, Card, Empty, ErrorBox, Loading } from "./ui";

export interface AccessRequest {
  id: string;
  organization_id: string;
  application_id: string;
  application_name: string;
  user_label: string;
  reason: string | null;
  status: "pending" | "approved" | "denied" | "expired" | "revoked" | "ending";
  group_name: string | null;
  expires_at: string | null;
  decided_by: string | null;
  decided_at: string | null;
  ended_at: string | null;
  message: string | null;
  created_at: string;
}

export interface Requestable {
  application_id: string;
  organization_name: string;
  name: string;
  pending: boolean;
}

const TONES: Record<AccessRequest["status"], "good" | "neutral" | "warn" | "bad"> = {
  pending: "warn",
  approved: "good",
  ending: "neutral",
  denied: "bad",
  expired: "neutral",
  revoked: "neutral",
};

function statusLabel(t: ReturnType<typeof useT>, status: AccessRequest["status"]): string {
  return t(`apps.requests.status.${status}`);
}

export function RequestAccess({ apps }: { apps: Requestable[] }) {
  const t = useT();
  const qc = useQueryClient();
  const [open, setOpen] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const mine = useQuery({
    queryKey: ["my-access-requests"],
    queryFn: () => api.get<AccessRequest[]>("/api/v1/me/access-requests"),
  });
  const ask = useMutation({
    mutationFn: (application_id: string) => api.post("/api/v1/me/access-requests", { application_id, reason }),
    onSuccess: () => {
      setOpen(null);
      setReason("");
      void qc.invalidateQueries({ queryKey: ["my-apps"] });
      void qc.invalidateQueries({ queryKey: ["my-access-requests"] });
    },
  });
  const recent = (mine.data ?? []).filter((r) => r.status !== "pending").slice(0, 10);
  if (apps.length === 0 && recent.length === 0) return null;
  return (
    <Card title={t("apps.requests.otherApps")}>
      <p className="small muted">{t("apps.requests.otherIntro")}</p>
      <ErrorBox error={ask.error} />
      <ul className="plain-list">
        {apps.map((a) => (
          <li key={a.application_id}>
            <div className="row wrap">
              <strong>{a.name}</strong>
              <span className="small muted">{a.organization_name}</span>
              {a.pending ? (
                <Badge tone="warn">{t("apps.requests.requested")}</Badge>
              ) : open === a.application_id ? (
                <>
                  <input
                    placeholder={t("apps.requests.reasonPlaceholder")}
                    value={reason}
                    maxLength={500}
                    onChange={(e) => setReason(e.target.value)}
                  />
                  <button className="btn small" disabled={ask.isPending} onClick={() => ask.mutate(a.application_id)}>
                    {t("apps.requests.send")}
                  </button>
                  <button className="btn btn-ghost small" onClick={() => setOpen(null)}>
                    {t("common.cancel")}
                  </button>
                </>
              ) : (
                <button className="btn btn-ghost small" onClick={() => setOpen(a.application_id)}>
                  {t("apps.requests.request")}
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {recent.length > 0 && (
        <>
          <h3>{t("apps.requests.mine")}</h3>
          <ul className="plain-list small">
            {recent.map((r) => (
              <li key={r.id}>
                {r.application_name} <Badge tone={TONES[r.status]}>{statusLabel(t, r.status)}</Badge>
                {r.status === "approved" && r.expires_at && (
                  <> {t("apps.requests.until", { date: formatDate(r.expires_at) })}</>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}

interface OrgRequests {
  requests: AccessRequest[];
  groups: Record<string, string[]>;
  error: string | null;
}

function Decide({ r, groups, url }: { r: AccessRequest; groups: string[]; url: string }) {
  const t = useT();
  const qc = useQueryClient();
  const [group, setGroup] = useState(groups[0] ?? "");
  const [days, setDays] = useState("");
  const decide = useMutation({
    mutationFn: (approve: boolean) =>
      api.post(`${url}/${r.id}/decide`, { approve, group: group || null, days: days ? Number(days) : null }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["access-requests", url] }),
  });
  return (
    <li>
      <div className="row wrap">
        <strong>{r.user_label}</strong> {t("apps.requests.wantsIn")} <strong>{r.application_name}</strong>
        <span className="small muted">{formatDate(r.created_at)}</span>
      </div>
      {r.reason && <div className="small">“{r.reason}”</div>}
      <div className="row wrap">
        <select value={group} onChange={(e) => setGroup(e.target.value)} aria-label={t("apps.requests.group")}>
          {groups.length === 0 && <option value="">{t("apps.requests.noGroup")}</option>}
          {groups.map((g) => (
            <option key={g} value={g}>
              {t("apps.requests.inGroup", { group: g })}
            </option>
          ))}
        </select>
        <select value={days} onChange={(e) => setDays(e.target.value)} aria-label={t("apps.requests.duration")}>
          <option value="">{t("apps.requests.noEnd")}</option>
          {[1, 7, 30, 90].map((n) => (
            <option key={n} value={String(n)}>
              {t("apps.requests.days", { count: n })}
            </option>
          ))}
        </select>
        <button className="btn small" disabled={!group || decide.isPending} onClick={() => decide.mutate(true)}>
          {t("apps.requests.approve")}
        </button>
        <button className="btn btn-ghost small" disabled={decide.isPending} onClick={() => decide.mutate(false)}>
          {t("apps.requests.deny")}
        </button>
      </div>
      <ErrorBox error={decide.error} />
    </li>
  );
}

export function AccessRequestsCard({ orgId }: { orgId: string }) {
  const ready = useNamespaces("apps");
  const t = useT();
  const url = `/api/v1/organizations/${orgId}/access-requests`;
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["access-requests", url], queryFn: () => api.get<OrgRequests>(url) });
  const revoke = useMutation({
    mutationFn: (id: string) => api.post(`${url}/${id}/revoke`, {}),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["access-requests", url] }),
  });
  const d = q.data;
  const pending = d?.requests.filter((r) => r.status === "pending") ?? [];
  const active = d?.requests.filter((r) => r.status === "approved") ?? [];
  if (!ready) return <Loading />;
  return (
    <Card id="aanvragen" title={t("apps.requests.title", { count: pending.length })}>
      <ErrorBox error={q.error ?? revoke.error} />
      {d?.error && <p className="warn-box small">{t("apps.requests.authentikError", { error: d.error })}</p>}
      {pending.length === 0 ? (
        <Empty>{t("apps.requests.nonePending")}</Empty>
      ) : (
        <ul className="plain-list">
          {pending.map((r) => (
            <Decide key={r.id} r={r} groups={d?.groups[r.application_id] ?? []} url={url} />
          ))}
        </ul>
      )}
      {active.length > 0 && (
        <>
          <h3>{t("apps.requests.viaRequest")}</h3>
          <ul className="plain-list small">
            {active.map((r) => {
              const vars = { user: r.user_label, group: r.group_name ?? "", app: r.application_name };
              return (
                <li key={r.id} className="row wrap">
                  <span>
                    {r.expires_at
                      ? t("apps.requests.grantedUntil", { ...vars, date: formatDate(r.expires_at) })
                      : t("apps.requests.grantedNoEnd", vars)}
                  </span>
                  {r.message && <span className="muted">{r.message}</span>}
                  <button
                    className="btn btn-ghost small"
                    disabled={revoke.isPending}
                    onClick={() => revoke.mutate(r.id)}
                  >
                    {t("apps.requests.revoke")}
                  </button>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </Card>
  );
}
