// Systeemstatus > Achtergrondtaken (backlog 279): per taak (NPM-sync, RSS-feeds, linkcontrole, ntfy, ...) en per
// node de laatste ronde: wanneer, hoe lang en of ze lukte. Dezelfde stand als `doctor` (controle
// achtergrondtaken). Enkel voor instantiebeheerders.
import { useQuery } from "@tanstack/react-query";
import { api } from "../api/client";
import { Badge, Card, ErrorBox, Loading } from "../components/ui";
import { t, useLocale, useT } from "../i18n";

export type JobState = "ok" | "waiting" | "late" | "failing" | "off";

export interface JobRun {
  node: string;
  active_node: boolean;
  started_at: string;
  finished_at: string;
  duration_ms: number;
  ok: boolean;
  error: string | null;
  runs: number;
  failures: number;
  last_ok_at: string | null;
  stuck: boolean;
}

export interface Job {
  key: string;
  label: string;
  plugin: string | null;
  plugin_on: boolean;
  period_seconds: number | null;
  state: JobState;
  runs: JobRun[];
}

export interface JobsOverview {
  here: string;
  table: boolean;
  stale_rounds: number;
  grace_minutes: number;
  failures_warn: number;
  jobs: Job[];
}

const RANK: Record<JobState, number> = { failing: 0, late: 1, ok: 3, waiting: 4, off: 5 };
const TONE: Record<JobState, "good" | "warn" | "bad" | "neutral"> = {
  ok: "good",
  waiting: "neutral",
  late: "warn",
  failing: "bad",
  off: "neutral",
};

/** Wat aandacht vraagt bovenaan: mislukt, te laat, vast op een node; wat uit staat onderaan. */
export function sortJobs(jobs: Job[]): Job[] {
  const rank = (j: Job) => (j.state === "ok" && j.runs.some((r) => r.stuck) ? 2 : RANK[j.state]);
  return jobs.map((j, i) => ({ j, i })).sort((a, b) => rank(a.j) - rank(b.j) || a.i - b.i).map(({ j }) => j);
}

/** 840 ms, 2,4 s, 3 min 5 s (in de taal van de gebruiker). */
export function formatDuration(ms: number, lang: string): string {
  if (ms < 1000) return t("systemStatus.formatDuration.ms", { max: Math.max(0, Math.round(ms)) });
  if (ms < 60_000) return `${(ms / 1000).toLocaleString(lang, { maximumFractionDigits: 1 })} s`;
  const s = Math.round(ms / 1000);
  return t("systemStatus.formatDuration.minS", { floor: Math.floor(s / 60), s: s % 60 });
}

export function JobsCard() {
  const t = useT();
  const q = useQuery({
    queryKey: ["systeem", "achtergrondtaken"],
    queryFn: () => api.get<JobsOverview>("/api/v1/system/jobs"),
    staleTime: 30_000,
  });
  return (
    <Card id="achtergrondtaken" title={t("system.jobs.title")}>
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error} />
      {q.data && <JobsBody d={q.data} />}
    </Card>
  );
}

function JobsBody({ d }: { d: JobsOverview }) {
  const t = useT();
  if (!d.table) return <p className="small">{t("system.jobs.noTable")}</p>;
  return (
    <>
      <p className="muted small">
        {t("system.jobs.intro", { rounds: d.stale_rounds, grace: d.grace_minutes, failures: d.failures_warn })}
      </p>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>{t("system.jobs.job")}</th>
              <th>{t("system.jobs.state")}</th>
              <th>{t("system.jobs.node")}</th>
              <th>{t("system.jobs.last")}</th>
              <th>{t("system.jobs.duration")}</th>
              <th>{t("system.jobs.result")}</th>
            </tr>
          </thead>
          <tbody>
            {sortJobs(d.jobs).map((j) => (
              <JobRows key={j.key} job={j} here={d.here} />
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

/** De naam van de taak in de taal van de gebruiker; een taak die de vertaling nog niet kent, krijgt de naam
 * die de server meegeeft. */
export function jobName(job: Pick<Job, "key" | "label">, t: (key: string) => string): string {
  const key = `system.jobs.names.${job.key}`;
  const name = t(key);
  return name === key ? job.label : name;
}

function every(seconds: number, t: ReturnType<typeof useT>): string {
  if (seconds >= 3600 && seconds % 3600 === 0) return t("system.jobs.everyHours", { count: seconds / 3600 });
  if (seconds >= 60 && seconds % 60 === 0) return t("system.jobs.everyMinutes", { count: seconds / 60 });
  return t("system.jobs.everySeconds", { count: Math.round(seconds) });
}

function JobRows({ job, here }: { job: Job; here: string }) {
  const t = useT();
  const lang = useLocale();
  const rtf = new Intl.RelativeTimeFormat(lang, { numeric: "auto" });
  const when = new Intl.DateTimeFormat(lang, { dateStyle: "medium", timeStyle: "medium" });
  const ago = (iso: string) => {
    const s = Math.round((new Date(iso).getTime() - Date.now()) / 1000);
    const abs = Math.abs(s);
    if (abs < 60) return rtf.format(s, "second");
    if (abs < 3600) return rtf.format(Math.round(s / 60), "minute");
    if (abs < 86400) return rtf.format(Math.round(s / 3600), "hour");
    return rtf.format(Math.round(s / 86400), "day");
  };
  const span = Math.max(job.runs.length, 1);
  const off = !job.plugin_on
    ? t("system.jobs.pluginOff", { plugin: job.plugin ?? "" })
    : job.period_seconds === null
      ? t("system.jobs.settingOff")
      : null;
  const head = (
    <>
      <td rowSpan={span}>
        {jobName(job, t)}
        {job.period_seconds !== null && <div className="small muted">{every(job.period_seconds, t)}</div>}
      </td>
      <td rowSpan={span}>
        <Badge tone={TONE[job.state]}>{t(`system.jobs.states.${job.state}`)}</Badge>
        {off && <div className="small muted">{off}</div>}
      </td>
    </>
  );
  if (job.runs.length === 0)
    return (
      <tr>
        {head}
        <td colSpan={4} className="muted small">
          {job.state === "off" ? "" : t("system.jobs.noRuns")}
        </td>
      </tr>
    );
  return (
    <>
      {job.runs.map((r, i) => (
        <tr key={r.node}>
          {i === 0 && head}
          <td>
            {r.node}
            {r.node === here && <span className="muted small"> {t("system.jobs.here")}</span>}
            {r.stuck && (
              <>
                {" "}
                <Badge tone="warn">{t("system.jobs.stuck")}</Badge>
              </>
            )}
            {!r.active_node && <div className="small muted">{t("system.jobs.gone")}</div>}
          </td>
          <td title={when.format(new Date(r.finished_at))}>{ago(r.finished_at)}</td>
          <td>{formatDuration(r.duration_ms, lang)}</td>
          <td>
            {r.ok ? (
              t("system.jobs.ok")
            ) : (
              <>
                {t("system.jobs.failed", { error: r.error ?? "?" })}
                {r.failures > 1 && (
                  <div className="small muted">{t("system.jobs.failures", { count: r.failures })}</div>
                )}
              </>
            )}
          </td>
        </tr>
      ))}
    </>
  );
}
