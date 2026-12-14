// Is er een nieuwere VaultX? (plugin updates, backlog 184, standaard uit): op Systeemstatus de
// commit op GitHub, de PR's die er bij komen met wat je bij de update moet doen, en de commit om in
// ClusterForge te zetten. GitHub niet bereikbaar = "niet nagekeken", nooit een fout.
// Backlog 270: daaronder welke versie van Authentik en Nginx Proxy Manager draait, en of er een nieuwere is.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { Badge, Card, ErrorBox, Loading } from "../components/ui";
import { formatDate, relative } from "../format";
import { useCopy } from "../vault/clipboard";
import { countsText, type ReleaseItem, type ReleaseOverview } from "./releaseModel";
import { ReleaseItemRow } from "./systemReleases";
import { useT } from "../i18n";

export interface UpdatesOverview {
  repo: string;
  branch: string;
  checked_at: string;
  running: { commit: string | null; commit_short: string | null; version: string };
  latest: { commit: string; commit_short: string; date: string | null; url: string } | null;
  status: "nieuwer" | "actueel" | "onbekend";
  message: string | null;
  items: ReleaseItem[];
  counts: ReleaseOverview["counts"];
  cached: boolean;
}

export interface ComponentVersion {
  key: string;
  name: string;
  connection: string | null;
  running: string | null;
  latest: string | null;
  status: "nieuwer" | "actueel" | "onbekend" | "niet ingesteld";
  source: "authentik" | "github" | null;
  message: string | null;
  url: string | null;
}

export interface ComponentVersions {
  checked_at: string;
  components: ComponentVersion[];
  how: string;
  cached: boolean;
}

const UPDATES = ["systeem", "updates"];
const COMPONENTS = ["systeem", "updates", "onderdelen"];
const COMPONENTS_URL = "/api/v1/system/updates/components";

const STATUS_TONE = { nieuwer: "info", actueel: "good" } as const;

export function ComponentVersionsTable({ data }: { data: ComponentVersions }) {
  const t = useT();
  return (
    <>
      <h3>{t("systemStatus.componentVersionsTable.authentikAndNginxProxy")}</h3>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{t("systemStatus.componentVersionsTable.component")}</th>
              <th>{t("systemStatus.componentVersionsTable.running")}</th>
              <th>{t("systemStatus.componentVersionsTable.newest")}</th>
              <th>{t("systemStatus.componentVersionsTable.state")}</th>
            </tr>
          </thead>
          <tbody>
            {data.components.map((c) => (
              <tr key={c.key}>
                <td>
                  {c.name}
                  {c.connection && <span className="muted"> ({c.connection})</span>}
                </td>
                <td className="mono">{c.running ?? "—"}</td>
                <td>
                  <span className="mono">{c.latest ?? "—"}</span>
                  {c.source && (
                    <span className="muted small"> · {c.source === "authentik" ? t("systemStatus.componentVersionsTable.accordingToAuthentik") : "GitHub"}</span>
                  )}
                </td>
                <td>
                  {c.status in STATUS_TONE ? (
                    <Badge tone={STATUS_TONE[c.status as keyof typeof STATUS_TONE]}>{c.status}</Badge>
                  ) : (
                    <Badge>{c.status}</Badge>
                  )}
                  {c.url && (
                    <>
                      {" "}
                      <a href={c.url} target="_blank" rel="noopener noreferrer">
                        {t("systemStatus.componentVersionsTable.releaseNotes")}
                      </a>
                    </>
                  )}
                  {c.message && <div className="muted small">{c.message}</div>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="small muted">{data.how}</p>
    </>
  );
}

export function UpdatesCard() {
  const t = useT();
  const qc = useQueryClient();
  const { copied, copy } = useCopy();
  const q = useQuery({
    queryKey: UPDATES,
    queryFn: () => api.get<UpdatesOverview>("/api/v1/system/updates"),
    staleTime: 5 * 60_000,
  });
  const parts = useQuery({
    queryKey: COMPONENTS,
    queryFn: () => api.get<ComponentVersions>(COMPONENTS_URL),
    staleTime: 5 * 60_000,
  });
  const again = useMutation({
    mutationFn: () =>
      Promise.all([
        api.get<UpdatesOverview>("/api/v1/system/updates", { vernieuwen: "true" }),
        api.get<ComponentVersions>(COMPONENTS_URL, { vernieuwen: "true" }),
      ]),
    onSuccess: ([d, c]) => {
      qc.setQueryData(UPDATES, d);
      qc.setQueryData(COMPONENTS, c);
    },
  });
  const o = q.data;
  const latest = o?.status === "nieuwer" ? o.latest : null;
  return (
    <Card
      title={t("systemStatus.updatesCard.newerVersion")}
      actions={
        <button
          className="btn"
          disabled={q.isFetching || parts.isFetching || again.isPending}
          onClick={() => again.mutate()}
        >
          {again.isPending ? t("common.busy") : t("systemStatus.updatesCard.lookAgain")}
        </button>
      }
    >
      <ErrorBox error={q.error ?? parts.error ?? again.error} />
      {q.isLoading && <Loading />}
      {o && latest && (
        <>
          <p>
            <Badge tone="info">{t("systemStatus.updatesCard.newer")}</Badge>{" "}{t("systemStatus.updatesCard.thereIsANewer")}{" "}
            <a href={latest.url} target="_blank" rel="noopener noreferrer">
              {latest.commit_short}
            </a>
            {latest.date && <>{" "}{t("systemStatus.updatesCard.of", { date: formatDate(latest.date) })}</>}{t("systemStatus.updatesCard.withIt", { countsText: countsText(o.counts) })}
          </p>
          <p className="small">
            {t("systemStatus.updatesCard.updateClusterforgeCluster")}{" "}<em>{t("systemStatus.updatesCard.change")}</em> &gt; <em>{t("systemStatus.updatesCard.vaultxVersion")}</em>:{" "}
            <code>{latest.commit}</code>{" "}
            <button
              className="btn btn-ghost"
              onClick={() => void copy("commit", latest.commit)}
              aria-label={copied === "commit" ? t("common.copied") : t("systemStatus.updatesCard.copyCommit")}
            >
              {copied === "commit" ? t("common.copied") : t("common.copy")}
            </button>
          </p>
          <ul className="release-list">
            {o.items.map((i) => (
              <ReleaseItemRow key={i.pr} item={i} />
            ))}
          </ul>
        </>
      )}
      {o && o.status === "actueel" && (
        <p>
          <Badge tone="good">{t("systemStatus.updatesCard.upToDate")}</Badge>{" "}{t("systemStatus.updatesCard.youRunTheNewest")}{" "}<code>{o.branch}</code>
          {o.running.commit_short && (
            <>
              {" "}{t("systemStatus.updatesCard.commit")}{" "}<code>{o.running.commit_short}</code>)
            </>
          )}
          .{o.message && <span className="muted"> {o.message}</span>}
        </p>
      )}
      {o && o.status === "onbekend" && (
        <p className="muted">
          {t("systemStatus.updatesCard.notChecked")}{" "}{o.message ?? t("systemStatus.updatesCard.githubDidntAnswer")}{" "}{t("systemStatus.updatesCard.nothingIsWrongWith")}
        </p>
      )}
      {o && (
        <p className="small muted">
          {t("systemStatus.updatesCard.checkedOnGithubRemembered", { date: relative(o.checked_at), repo: o.repo, branch: o.branch, version: o.running.version })}
          {o.running.commit_short && <>{t("systemStatus.updatesCard.commit2", { commit_short: o.running.commit_short })}</>}.
        </p>
      )}
      {parts.data && <ComponentVersionsTable data={parts.data} />}
    </Card>
  );
}
