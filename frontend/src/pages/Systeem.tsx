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

const CHECKS = ["systeem", "controles"];
const NODES = ["systeem", "nodes"];
const HUB = ["systeem", "websockets"];

export function SysteemPage() {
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
        <PageHeader title="Systeemstatus" />
        <Empty>Enkel instantiebeheerders zien de systeemstatus.</Empty>
      </>
    );
  }

  return (
    <>
      <PageHeader
        title="Systeemstatus"
        subtitle="Dezelfde controles als vx doctor op een node, en welke node welke versie draait."
        actions={
          <button
            className="btn"
            disabled={busy}
            onClick={() => void qc.invalidateQueries({ queryKey: ["systeem"] })}
          >
            {busy ? "Bezig…" : "Opnieuw controleren"}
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
      title="Controles"
      actions={
        <Badge tone={tone} title={summary(report.counts)}>
          {summary(report.counts)}
        </Badge>
      }
    >
      <p>{headline(report)}</p>
      <p className="muted small">
        Antwoord van node <b>{report.node}</b> (VaultX {report.version}). Controles van de code op schijf, zoals
        migraties, gelden voor die node; achter het VIP is dat de actieve.
      </p>
      {findings.length === 0 ? (
        <Empty>Geen meldingen.</Empty>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Uitslag</th>
              <th>Controle</th>
              <th>Melding</th>
            </tr>
          </thead>
          <tbody>
            {findings.map((f, i) => (
              <tr key={`${f.check}-${i}`}>
                <td>
                  <Badge tone={LEVELS[f.level]?.tone ?? "neutral"}>{LEVELS[f.level]?.label ?? f.level}</Badge>
                </td>
                <td>
                  <code>{f.check}</code>
                </td>
                <td>
                  {f.message}
                  {hubHostsFor(f, hub.data).map((h) => (
                    <div key={h.npm_id} className="row wrap small">
                      {h.blocked.length > 0 ? (
                        <span className="muted">VaultX kan dit niet zelf herstellen: {h.blocked.join(" ")}</span>
                      ) : (
                        <button
                          className="btn"
                          onClick={() => setFixing(h)}
                          title={
                            h.how === "toggle"
                              ? "Websockets Support aanzetten bij deze host in NPM"
                              : "Het blok vaultx:websockets in Advanced van deze host zetten"
                          }
                        >
                          Herstellen… {h.domains.length > 0 && <span className="muted">({h.domains.join(", ")})</span>}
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
  const active = overview.nodes.filter((n) => n.active).length;
  return (
    <Card
      title={`Nodes (${active} actief)`}
      actions={
        overview.mixed ? (
          <Badge tone="warn">niet allemaal dezelfde commit</Badge>
        ) : active > 0 ? (
          <Badge tone="good">allemaal commit {overview.nodes.find((n) => n.active)?.commit_short}</Badge>
        ) : null
      }
    >
      <p className="muted small">
        Elke VaultX-service meldt zich bij het opstarten en daarna om de {Math.round(overview.heartbeat_seconds / 60)}{" "}
        minuten. Een node die zich {overview.active_minutes} minuten niet meldde, telt niet meer mee. Deze pagina komt
        van <b>{overview.here.name}</b>, met commit <code>{overview.here.commit_short}</code> op schijf.
      </p>
      {overview.mixed && (
        <p>
          Pas de update in ClusterForge toe op elke node (Wijzigen &gt; Toepassen), of herstart{" "}
          <code>cf-vaultx.service</code> op de node die achterloopt.
        </p>
      )}
      {overview.nodes.some((n) => clockOff(n, overview.clock_warn_ms)) && (
        <p>
          De klok van een node wijkt {overview.clock_warn_ms / 1000} seconden of meer af van die van de database. Vanaf
          30 seconden mislukken daar codes van tweestapsverificatie. Zet tijdsynchronisatie aan: in een LXC-container op
          de Proxmox-host (<code>chronyc tracking</code>), anders met <code>timedatectl set-ntp true</code>.
        </p>
      )}
      {overview.nodes.length === 0 ? (
        <Empty>Nog geen enkele node gemeld. Dat gebeurt bij het opstarten van de service.</Empty>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Node</th>
              <th>Commit</th>
              <th>Versie</th>
              <th>Gestart</th>
              <th>Laatst gemeld</th>
              <th title="Verschil met de klok van de database bij de laatste melding (+ = voor)">Klok</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {overview.nodes.map((n) => (
              <tr key={n.name}>
                <td>
                  {n.name}
                  {n.name === overview.here.name && <span className="muted small"> (deze)</span>}
                </td>
                <td>
                  <code title={n.commit ?? undefined}>{n.commit_short}</code>
                  {n.odd_commit && (
                    <>
                      {" "}
                      <Badge tone="warn">andere commit</Badge>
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
                      <Badge tone="warn">klok wijkt af</Badge>
                    </>
                  )}
                </td>
                <td>{n.active ? <Badge tone="good">actief</Badge> : <Badge>meldt zich niet meer</Badge>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Card>
  );
}
