// F4: toegang aanvragen (gebruiker) en goedkeuren, weigeren of intrekken (beheerder).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { formatDate } from "../format";
import { Badge, Card, Empty, ErrorBox } from "./ui";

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

const STATUS: Record<AccessRequest["status"], { label: string; tone: "good" | "neutral" | "warn" | "bad" }> = {
  pending: { label: "wacht op beslissing", tone: "warn" },
  approved: { label: "goedgekeurd", tone: "good" },
  ending: { label: "wordt afgesloten", tone: "neutral" },
  denied: { label: "geweigerd", tone: "bad" },
  expired: { label: "afgelopen", tone: "neutral" },
  revoked: { label: "ingetrokken", tone: "neutral" },
};

export function RequestAccess({ apps }: { apps: Requestable[] }) {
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
    <Card title="Andere apps">
      <p className="small muted">Authentik laat je hier (nog) niet binnen. Vraag toegang; een beheerder beslist.</p>
      <ErrorBox error={ask.error} />
      <ul className="plain-list">
        {apps.map((a) => (
          <li key={a.application_id}>
            <div className="row wrap">
              <strong>{a.name}</strong>
              <span className="small muted">{a.organization_name}</span>
              {a.pending ? (
                <Badge tone="warn">aangevraagd</Badge>
              ) : open === a.application_id ? (
                <>
                  <input
                    placeholder="Waarom? (optioneel)"
                    value={reason}
                    maxLength={500}
                    onChange={(e) => setReason(e.target.value)}
                  />
                  <button className="btn small" disabled={ask.isPending} onClick={() => ask.mutate(a.application_id)}>
                    Versturen
                  </button>
                  <button className="btn btn-ghost small" onClick={() => setOpen(null)}>
                    Annuleren
                  </button>
                </>
              ) : (
                <button className="btn btn-ghost small" onClick={() => setOpen(a.application_id)}>
                  Toegang aanvragen
                </button>
              )}
            </div>
          </li>
        ))}
      </ul>
      {recent.length > 0 && (
        <>
          <h3>Mijn aanvragen</h3>
          <ul className="plain-list small">
            {recent.map((r) => (
              <li key={r.id}>
                {r.application_name} <Badge tone={STATUS[r.status].tone}>{STATUS[r.status].label}</Badge>
                {r.status === "approved" && r.expires_at && <> tot {formatDate(r.expires_at)}</>}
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
        <strong>{r.user_label}</strong> wil in <strong>{r.application_name}</strong>
        <span className="small muted">{formatDate(r.created_at)}</span>
      </div>
      {r.reason && <div className="small">“{r.reason}”</div>}
      <div className="row wrap">
        <select value={group} onChange={(e) => setGroup(e.target.value)} aria-label="Groep">
          {groups.length === 0 && <option value="">geen groep aan de app gebonden</option>}
          {groups.map((g) => (
            <option key={g} value={g}>
              in groep {g}
            </option>
          ))}
        </select>
        <select value={days} onChange={(e) => setDays(e.target.value)} aria-label="Hoe lang">
          <option value="">zonder einddatum</option>
          <option value="1">1 dag</option>
          <option value="7">7 dagen</option>
          <option value="30">30 dagen</option>
          <option value="90">90 dagen</option>
        </select>
        <button className="btn small" disabled={!group || decide.isPending} onClick={() => decide.mutate(true)}>
          Goedkeuren
        </button>
        <button className="btn btn-ghost small" disabled={decide.isPending} onClick={() => decide.mutate(false)}>
          Weigeren
        </button>
      </div>
      <ErrorBox error={decide.error} />
    </li>
  );
}

export function AccessRequestsCard({ orgId }: { orgId: string }) {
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
  return (
    <Card id="aanvragen" title={`Toegangsaanvragen (${String(pending.length)})`}>
      <ErrorBox error={q.error ?? revoke.error} />
      {d?.error && <p className="warn-box small">Authentik niet gelezen: {d.error}</p>}
      {pending.length === 0 ? (
        <Empty>Geen aanvragen die wachten.</Empty>
      ) : (
        <ul className="plain-list">
          {pending.map((r) => (
            <Decide key={r.id} r={r} groups={d?.groups[r.application_id] ?? []} url={url} />
          ))}
        </ul>
      )}
      {active.length > 0 && (
        <>
          <h3>Toegang via een aanvraag</h3>
          <ul className="plain-list small">
            {active.map((r) => (
              <li key={r.id} className="row wrap">
                <span>
                  {r.user_label} in {r.group_name} voor {r.application_name}
                  {r.expires_at ? `, tot ${formatDate(r.expires_at)}` : ", zonder einddatum"}
                </span>
                {r.message && <span className="muted">{r.message}</span>}
                <button className="btn btn-ghost small" disabled={revoke.isPending} onClick={() => revoke.mutate(r.id)}>
                  Intrekken
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
    </Card>
  );
}
