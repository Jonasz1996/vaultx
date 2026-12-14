import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { api } from "../api/client";
import { useMe } from "../api/hooks";
import type { AuditPage, AuditVerify, Organization, Page } from "../api/types";
import { AuditTable } from "../components/AuditTable";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { useT } from "../i18n";

const LIMIT = 50;

interface Retention {
  days: number;
  checkpoints: { chain: string; last_id: number; pruned_count: number; pruned_before: string; updated_at: string }[];
}

/** URL van de CSV-export met dezelfde filters als de lijst. */
export function exportUrl(filters: { organization_id: string; instance_only: boolean; action: string; outcome: string }) {
  const q = new URLSearchParams();
  if (filters.organization_id) q.set("organization_id", filters.organization_id);
  if (filters.instance_only) q.set("instance_only", "true");
  if (filters.action) q.set("action", filters.action);
  if (filters.outcome) q.set("outcome", filters.outcome);
  const qs = q.toString();
  return `/api/v1/audit/export.csv${qs ? `?${qs}` : ""}`;
}

export function AuditPageView() {
  const t = useT();
  const { data: me } = useMe();
  const [params, setParams] = useSearchParams();
  const filters = {
    organization_id: params.get("organization_id") ?? "",
    instance_only: params.get("instance_only") === "true",
    action: params.get("action") ?? "",
    outcome: params.get("outcome") ?? "",
  };
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    setParams(next, { replace: true });
  };
  const orgs = useQuery({
    queryKey: ["orgs"],
    queryFn: () => api.get<Page<Organization>>("/api/v1/organizations", { limit: 200 }),
  });
  const feed = useInfiniteQuery({
    queryKey: ["audit", "feed", filters],
    initialPageParam: undefined as number | undefined,
    queryFn: ({ pageParam }) =>
      api.get<AuditPage>("/api/v1/audit", {
        limit: LIMIT,
        before_id: pageParam,
        organization_id: filters.organization_id || undefined,
        instance_only: filters.instance_only || undefined,
        action: filters.action || undefined,
        outcome: filters.outcome || undefined,
      }),
    getNextPageParam: (last) => last.next_before_id ?? undefined,
  });
  const verify = useMutation({
    mutationFn: () =>
      api.get<AuditVerify>("/api/v1/audit/verify", { organization_id: filters.organization_id || undefined }),
  });
  const retention = useQuery({
    queryKey: ["audit", "retention"],
    queryFn: () => api.get<Retention>("/api/v1/audit/retention"),
    enabled: !!me?.is_admin,
  });
  const items = feed.data?.pages.flatMap((p) => p.items) ?? [];
  const pruned = retention.data?.checkpoints.reduce((n, c) => n + c.pruned_count, 0) ?? 0;
  const canVerify = me?.is_admin || !!filters.organization_id;

  return (
    <>
      <PageHeader title={t("nav.audit")} subtitle={t("audit.page.subtitle")} />
      <Card
        actions={
          <div className="row wrap">
            <select
              aria-label={t("audit.page.chain")}
              value={filters.instance_only ? "__instance" : filters.organization_id}
              onChange={(e) => {
                const v = e.target.value;
                const next = new URLSearchParams(params);
                next.delete("organization_id");
                next.delete("instance_only");
                if (v === "__instance") next.set("instance_only", "true");
                else if (v) next.set("organization_id", v);
                setParams(next, { replace: true });
                verify.reset();
              }}
            >
              <option value="">{t("audit.page.allChains")}</option>
              {me?.is_admin && <option value="__instance">{t("audit.page.instanceChain")}</option>}
              {orgs.data?.items.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </select>
            <input
              aria-label={t("audit.page.actionPrefix")}
              placeholder={t("audit.page.actionPlaceholder")}
              value={filters.action}
              onChange={(e) => set("action", e.target.value)}
            />
            <select aria-label={t("audit.page.outcome")} value={filters.outcome} onChange={(e) => set("outcome", e.target.value)}>
              <option value="">{t("audit.page.allOutcomes")}</option>
              <option value="success">{t("audit.page.success")}</option>
              <option value="failure">{t("audit.page.failure")}</option>
              <option value="denied">{t("audit.page.denied")}</option>
            </select>
            {canVerify && (
              <button className="btn" onClick={() => verify.mutate()} disabled={verify.isPending}>
                {t("audit.page.verify")}
              </button>
            )}
            <a className="btn" href={exportUrl(filters)} download>
              {t("audit.page.export")}
            </a>
          </div>
        }
      >
        {verify.data && (
          <div className={verify.data.valid ? "info-box" : "error-box"}>
            {verify.data.valid ? (
              <>
                <Badge tone="good">{t("audit.page.intact")}</Badge>{" "}
                {t(verify.data.organization_id ? "audit.page.checkedOrg" : "audit.page.checkedInstance", {
                  count: verify.data.entries_checked,
                })}
              </>
            ) : (
              <>
                <Badge tone="bad">{t("audit.page.broken")}</Badge>{" "}
                {t("audit.page.brokenAt", { id: verify.data.broken_at_id ?? "?", reason: verify.data.reason ?? "" })}
              </>
            )}
          </div>
        )}
        {retention.data && (
          <p className="muted small">
            {retention.data.days ? t("audit.page.retentionDays", { count: retention.data.days }) : t("audit.page.retentionAll")}
            {pruned > 0 && `. ${t("audit.page.pruned", { count: pruned })}`}
          </p>
        )}
        <ErrorBox error={feed.error ?? verify.error} />
        {feed.isLoading ? (
          <Loading />
        ) : items.length === 0 ? (
          <Empty>{t("audit.page.empty")}</Empty>
        ) : (
          <AuditTable items={items} />
        )}
        {feed.hasNextPage && (
          <div className="pager">
            <button className="btn" onClick={() => void feed.fetchNextPage()} disabled={feed.isFetchingNextPage}>
              {t("audit.page.more")}
            </button>
          </div>
        )}
      </Card>
    </>
  );
}
