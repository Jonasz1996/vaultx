// Team of organisatie naar een Authentik-groep schrijven (F1). Toont of de groep bestaat, wie er
// nog bij moet en wie er enkel in Authentik in zit. Iemand eruit halen gebeurt enkel met een vinkje.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { Badge, Card, ErrorBox, Loading } from "./ui";
import { serverText } from "../i18n/server";
import { t } from "../i18n";

interface Person {
  label: string;
  user_id: string | null;
  authentik_pk: number | null;
  username: string | null;
  reason: string | null;
}

interface GroupPlan {
  scope: "organization" | "team";
  name: string;
  exists: boolean;
  parent_name: string | null;
  parent_pk: string | null;
  add: Person[];
  only_in_authentik: Person[];
  in_sync: Person[];
  unmapped: Person[];
  error: string | null;
}

export function AuthentikGroupCard({ orgId, teamId }: { orgId: string; teamId?: string }) {
  const qc = useQueryClient();
  const base = `/api/v1/organizations/${orgId}/authentik-group`;
  const key = ["authentik-group", orgId, teamId ?? ""];
  const [remove, setRemove] = useState<Set<number>>(new Set());
  const plan = useQuery({
    queryKey: key,
    queryFn: () => api.get<GroupPlan>(base, teamId ? { team_id: teamId } : undefined),
  });
  const done = (p: GroupPlan) => {
    qc.setQueryData(key, p);
    setRemove(new Set());
  };
  const create = useMutation({
    mutationFn: () => api.post<GroupPlan>(`${base}/create`, { team_id: teamId ?? null }),
    onSuccess: done,
  });
  const sync = useMutation({
    mutationFn: () => api.post<GroupPlan>(`${base}/sync`, { team_id: teamId ?? null, remove: [...remove] }),
    onSuccess: done,
  });
  const p = plan.data;
  const pending = p ? p.add.length + remove.size : 0;
  return (
    <Card title={t("authentikUi.authentikGroup.groupInAuthentik")}>
      {plan.isLoading && <Loading />}
      <ErrorBox error={plan.error ?? create.error ?? sync.error} />
      {p && p.error && <div className="warn-box small">Authentik: {serverText(p.error)}</div>}
      {p && !p.error && (
        <div className="form">
          <p className="small">
            <span className="mono">{p.name}</span>{" "}
            {p.exists ? <Badge tone="good">{t("authentikUi.authentikGroup.exists")}</Badge> : <Badge tone="warn">{t("authentikUi.authentikGroup.doesnTExistYet")}</Badge>}
          </p>
          <p className="small muted">
            {p.scope === "team"
              ? t("authentikUi.authentikGroup.whoeverIsInThisTeam")
              : t("authentikUi.authentikGroup.whoeverIsAMemberOf")}
          </p>
          {!p.exists && (
            <button className="btn btn-primary" disabled={create.isPending} onClick={() => create.mutate()}>
              {create.isPending
                ? t("authentikUi.authentikGroup.working")
                : p.parent_name && !p.parent_pk
                  ? t("authentikUi.authentikGroup.createGroupWithParentName", { parent_name: p.parent_name })
                  : t("authentikUi.authentikGroup.createGroup")}
            </button>
          )}
          {p.exists && (
            <>
              {p.add.length > 0 && (
                <p className="small">
                  <strong>{t("authentikUi.authentikGroup.toAddInAuthentik")}</strong> {p.add.map((x) => x.username ?? x.label).join(", ")}
                </p>
              )}
              {p.in_sync.length > 0 && (
                <p className="small muted">{t("authentikUi.authentikGroup.alreadyInTheGroup")} {p.in_sync.map((x) => x.username ?? x.label).join(", ")}</p>
              )}
              {p.only_in_authentik.length > 0 && (
                <div className="small">
                  <strong>{t("authentikUi.authentikGroup.onlyInTheGroupIn")}</strong> {t("authentikUi.authentikGroup.notInVaultxTickWho")}
                  {p.only_in_authentik.map((x) => (
                    <label key={x.authentik_pk} className="row">
                      <input
                        type="checkbox"
                        checked={remove.has(x.authentik_pk ?? -1)}
                        onChange={(e) => {
                          const next = new Set(remove);
                          if (x.authentik_pk == null) return;
                          if (e.target.checked) next.add(x.authentik_pk);
                          else next.delete(x.authentik_pk);
                          setRemove(next);
                        }}
                      />
                      <span>{x.label}</span>
                    </label>
                  ))}
                </div>
              )}
              <button
                className="btn btn-primary"
                disabled={pending === 0 || sync.isPending}
                onClick={() => sync.mutate()}
              >
                {sync.isPending ? t("authentikUi.authentikGroup.working") : pending === 0 ? t("authentikUi.authentikGroup.everythingIsFine") : t("authentikUi.authentikGroup.pushPending", { pending })}
              </button>
            </>
          )}
          {p.unmapped.length > 0 && (
            <p className="small muted">
              {t("authentikUi.authentikGroup.notLinked")} {p.unmapped.map((x) => `${x.label} (${x.reason})`).join(", ")}
            </p>
          )}
        </div>
      )}
    </Card>
  );
}
