// Systeemstatus (plugin systeemstatus, backlog 150): de controles van `doctor` en de nodes van de
// cluster in de webinterface, zonder SSH naar een node. Enkel voor instantiebeheerders.

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { useMe, usePluginOn } from "../api/hooks";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { formatDate, relative } from "../format";
import { HubFixDialog } from "./systemHubFix";
import { JobsCard } from "./systemJobs";
import { ReleaseCard, useReleases } from "./systemReleases";
import { UpdatesCard } from "./systemUpdates";
import {
  clockOff,
  clockOffset,
  headline,
  hubHostsFor,
  isHubFinding,
  LEVELS,
  sortFindings,
  summary,
  type HealthReport,
  type HubHost,
  type NodesOverview,
} from "./systemModel";
import { useT } from "../i18n";
import { serverText } from "../i18n/server";

/** De naam van een controle zoals doctor ze schrijft (migraties, klok, ...), in de taal van de gebruiker; een
 *  naam met een koppeling (npm <naam> websockets) blijft zoals hij is. */
function checkName(t: (key: string) => string, check: string): string {
  const key = `systemStatus.checkNames.${check}`;
  const text = t(key);
  return text === key ? check : text;
}

const CHECKS = ["systeem", "controles"];
const NODES = ["systeem", "nodes"];
const HUB = ["systeem", "websockets"];

export function SysteemPage() {
  const t = useT();
  const { data: me } = useMe();
  const qc = useQueryClient();
  const admin = me?.is_admin === true;
  const checks = useQuery({
    queryKey: CHECKS,
    queryFn: () => api.get<HealthReport>("/api/v1/system/checks"),
    enabled: admin,
    staleTime: 30_000,
  });
  const nodes = useQuery({
    queryKey: NODES,
    queryFn: () => api.get<NodesOverview>("/api/v1/system/nodes"),
    enabled: admin,
    staleTime: 30_000,
  });
  const news = useReleases(admin);
  const updatesOn = usePluginOn("updates");
  const busy = checks.isFetching || nodes.isFetching;

  if (me && !admin) {
    return (
      <>
        <PageHeader title={t("systemStatus.systeemPage.systemStatus")} />
        <Empty>{t("systemStatus.systeemPage.onlyInstanceAdministratorsSee")}</Empty>
      </>
    );
  }

  return (
    <>
      <PageHeader
        title={t("systemStatus.systeemPage.systemStatus")}
        subtitle={t("systemStatus.systeemPage.theSameChecksAs")}
        actions={
          <button
            className="btn"
            disabled={busy}
            onClick={() => void qc.invalidateQueries({ queryKey: ["systeem"] })}
          >
            {busy ? t("common.busy") : t("systemStatus.systeemPage.checkAgain")}
          </button>
        }
      />
      <ErrorBox error={checks.error ?? nodes.error} />
      {checks.isLoading && <Loading />}
      {/* Na een update eerst wat er nieuw is (backlog 183); al gezien: onderaan. */}
      {news.data?.unseen && <ReleaseCard overview={news.data} />}
      {admin && updatesOn && <UpdatesCard />}
      {checks.data && <Checks report={checks.data} />}
      {nodes.data && <Nodes overview={nodes.data} />}
      {admin && <JobsCard />}
      {news.data && !news.data.unseen && <ReleaseCard overview={news.data} />}
    </>
  );
}

function Checks({ report }: { report: HealthReport }) {
  const t = useT();
  const findings = sortFindings(report.findings);
  const tone = !report.ready ? "bad" : report.status === "warn" ? "warn" : "good";
  // Backlog 174: bij "npm … websockets" LET OP het herstel in één klik (via NPM beheren).
  const npmOn = usePluginOn("npm");
  const hub = useQuery({
    queryKey: HUB,
    queryFn: () => api.get<HubHost[]>("/api/v1/system/live-sync/npm"),
    enabled: npmOn && findings.some(isHubFinding),
    staleTime: 30_000,
  });
  const [fixing, setFixing] = useState<HubHost | null>(null);
  return (
    <Card
      title={t("systemStatus.checksCard.checks")}
      actions={
        <Badge tone={tone} title={summary(report.counts)}>
          {summary(report.counts)}
        </Badge>
      }
    >
      <p>{headline(report)}</p>
      <p className="muted small">
        {t("systemStatus.checksCard.answerFromNode")}{" "}<b>{report.node}</b>{" "}{t("systemStatus.checksCard.vaultxChecksOfThe", { version: report.version })}
      </p>
      {findings.length === 0 ? (
        <Empty>{t("systemStatus.checksCard.noFindings")}</Empty>
      ) : (
        <table>
          <thead>
            <tr>
              <th>{t("systemStatus.checksCard.result")}</th>
              <th>{t("systemStatus.checksCard.check")}</th>
              <th>{t("systemStatus.checksCard.message")}</th>
            </tr>
          </thead>
          <tbody>
            {findings.map((f, i) => (
              <tr key={`${f.check}-${i}`}>
                <td>
                  <Badge tone={LEVELS[f.level]?.tone ?? "neutral"}>{LEVELS[f.level]?.label ?? f.level}</Badge>
                </td>
                <td>
                  <code>{checkName(t, f.check)}</code>
                </td>
                <td>
                  {serverText(f.message, "systemStatus.checks")}
                  {hubHostsFor(f, hub.data).map((h) => (
                    <div key={h.npm_id} className="row wrap small">
                      {h.blocked.length > 0 ? (
                        <span className="muted">{t("systemStatus.checksCard.vaultxCantFixThis", { join: h.blocked.join(" ") })}</span>
                      ) : (
                        <button
                          className="btn"
                          onClick={() => setFixing(h)}
                          title={
                            h.how === "toggle"
                              ? t("systemStatus.checksCard.switchOnWebsocketsSupport")
                              : t("systemStatus.checksCard.putTheVaultxWebsockets")
                          }
                        >
                          {t("systemStatus.checksCard.fix")}{" "}{h.domains.length > 0 && <span className="muted">({h.domains.join(", ")})</span>}
                        </button>
                      )}
                    </div>
                  ))}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <ErrorBox error={hub.error} />
      {fixing && <HubFixDialog host={fixing} onClose={() => setFixing(null)} />}
    </Card>
  );
}

function Nodes({ overview }: { overview: NodesOverview }) {
  const t = useT();
  const active = overview.nodes.filter((n) => n.active).length;
  return (
    <Card
      title={t("systemStatus.nodes.nodesActive", { active })}
      actions={
        overview.mixed ? (
          <Badge tone="warn">{t("systemStatus.nodes.notAllOnThe")}</Badge>
        ) : active > 0 ? (
          <Badge tone="good">{t("systemStatus.nodes.allOnCommit", { commit_short: overview.nodes.find((n) => n.active)?.commit_short ?? "" })}</Badge>
        ) : null
      }
    >
      <p className="muted small">
        {t("systemStatus.nodes.everyVaultxServiceReports", { round: Math.round(overview.heartbeat_seconds / 60), active_minutes: overview.active_minutes })}{" "}<b>{overview.here.name}</b>{t("systemStatus.nodes.withCommit")}{" "}<code>{overview.here.commit_short}</code>{" "}{t("systemStatus.nodes.onDisk")}
      </p>
      {overview.mixed && (
        <p>
          {t("systemStatus.nodes.applyTheUpdateIn")}{" "}
          <code>cf-vaultx.service</code>{" "}{t("systemStatus.nodes.onTheNodeThat")}
        </p>
      )}
      {overview.nodes.some((n) => clockOff(n, overview.clock_warn_ms)) && (
        <p>
          {t("systemStatus.nodes.theClockOfA", { clock_warn_ms: overview.clock_warn_ms / 1000 })}<code>chronyc tracking</code>{t("systemStatus.nodes.otherwiseWith")}{" "}<code>timedatectl set-ntp true</code>.
        </p>
      )}
      {overview.nodes.length === 0 ? (
        <Empty>{t("systemStatus.nodes.noNodeHasReported")}</Empty>
      ) : (
        <table>
          <thead>
            <tr>
              <th>{t("systemStatus.nodes.node")}</th>
              <th>{t("systemStatus.nodes.commit")}</th>
              <th>{t("systemStatus.nodes.version")}</th>
              <th>{t("systemStatus.nodes.started")}</th>
              <th>{t("systemStatus.nodes.lastReport")}</th>
              <th title={t("systemStatus.nodes.differenceWithTheDatabase")}>{t("systemStatus.nodes.clock")}</th>
              <th>{t("systemStatus.nodes.status")}</th>
            </tr>
          </thead>
          <tbody>
            {overview.nodes.map((n) => (
              <tr key={n.name}>
                <td>
                  {n.name}
                  {n.name === overview.here.name && <span className="muted small">{" "}{t("systemStatus.nodes.thisOne")}</span>}
                </td>
                <td>
                  <code title={n.commit ?? undefined}>{n.commit_short}</code>
                  {n.odd_commit && (
                    <>
                      {" "}
                      <Badge tone="warn">{t("systemStatus.nodes.otherCommit")}</Badge>
                    </>
                  )}
                </td>
                <td>{n.version}</td>
                <td>{formatDate(n.started_at)}</td>
                <td title={formatDate(n.last_seen_at)}>{relative(n.last_seen_at)}</td>
                <td>
                  {clockOffset(n.clock_offset_ms)}
                  {clockOff(n, overview.clock_warn_ms) && (
                    <>
                      {" "}
                      <Badge tone="warn">{t("systemStatus.nodes.clockIsOff")}</Badge>
                    </>
                  )}
                </td>
                <td>{n.active ? <Badge tone="good">{t("common.active")}</Badge> : <Badge>{t("systemStatus.nodes.noLongerReports")}</Badge>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}
