// Beheer > Over & updates (plugin over-updates, docs/over-updates.md): versie, releases op GitHub met
// hun release-notes, wie deze installatie bijwerkt, de zelfupdate (enkel zonder ClusterForge), de
// documentatie en de knoppen Sponsor on GitHub en Buy me a coffee. Alle tekst komt uit src/i18n/locales.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import DOMPurify from "dompurify";
import { marked } from "marked";
import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import { Badge, Card, ErrorBox, Loading, Modal, PageHeader } from "../components/ui";
import { formatDate, relative } from "../format";
import { useT } from "../i18n";
import { useCopy } from "../vault/clipboard";
import { CrashReportsCard } from "./CrashReports";
import {
  type AboutOverview,
  type ReleasesOverview,
  type SelfUpdateStatus,
  isBusy,
  stateTone,
  targetOf,
} from "./aboutModel";

const ABOUT = ["about"];
const RELEASES = ["about", "releases"];

export function AboutPage() {
  const t = useT();
  const q = useQuery({ queryKey: ABOUT, queryFn: () => api.get<AboutOverview>("/api/v1/about") });
  const o = q.data;
  return (
    <>
      <PageHeader title={t("about.title")} subtitle={t("about.subtitle")} />
      <ErrorBox error={q.error} />
      {q.isLoading && <Loading />}
      {o && (
        <>
          <VersionCard o={o} />
          <ReleasesCard o={o} />
          <SupportCard o={o} />
          <CrashReportsCard repo={o.links.repo} version={o.version} commit={o.commit} />
          <HelpCard o={o} />
        </>
      )}
    </>
  );
}

function VersionCard({ o }: { o: AboutOverview }) {
  const t = useT();
  return (
    <Card title={t("about.version.title")}>
      <dl className="kv">
        <dt>{t("about.version.version")}</dt>
        <dd>
          <code>{o.version}</code>
        </dd>
        <dt>{t("about.version.commit")}</dt>
        <dd>
          {o.commit ? (
            o.links.repo ? (
              <a href={`${o.links.repo}/commit/${o.commit}`} target="_blank" rel="noopener noreferrer">
                <code>{o.commit_short}</code>
              </a>
            ) : (
              <code>{o.commit_short}</code>
            )
          ) : (
            <span className="muted">{t("about.version.unknown")}</span>
          )}
        </dd>
        <dt>{t("about.version.buildDate")}</dt>
        <dd>{o.build_date ? formatDate(o.build_date) : <span className="muted">{t("about.version.unknown")}</span>}</dd>
        <dt>{t("about.version.node")}</dt>
        <dd>{o.node}</dd>
        <dt>{t("about.version.updatedBy")}</dt>
        <dd>
          <Badge tone={o.management.mode === "zelfupdate" ? "good" : "info"}>{t(`about.mode.${o.management.mode}`)}</Badge>
        </dd>
      </dl>
    </Card>
  );
}

function ReleasesCard({ o }: { o: AboutOverview }) {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: RELEASES,
    queryFn: () => api.get<ReleasesOverview>("/api/v1/about/releases"),
  });
  const check = useMutation({
    mutationFn: () => api.get<ReleasesOverview>("/api/v1/about/releases", { vernieuwen: "true" }),
    onSuccess: (d) => qc.setQueryData(RELEASES, d),
  });
  const r = q.data;
  const target = targetOf(r);
  return (
    <Card
      title={t("about.releases.title")}
      actions={
        <button className="btn" disabled={check.isPending} onClick={() => check.mutate()}>
          {check.isPending ? t("common.busy") : t("about.releases.check")}
        </button>
      }
    >
      <ErrorBox error={q.error ?? check.error} />
      {r && "latest" in r && r.latest && (
        <p className="release-summary">{t("about.releases.summary", { version: o.version, tag: r.latest.tag })}</p>
      )}
      {r?.status === "niet-gecontroleerd" && <p className="muted">{t("about.releases.notChecked")}</p>}
      {r?.status === "onbekend" && (
        <p className="muted">{t("about.releases.unknown", { message: r.message ?? "" })}</p>
      )}
      {r?.status === "geen-releases" && <p className="muted">{t("about.releases.none")}</p>}
      {r?.status === "actueel" && r.latest && (
        <p>
          <Badge tone="good">{t("about.releases.upToDate")}</Badge> {t("about.releases.upToDateText", { tag: r.latest.tag })}
        </p>
      )}
      {r?.status === "nieuwer" && r.latest && (
        <p>
          <Badge tone="info">{t("about.releases.newer")}</Badge>{" "}
          {t("about.releases.newerText", { tag: r.latest.tag, version: o.version })}
        </p>
      )}
      {r && "checked_at" in r && r.checked_at && (
        <p className="small muted">
          {t("about.releases.checked", { when: relative(r.checked_at), repo: r.repo ?? "" })}
        </p>
      )}

      <UpdatePanel o={o} target={target} newer={r?.status === "nieuwer"} />

      {r && "releases" in r && r.releases.length > 0 && (
        <>
          <h3>{t("about.releases.notes")}</h3>
          {r.releases.map((rel) => (
            <details key={rel.tag} open={rel.tag === r.latest?.tag}>
              <summary>
                <strong>{rel.name}</strong> <code>{rel.tag}</code>{" "}
                {rel.prerelease && <Badge tone="warn">{t("about.releases.prerelease")}</Badge>}{" "}
                {rel.newer && <Badge tone="info">{t("about.releases.newer")}</Badge>}{" "}
                {rel.published_at && <span className="muted small">{formatDate(rel.published_at)}</span>}
              </summary>
              <ReleaseNotes markdown={rel.notes} />
              <p className="small">
                <a href={rel.url} target="_blank" rel="noopener noreferrer">
                  {t("about.releases.onGithub")}
                </a>
              </p>
            </details>
          ))}
        </>
      )}
    </Card>
  );
}

function ReleaseNotes({ markdown }: { markdown: string }) {
  const t = useT();
  if (!markdown.trim()) return <p className="muted small">{t("about.releases.noNotes")}</p>;
  const html = DOMPurify.sanitize(marked.parse(markdown, { async: false }), {
    FORBID_TAGS: ["style", "form", "input", "img"],
  });
  // DOMPurify geeft een string; met een kapotte DOM (zeldzaam) een lege.
  return <div className="release-notes" dangerouslySetInnerHTML={{ __html: String(html ?? "") }} />;
}

function UpdatePanel({
  o,
  target,
  newer,
}: {
  o: AboutOverview;
  target: ReturnType<typeof targetOf>;
  newer: boolean;
}) {
  const t = useT();
  const m = o.management;
  if (m.mode === "clusterforge") return <ClusterForgeSteps target={target} url={m.url} />;
  const hint = (
    <details className="cf-hint">
      <summary>{t("about.cfHint.summary")}</summary>
      <p className="small">{t("about.cfHint.text")}</p>
      <ClusterForgeSteps target={target} url={m.url} />
    </details>
  );
  if (!m.selfupdate) {
    return (
      <>
        <div className="notice">
          <p>
            <strong>{t(`about.mode.${m.mode}`)}</strong>: {t(`about.how.${m.mode}`)}
          </p>
        </div>
        {hint}
      </>
    );
  }
  return (
    <>
      <SelfUpdate o={o} tag={newer ? target?.tag ?? null : null} />
      {hint}
    </>
  );
}

function ClusterForgeSteps({ target, url }: { target: ReturnType<typeof targetOf>; url: string | null }) {
  const t = useT();
  const { copied, copy } = useCopy();
  const commit = target?.commit ?? null;
  return (
    <div className="notice notice-warn" role="note">
      <p>
        <strong>{t("about.cf.warning")}</strong>
      </p>
      <p className="small">{t("about.cf.intro")}</p>
      <ol>
        <li>
          {t("about.cf.step1")}
          {url && (
            <>
              {" "}
              <a href={url} target="_blank" rel="noopener noreferrer">
                {t("about.cf.open")}
              </a>
            </>
          )}
        </li>
        <li>
          {t("about.cf.step2")}{" "}
          {commit ? (
            <>
              <code>{commit}</code>{" "}
              <button
                className="btn btn-ghost"
                onClick={() => void copy("commit", commit)}
                aria-label={copied === "commit" ? t("common.copied") : t("about.cf.copyCommit")}
              >
                {copied === "commit" ? t("common.copied") : t("common.copy")}
              </button>
              <br />
              <span className="small muted">
                {target?.tag
                  ? t("about.cf.fromRelease", { tag: target.tag, branch: target.branch ?? "" })
                  : t("about.cf.fromBranch", { branch: target?.branch ?? "" })}
              </span>
            </>
          ) : (
            <span className="muted">{t("about.cf.checkFirst")}</span>
          )}
        </li>
        <li>{t("about.cf.step3")}</li>
        <li>{t("about.cf.step4")}</li>
        <li>
          {t("about.cf.step5")} <code>python -m app.cli doctor</code>
        </li>
      </ol>
      <p className="small muted">{t("about.cf.notHere")}</p>
    </div>
  );
}

function SelfUpdate({ o, tag }: { o: AboutOverview; tag: string | null }) {
  const t = useT();
  const qc = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const status = useQuery({
    queryKey: ["about", "selfupdate"],
    queryFn: () => api.get<{ selfupdate: SelfUpdateStatus | null; pending: string | null; version: string }>(
      "/api/v1/about/selfupdate",
    ),
    initialData: { selfupdate: o.selfupdate, pending: o.pending, version: o.version },
    // Tijdens een update herstart VaultX: blijf rustig vragen, ook als een vraag mislukt.
    refetchInterval: (q) => (isBusy(q.state.data?.selfupdate, q.state.data?.pending) ? 2000 : false),
    retry: true,
  });
  const start = useMutation({
    mutationFn: (to: string) => api.post("/api/v1/about/selfupdate", { tag: to }),
    onSuccess: () => {
      setConfirm(false);
      void qc.invalidateQueries({ queryKey: ["about", "selfupdate"] });
    },
  });
  const st = status.data?.selfupdate ?? null;
  const busy = isBusy(st, status.data?.pending ?? null);
  return (
    <div className="notice">
      <p className="small">{t("about.how.zelfupdate")}</p>
      {o.management.origin && <p className="small muted">{t("about.self.origin", { origin: o.management.origin })}</p>}
      {tag && !busy && (
        <button className="btn btn-primary" onClick={() => setConfirm(true)}>
          {t("about.self.button", { tag })}
        </button>
      )}
      {!tag && !busy && <p className="small muted">{t("about.self.nothing")}</p>}
      {status.data?.pending && <p>{t("about.self.pending", { tag: status.data.pending })}</p>}
      {st && (
        <div aria-live="polite">
          <p>
            <Badge tone={stateTone(st.state)}>{t(`about.self.state.${st.state ?? "onbekend"}`)}</Badge>{" "}
            {st.to && <code>{st.to}</code>} {st.step && <span className="muted">({st.step})</span>}
          </p>
          {st.message && <p className="small">{st.message}</p>}
          {st.log &&
            (busy ? (
              <LiveLog log={st.log} />
            ) : (
              <details open={st.state === "mislukt" || st.state === "teruggezet"}>
                <summary>{t("about.self.log")}</summary>
                <pre className="log">{st.log}</pre>
              </details>
            ))}
        </div>
      )}
      <Modal title={t("about.self.confirmTitle", { tag: tag ?? "" })} open={confirm} onClose={() => setConfirm(false)}>
        <ol>
          <li>{t("about.self.confirm1")}</li>
          <li>{t("about.self.confirm2")}</li>
          <li>{t("about.self.confirm3")}</li>
          <li>{t("about.self.confirm4")}</li>
        </ol>
        <ErrorBox error={start.error} />
        <div className="actions">
          <button className="btn" onClick={() => setConfirm(false)}>
            {t("common.cancel")}
          </button>
          <button className="btn btn-primary" disabled={!tag || start.isPending} onClick={() => tag && start.mutate(tag)}>
            {start.isPending ? t("common.busy") : t("about.self.go")}
          </button>
        </div>
      </Modal>
    </div>
  );
}

function HelpCard({ o }: { o: AboutOverview }) {
  const t = useT();
  return (
    <Card title={t("about.help.title")}>
      <ul className="plain-list">
        {o.links.docs && (
          <li>
            <a href={o.links.docs} target="_blank" rel="noopener noreferrer">
              {t("about.help.docs")}
            </a>
          </li>
        )}
        {o.links.releases && (
          <li>
            <a href={o.links.releases} target="_blank" rel="noopener noreferrer">
              {t("about.help.releases")}
            </a>
          </li>
        )}
        {o.links.repo && (
          <li>
            <a href={`${o.links.repo}/issues`} target="_blank" rel="noopener noreferrer">
              {t("about.help.issues")}
            </a>
          </li>
        )}
      </ul>
    </Card>
  );
}

/** Tijdens een update: het logboek zoals selfupdate.sh het schrijft, met het einde in beeld. */
function LiveLog({ log }: { log: string }) {
  const t = useT();
  const pre = useRef<HTMLPreElement>(null);
  const [follow, setFollow] = useState(true);
  useEffect(() => {
    if (follow && pre.current) pre.current.scrollTop = pre.current.scrollHeight;
  }, [log, follow]);
  return (
    <div className="live-log">
      <div className="row wrap">
        <strong className="small">{t("about.self.liveLog")}</strong>
        <label className="small">
          <input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> {t("about.self.follow")}
        </label>
      </div>
      {/* Kan scrollen: met tabIndex ook met het toetsenbord. Geen aria-live: dat zou elke regel voorlezen. */}
      <pre className="log" ref={pre} tabIndex={0} aria-label={t("about.self.liveLog")}>
        {log}
      </pre>
    </div>
  );
}

/** De knoppen Sponsor on GitHub en Buy me a coffee (instelbaar; leeg = geen knop). */
function SupportCard({ o }: { o: AboutOverview }) {
  const t = useT();
  if (!o.links.sponsor && !o.links.coffee) return null;
  return (
    <Card title={t("about.support.title")}>
      <div className="coffee">
        <p className="small muted">{t("about.coffee.text")}</p>
        <div className="row wrap">
          {o.links.sponsor && (
            <a className="btn" href={o.links.sponsor} target="_blank" rel="noopener noreferrer">
              {t("about.coffee.sponsor")}
            </a>
          )}
          {o.links.coffee && (
            <a className="btn" href={o.links.coffee} target="_blank" rel="noopener noreferrer">
              {t("about.coffee.link")}
            </a>
          )}
        </div>
      </div>
    </Card>
  );
}
