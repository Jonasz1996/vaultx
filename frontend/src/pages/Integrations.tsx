// Instellingen > Integraties: de Authentik-API (URL + token), ntfy, HIBP en de pushrelay in VaultX zelf zetten,
// zonder env-bestand of ClusterForge. Waarden staan versleuteld in de database en winnen van de
// env-variabele; "Wissen" zet de env-variabele terug.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { api } from "../api/client";
import { usePluginOn } from "../api/hooks";
import { Link } from "react-router";
import { NpmAccountHint, QuickNpmSetup } from "../components/quickNpm";
import {
  Badge,
  Card,
  Empty,
  ErrorBox,
  Loading,
  PageHeader,
} from "../components/ui";
import { formatDate } from "../format";
import { labels, t, t as tx, useT } from "../i18n";
import type { SyncResult } from "../api/types";
import { syncSummary } from "./NpmConnections";

interface FieldInfo {
  key: string;
  label: string;
  kind: "url" | "secret" | "bool" | "text" | "choice";
  help: string;
  env_name: string;
  /** onleesbaar: bewaard in VaultX, maar niet te ontsleutelen met deze VAULTX_SECRET_KEY (de
   * env-variabele geldt dan); opnieuw invullen of wissen. */
  source: "vaultx" | "env" | "leeg" | "onleesbaar";
  updated_at: string | null;
  value?: string | number | boolean | null;
  is_set?: boolean;
  hint?: string | null;
  placeholder?: string;
  options?: { value: number; label: string }[];
}

interface Group {
  id: string;
  label: string;
  fields: FieldInfo[];
}

const SOURCE_TONE: Record<FieldInfo["source"], "good" | "neutral" | "warn"> = {
  vaultx: "good",
  env: "neutral",
  leeg: "warn",
  onleesbaar: "warn",
};
const SOURCE = labels("integrations.source", Object.keys(SOURCE_TONE));

/** Groepen en velden komen van de server (Nederlands); de webinterface toont ze in de taal van de gebruiker
 *  (integrations.groups.<id>, integrations.fields.<sleutel>; een backendtest houdt ze gelijk met
 *  app/services/integrations.py). Een veld dat nog niet vertaald is, toont de tekst van de server. */
function serverLabel(key: string, fallback: string): string {
  const text = t(key);
  return text === key ? fallback : text;
}

/** Testknop per groep: welk veld van de aanvraag (sleutel) uit welk formulierveld (waarde) komt. Een leeg
 * veld laat de server de opgeslagen waarde gebruiken; een geheim komt nooit terug naar de browser. */
const TESTS: Record<string, { path: string; label: "testConnection" | "sendTest"; body: Record<string, string> }> = {
  authentik: {
    path: "/api/v1/integrations/authentik/test",
    label: "testConnection",
    body: { url: "authentik_api_url", token: "authentik_api_token" },
  },
  ntfy: {
    path: "/api/v1/integrations/ntfy/test",
    label: "sendTest",
    body: { url: "ntfy_url", token: "ntfy_token", topic: "ntfy_topic" },
  },
  push: {
    path: "/api/v1/integrations/push/test",
    label: "testConnection",
    body: {
      region: "push_region",
      installation_id: "push_installation_id",
      installation_key: "push_installation_key",
    },
  },
};

/** Uitleg bovenaan een groep (integrations.intro.<id>). */
const INTRO = new Set(["authentik", "login", "ntfy", "push"]);

interface MediaPush {
  id: string;
  size: number;
}

/** Staan URL, token en wachtzin van media er (zoals media_sync.configured)? */
function mediaReady(groups: Group[]): boolean {
  const g = groups.find((x) => x.id === "media");
  const f = (key: string) => g?.fields.find((x) => x.key === key);
  return Boolean(f("media_sync_url")?.value) && Boolean(f("media_sync_token")?.is_set) && Boolean(f("media_sync_passphrase")?.is_set);
}

const MEDIA_CARD_ID = "media-sync-status";

function sizeText(bytes: number): string {
  return bytes >= 1024 * 1024 ? t("integrations.sizeText.mb", { bytes: (bytes / 1024 / 1024).toFixed(1) }) : t("integrations.sizeText.kb", { max: Math.max(1, Math.round(bytes / 1024)) });
}

/** Na Opslaan bij Sync met media: meteen een snapshot proberen en het resultaat hier tonen (de kaart
 * "Snapshots op media" staat lager op de pagina). */
function MediaFirstPush({ pending, data, error }: { pending: boolean; data?: MediaPush; error: unknown }) {
  const t = useT();
  const show = () => document.getElementById(MEDIA_CARD_ID)?.scrollIntoView({ behavior: "smooth", block: "start" });
  const more = (
    <button type="button" className="btn btn-ghost small" onClick={show}>
      {t("integrations.mediaFirstPush.viewStatus")}
    </button>
  );
  if (pending) return <p className="small muted" role="status">{t("integrations.mediaFirstPush.sendingASnapshotTo")}</p>;
  if (data)
    return (
      <div className="info-box small" role="status">
        <Badge tone="good">{t("integrations.mediaFirstPush.done")}</Badge>{" "}{t("integrations.mediaFirstPush.snapshot")}{" "}<code>{data.id}</code>{" "}{t("integrations.mediaFirstPush.isOnMedia", { sizeText: sizeText(data.size) })} {more}
      </div>
    );
  if (error)
    return (
      <div role="status">
        <p className="small">
          <Badge tone="warn">{t("integrations.mediaFirstPush.failed")}</Badge>{" "}{t("integrations.mediaFirstPush.theSnapshotToMedia")} {more}
        </p>
        <ErrorBox error={error} />
      </div>
    );
  return null;
}

function GroupCard({ group }: { group: Group }) {
  const t = useT();
  const qc = useQueryClient();
  const isMedia = group.id === "media";
  const mediaOn = usePluginOn("media-sync");
  const firstPush = useMutation({
    mutationFn: () => api.post<MediaPush>("/api/v1/media-sync/push", {}),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["media-sync"] }),
  });
  const [draft, setDraft] = useState<Record<string, string | number | boolean>>(
    {},
  );
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(
    null,
  );
  const changed = Object.keys(draft).length > 0;

  const save = useMutation({
    mutationFn: (body: {
      values?: Record<string, unknown>;
      clear?: string[];
    }) => api.put<{ groups: Group[] }>("/api/v1/integrations", body),
    onSuccess: (data) => {
      qc.setQueryData(["integrations"], data);
      setDraft({});
      setResult(null);
      if (isMedia) {
        // De kaart "Snapshots op media" volgt meteen (bugfix 8/12), en met alles ingevuld meteen een poging.
        void qc.invalidateQueries({ queryKey: ["media-sync"] });
        if (mediaOn && mediaReady(data.groups)) firstPush.mutate();
        else firstPush.reset();
      }
    },
  });
  const test = useMutation({
    mutationFn: () => {
      const spec = TESTS[group.id];
      const value = (key: string) => {
        const v = draft[key];
        return typeof v === "string" || typeof v === "number" ? v : null;
      };
      return api.post<{ ok: boolean; message: string }>(
        spec.path,
        Object.fromEntries(Object.entries(spec.body).map(([name, key]) => [name, value(key)])),
      );
    },
    onSuccess: setResult,
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const values = Object.fromEntries(
      Object.entries(draft).filter(([, v]) => v !== ""),
    );
    save.mutate({ values });
  };

  return (
    <Card title={serverLabel(`integrations.groups.${group.id}`, group.label)}>
      {INTRO.has(group.id) && <p className="muted small">{t(`integrations.intro.${group.id}`)}</p>}
      <form className="form" onSubmit={submit}>
        {group.fields.map((f) => {
          const label = serverLabel(`integrations.fields.${f.key}.label`, f.label);
          const help = f.help ? serverLabel(`integrations.fields.${f.key}.help`, f.help) : "";
          const head = (
            <span>
              {label} <Badge tone={SOURCE_TONE[f.source]}>{SOURCE[f.source]}</Badge>
            </span>
          );
          const clear =
            f.source === "vaultx" || f.source === "onleesbaar" ? (
              <button
                type="button"
                className="btn btn-ghost small"
                onClick={() => save.mutate({ clear: [f.key] })}
                disabled={save.isPending}
                title={t("integrations.groupCard.backTo", { env_name: f.env_name })}
              >
                {t("integrations.groupCard.clear")}
              </button>
            ) : null;
          if (f.kind === "bool") {
            const current =
              (draft[f.key] as boolean | undefined) ?? Boolean(f.value);
            return (
              <div key={f.key} className="field">
                {head}
                <label className="row small">
                  <input
                    type="checkbox"
                    checked={current}
                    onChange={(e) =>
                      setDraft({ ...draft, [f.key]: e.target.checked })
                    }
                  />{" "}{t("integrations.groupCard.on")}
                  {clear}
                </label>
                {help && <small className="muted">{help}</small>}
              </div>
            );
          }
          if (f.kind === "choice") {
            const current = Number(draft[f.key] ?? f.value ?? "");
            return (
              <label key={f.key} className="field">
                {head}
                <select
                  value={Number.isNaN(current) ? "" : current}
                  onChange={(e) =>
                    setDraft({ ...draft, [f.key]: Number(e.target.value) })
                  }
                >
                  {(f.options ?? []).map((o) => (
                    <option key={o.value} value={o.value}>
                      {serverLabel(`integrations.fields.${f.key}.options.${o.value}`, o.label)}
                    </option>
                  ))}
                </select>
                <small className="muted">
                  {t("integrations.groupCard.fallback", { help })}{" "}<code>{f.env_name}</code>.
                  {f.updated_at && t("integrations.groupCard.changed", { date: formatDate(f.updated_at) })}{" "}
                  {clear}
                </small>
              </label>
            );
          }
          return (
            <label key={f.key} className="field">
              {head}
              <input
                type={
                  f.kind === "secret"
                    ? "password"
                    : f.kind === "text"
                      ? "text"
                      : "url"
                }
                autoComplete={f.kind === "secret" ? "new-password" : "off"}
                placeholder={
                  f.kind === "secret"
                    ? f.source === "onleesbaar"
                      ? t("integrations.groupCard.cannotBeReadWith")
                      : f.is_set
                        ? t("integrations.groupCard.setLeaveEmptyUnchanged", { value: f.hint ? ` (${f.hint})` : "" })
                        : t("integrations.groupCard.notSetYet")
                    : (f.placeholder ?? "")
                }
                value={
                  (draft[f.key] as string | undefined) ??
                  (f.kind === "secret" ? "" : ((f.value as string) ?? ""))
                }
                onChange={(e) =>
                  setDraft({ ...draft, [f.key]: e.target.value })
                }
              />
              <small className="muted">
                {f.source === "onleesbaar" &&
                  t("integrations.groupCard.theStoredValueDoesnt")}
                {t("integrations.groupCard.fallback", { help })}{" "}<code>{f.env_name}</code>.
                {f.updated_at && t("integrations.groupCard.changed", { date: formatDate(f.updated_at) })}{" "}
                {clear}
              </small>
            </label>
          );
        })}
        <ErrorBox error={save.error ?? test.error} />
        {isMedia && <MediaFirstPush pending={firstPush.isPending} data={firstPush.data} error={firstPush.error} />}
        {result && (
          <div className={result.ok ? "info-box small" : "error-box small"}>
            {result.message}
          </div>
        )}
        <div className="row">
          {TESTS[group.id] && (
            <button
              type="button"
              className="btn"
              onClick={() => test.mutate()}
              disabled={test.isPending}
            >
              {test.isPending ? t("common.busy") : t(`integrations.test.${TESTS[group.id].label}`)}
            </button>
          )}
          <button
            type="submit"
            className="btn btn-primary"
            disabled={!changed || save.isPending}
          >
            {save.isPending ? t("common.busy") : t("common.save")}
          </button>
        </div>
      </form>
    </Card>
  );
}

interface NpmConn {
  id: string;
  organization_id: string;
  organization: string;
  name: string;
  base_url: string;
  identity: string;
  enabled: boolean;
  npm_version: string | null;
  last_sync_at: string | null;
  last_sync_status: "ok" | "error" | null;
  last_sync_error: string | null;
}

function NpmRow({ c }: { c: NpmConn }) {
  const t = useT();
  const qc = useQueryClient();
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(
    null,
  );
  const test = useMutation({
    mutationFn: () =>
      api.post<{ ok: boolean; message: string }>(
        "/api/v1/integrations/npm/test",
        { connection_id: c.id },
      ),
    onMutate: () => setResult(null),
    onSuccess: setResult,
  });
  const sync = useMutation({
    mutationFn: () =>
      api.post<SyncResult>(
        `/api/v1/organizations/${c.organization_id}/npm-connections/${c.id}/sync`,
      ),
    onMutate: () => setResult(null),
    onSuccess: (r) =>
      setResult({ ok: r.hosts_total > 0, message: syncSummary(r) }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["npm", "integrations"] });
      void qc.invalidateQueries({ queryKey: ["npm", c.organization_id] });
      void qc.invalidateQueries({ queryKey: ["catalog"] });
    },
  });
  return (
    <tr>
      <td>
        <Link to={`/npm/${c.organization_id}/${c.id}`}>{c.name}</Link>
        <div className="muted small">{c.organization}</div>
      </td>
      <td className="mono small">{c.base_url}</td>
      <td className="small">{c.identity}</td>
      <td>
        {!c.enabled ? (
          <Badge>{t("integrations.npmRow.off")}</Badge>
        ) : c.last_sync_status === "error" ? (
          <Badge tone="bad">{t("integrations.npmRow.error")}</Badge>
        ) : c.last_sync_status === "ok" ? (
          <Badge tone="good">{t("integrations.npmRow.ok")}</Badge>
        ) : (
          <Badge>{t("integrations.npmRow.notSynchronizedYet")}</Badge>
        )}
        {c.last_sync_at && (
          <div className="muted small">{formatDate(c.last_sync_at)}</div>
        )}
        {c.last_sync_status === "error" && !result && (
          <div className="small" style={{ color: "var(--bad-fg)" }}>
            {c.last_sync_error}
          </div>
        )}
        {result && (
          <div className={result.ok ? "info-box small" : "warn-box small"}>
            {result.message}
          </div>
        )}
        <ErrorBox error={test.error ?? sync.error} />
      </td>
      <td>
        <div className="row">
          <button
            className="btn small"
            onClick={() => test.mutate()}
            disabled={test.isPending}
          >
            {test.isPending ? t("common.busy") : t("integrations.npmRow.testConnection")}
          </button>
          <button
            className="btn small"
            onClick={() => sync.mutate()}
            disabled={sync.isPending}
          >
            {sync.isPending ? t("common.busy") : t("integrations.npmRow.readAgainNow")}
          </button>
        </div>
      </td>
    </tr>
  );
}

function NpmCard() {
  const t = useT();
  const q = useQuery({
    queryKey: ["npm", "integrations"],
    queryFn: () =>
      api.get<{ connections: NpmConn[] }>("/api/v1/integrations/npm"),
  });
  const conns = q.data?.connections ?? [];
  return (
    <>
      <Card title="Nginx Proxy Manager">
        <p className="muted small">
          {t("integrations.npmCard.vaultxReadsTheProxy")}
        </p>
        <NpmAccountHint />
        <ErrorBox error={q.error} />
        {q.data && !conns.length && <Empty>{t("integrations.npmCard.noNpmConnectionYet")}</Empty>}
        {conns.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("integrations.npmCard.connection")}</th>
                  <th>{t("integrations.npmCard.adminUrl")}</th>
                  <th>{t("integrations.npmCard.npmAccount")}</th>
                  <th>{t("integrations.npmCard.status")}</th>
                  <th><span className="sr-only">{t("integrations.npmCard.actions")}</span></th>
                </tr>
              </thead>
              <tbody>
                {conns.map((c) => (
                  <NpmRow key={c.id} c={c} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <QuickNpmSetup
        always
        title={
          conns.length
            ? t("integrations.npmCard.connectAnotherNpm")
            : t("integrations.npmCard.connectNpmAndFill")
        }
      />
    </>
  );
}

interface MediaStatus {
  configured: boolean;
  interval_hours: number;
  last: { at: string; outcome: string; id: string | null; details: Record<string, unknown> } | null;
  // kept: waarom de snapshot blijft (laatste, week, maand); leeg = weg bij de volgende push.
  snapshots: { id: string; size: number; kept?: string[] }[] | null;
  // Alle snapshots op media (de lijst toont de nieuwste 20).
  snapshot_count?: number | null;
  retention?: { keep_last: number; weekly: number; monthly: number };
  error: string | null;
  restorable?: boolean;
  health?: {
    last_ok: boolean | null;
    last_error: string | null;
    last_success_at: string | null;
    age_hours: number | null;
    stale: boolean;
    size_bytes?: number | null;
    too_big?: boolean;
    // Laatste controle met media-verify (CLI, timer of de knop hieronder).
    last_verify_at?: string | null;
    last_verify_level?: "ok" | "warn" | "fail" | null;
    last_verify_error?: string | null;
  };
}

interface VerifyReport {
  status: "ok" | "warn" | "fail";
  findings: { check: string; level: "ok" | "warn" | "fail" | "info"; message: string }[];
}

// Zoals doctor: ouder dan twee dagen = de dagelijkse timer is stilgevallen (backlog 107).
const VERIFY_MAX_AGE_HOURS = 48;

/** Laatste controle van de snapshot op media (backlog 125), met een knop om nu te controleren. */
function MediaVerify({ h }: { h: NonNullable<MediaStatus["health"]> }) {
  const t = useT();
  const qc = useQueryClient();
  const check = useMutation({
    mutationFn: () => api.post<VerifyReport>("/api/v1/media-sync/verify", {}),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["media-sync"] }),
  });
  const at = h.last_verify_at ?? null;
  const old = at !== null && Date.now() - new Date(at).getTime() > VERIFY_MAX_AGE_HOURS * 3_600_000;
  const badge =
    at === null ? (
      <Badge tone="warn">{t("integrations.mediaVerify.neverChecked")}</Badge>
    ) : h.last_verify_level === "fail" ? (
      <Badge tone="bad">{t("integrations.mediaVerify.checkFailed")}</Badge>
    ) : h.last_verify_level === "warn" ? (
      <Badge tone="warn">{t("integrations.mediaVerify.withRemarks")}</Badge>
    ) : old ? (
      <Badge tone="warn">{t("integrations.mediaVerify.checkTooOld")}</Badge>
    ) : (
      <Badge tone="good">{t("integrations.mediaVerify.snapshotWorks")}</Badge>
    );
  return (
    <div className="small media-verify">
      <p>
        {t("integrations.mediaVerify.check")} {badge}{" "}
        {at === null
          ? t("integrations.mediaVerify.vaultxHasntFetchedAnd")
          : t("integrations.mediaVerify.lastCheck", { date: formatDate(at) })}
        {h.last_verify_level && h.last_verify_level !== "ok" && h.last_verify_error && (
          <span className="muted"> {h.last_verify_error}</span>
        )}
        {old && h.last_verify_level === "ok" && (
          <span className="muted">{" "}{t("integrations.mediaVerify.isTheTimer")}{" "}<code>vaultx-media-verify.timer</code>{" "}{t("integrations.mediaVerify.stillRunning")}</span>
        )}
      </p>
      <p className="muted">
        {t("integrations.mediaVerify.aCheckFetchesThe")}
      </p>
      <ErrorBox error={check.error} />
      {check.data && (
        <div role="status" aria-label={t("integrations.mediaVerify.outcomeOfTheCheck")}>
          <ul className="media-verify-findings">
            {check.data.findings.map((f, i) => (
              <li key={i}>
                <Badge tone={f.level === "fail" ? "bad" : f.level === "warn" ? "warn" : f.level === "ok" ? "good" : "info"}>
                  {f.level === "fail" ? tx("ui.integrations.error") : f.level === "warn" ? t("integrations.mediaVerify.attention") : f.level === "ok" ? "ok" : "info"}
                </Badge>{" "}
                {f.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      <button className="btn" disabled={check.isPending} onClick={() => check.mutate()}>
        {check.isPending ? t("integrations.mediaVerify.checking") : t("integrations.mediaVerify.checkNow")}
      </button>
    </div>
  );
}

/** Op tijd, achter of mislukt, uit de stand die VaultX zelf bijhoudt (zonder media te vragen). */
function MediaHealth({ h }: { h: NonNullable<MediaStatus["health"]> }) {
  const t = useT();
  const age =
    h.age_hours === null
      ? t("integrations.mediaHealth.noSuccessfulSnapshotYet")
      : h.age_hours < 1
        ? t("integrations.mediaHealth.lastSuccessfulSnapshotLess")
        : t("integrations.mediaHealth.lastSuccessfulSnapshotHours", { round: Math.round(h.age_hours) });
  const badge =
    h.last_ok === false ? (
      <Badge tone="bad">{t("integrations.mediaHealth.failed")}</Badge>
    ) : h.stale ? (
      <Badge tone="warn">{t("integrations.mediaHealth.behind")}</Badge>
    ) : h.last_ok ? (
      <Badge tone="good">{t("integrations.mediaHealth.onTime")}</Badge>
    ) : null;
  const size = h.size_bytes == null ? null : sizeText(h.size_bytes);
  return (
    <div className="small">
      {badge} {age}
      {size && <> ({size})</>}.{" "}
      {h.too_big && <Badge tone="warn">{t("integrations.mediaHealth.largeLookAtLarge")}</Badge>}
      {h.last_ok === false && h.last_error && <div className="muted">{t("integrations.mediaHealth.lastError", { last_error: h.last_error })}</div>}
    </div>
  );
}

/** "20261208T031500Z" als datum in de tijdzone van de browser; een ander id blijft zoals het is. */
function snapshotWhen(id: string): string {
  const m = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z$/.exec(id);
  if (!m) return id;
  return formatDate(new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6])).toISOString());
}

const KEPT = labels("integrations.kept", ["laatste", "week", "maand", "alles", "onbekend"]);

/** Wat de laatste gelukte push op media opruimde (uit de audit, zonder media te vragen). */
function pruneText(last: MediaStatus["last"]): string | null {
  if (!last || last.outcome !== "success") return null;
  const d = last.details;
  if (d.prune_unsupported) return t("integrations.pruneText.nothingPrunedAtThe");
  if (typeof d.prune_error === "string") return t("integrations.pruneText.pruningAtTheLast", { prune_error: d.prune_error });
  if (typeof d.pruned !== "number") return null;
  if (d.pruned === 0) return t("integrations.pruneText.nothingNeededPruningAt");
  const ids = Array.isArray(d.pruned_ids) ? (d.pruned_ids as string[]) : [];
  const span =
    ids.length > 1
      ? t("integrations.pruneText.fromTo", { snapshotWhen: snapshotWhen(ids[ids.length - 1]), snapshotWhen2: snapshotWhen(ids[0]) })
      : ids.length === 1
        ? ` (${snapshotWhen(ids[0])})`
        : "";
  return t("integrations.pruneText.prunedAtTheLast", { pruned: d.pruned, span });
}

/** De snapshots op media met waarom elk blijft (backlog 105). */
function MediaSnapshots({ s }: { s: MediaStatus }) {
  const t = useT();
  const list = s.snapshots ?? [];
  const total = s.snapshot_count ?? list.length;
  const r = s.retention;
  const pruned = pruneText(s.last);
  return (
    <>
      {pruned && <p className="muted small">{pruned}</p>}
      <details className="media-snapshots">
        <summary className="small">
          {t("integrations.mediaSnapshots.snapshotSOnMedia", { total, value: list[0] ? snapshotWhen(list[0].id) : "-" })}
        </summary>
        {r && (
          <p className="muted small">
            {r.keep_last <= 0
              ? t("integrations.mediaSnapshots.pruningIsOffVaultx")
              : t("integrations.mediaSnapshots.vaultxKeepsTheLast", { keep_last: r.keep_last, weekly: r.weekly, monthly: r.monthly })}
          </p>
        )}
        {list.length > 0 && (
          <div className="table-wrap">
            <table className="small">
              <thead>
                <tr>
                  <th>{t("integrations.mediaSnapshots.snapshot")}</th>
                  <th>{t("integrations.mediaSnapshots.size")}</th>
                  <th>{t("integrations.mediaSnapshots.keptAs")}</th>
                </tr>
              </thead>
              <tbody>
                {list.map((x) => (
                  <tr key={x.id}>
                    <td title={x.id}>{snapshotWhen(x.id)}</td>
                    <td>{sizeText(x.size)}</td>
                    <td>
                      {x.kept === undefined ? (
                        "—"
                      ) : x.kept.length > 0 ? (
                        <span className="row wrap">
                          {x.kept.map((k) => (
                            <Badge key={k} tone="info">
                              {KEPT[k] ?? k}
                            </Badge>
                          ))}
                        </span>
                      ) : (
                        <span className="muted">{t("integrations.mediaSnapshots.goesAtTheNext")}</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {total > list.length && <p className="muted small">{t("integrations.mediaSnapshots.andOlderOnes", { total: total - list.length })}</p>}
      </details>
    </>
  );
}

/** Terugzetten vanuit media: enkel in een lege VaultX, met TERUGZETTEN als bevestiging. */
interface SnapshotHeader {
  created_at: string | null;
  instance: string | null;
  vaultx_version: string | null;
  schema: string | null;
  users: number | null;
  items: number | null;
  notes: number | null;
  size: number;
  current_schema: string;
  schema_ok: boolean;
}

function MediaRestored({ r }: { r: Record<string, number> }) {
  const t = useT();
  return (
    <p className="small" role="status">
      <Badge tone="good">{t("integrations.mediaRestored.restored")}</Badge>{" "}{t("integrations.mediaRestored.vaultSItemS", { vault_accounts: r.vault_accounts ?? 0, vault_ciphers: r.vault_ciphers ?? 0, vault_notes: r.vault_notes ?? 0 })}
    </p>
  );
}

function MediaRestore({
  snapshots,
  onDone,
}: {
  snapshots: { id: string; size: number }[];
  onDone: (restored: Record<string, number>) => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const [snapshot, setSnapshot] = useState(snapshots[0]?.id ?? "latest");
  const [confirm, setConfirm] = useState("");
  const head = useQuery({
    queryKey: ["media-sync", "header", snapshot],
    queryFn: () => api.get<SnapshotHeader>(`/api/v1/media-sync/snapshots/${encodeURIComponent(snapshot)}/header`),
    enabled: snapshot !== "latest",
    retry: false,
    staleTime: 300_000,
  });
  const wrongSchema = head.data?.schema_ok === false;
  const restore = useMutation({
    mutationFn: () =>
      api.post<{ restored: Record<string, number> }>("/api/v1/media-sync/restore", { snapshot, confirm }),
    // Eerst het resultaat bewaren in de kaart: na het verversen is de VaultX niet meer leeg en
    // verdwijnt dit blok (anders zag je de bevestiging nooit).
    onSuccess: (d) => {
      onDone(d.restored);
      void qc.invalidateQueries();
    },
  });
  return (
    <details className="media-restore">
      <summary>{t("integrations.mediaRestore.restoreIntoThisVaultx")}</summary>
      <p className="muted small">
        {t("integrations.mediaRestore.thisVaultxDoesntHave")}
      </p>
      <label className="field">
        <span>{t("integrations.mediaRestore.snapshot")}</span>
        <select value={snapshot} onChange={(e) => setSnapshot(e.target.value)}>
          {snapshots.map((x) => (
            <option key={x.id} value={x.id}>
              {t("integrations.mediaRestore.kb", { id: x.id, round: Math.round(x.size / 1024) })}
            </option>
          ))}
        </select>
      </label>
      {head.isLoading && <p className="muted small">{t("integrations.mediaRestore.fetchingTheSnapshotHeader")}</p>}
      <ErrorBox error={head.error} />
      {head.data && (
        <div className="small media-snapshot-head">
          <p>
            {t("integrations.mediaRestore.madeOn", { date: formatDate(head.data.created_at) })}{" "}<code>{head.data.instance ?? "?"}</code>{" "}{t("integrations.mediaRestore.vaultxSchema", { vaultx_version: head.data.vaultx_version ?? "?" })}{" "}<code>{head.data.schema ?? "?"}</code>{t("integrations.mediaRestore.vaultSItemS", { users: head.data.users ?? 0, items: head.data.items ?? 0, notes: head.data.notes ?? 0 })}
          </p>
          {wrongSchema && (
            <div className="warn-box" role="alert">
              {t("integrations.mediaRestore.thisSnapshotHasDatabase")}{" "}<code>{head.data.schema}</code>{t("integrations.mediaRestore.thisVaultx")}{" "}
              <code>{head.data.current_schema}</code>{t("integrations.mediaRestore.firstDeployVaultxVersion", { vaultx_version: head.data.vaultx_version ?? "?" })}
            </div>
          )}
        </div>
      )}
      <label className="field">
        <span>{t("integrations.mediaRestore.typeTerugzettenToConfirm")}</span>
        <input value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />
      </label>
      <ErrorBox error={restore.error} />
      <button
        className="btn btn-danger"
        disabled={confirm !== "TERUGZETTEN" || wrongSchema || restore.isPending}
        onClick={() => restore.mutate()}
      >
        {restore.isPending ? t("common.busy") : t("integrations.mediaRestore.restore")}
      </button>
    </details>
  );
}

/** Sync met media: laatste snapshot, nu versturen en de viewer om te testen. */
function MediaSyncCard() {
  const t = useT();
  const qc = useQueryClient();
  const [restored, setRestored] = useState<Record<string, number> | null>(null);
  const q = useQuery({
    queryKey: ["media-sync"],
    queryFn: () => api.get<MediaStatus>("/api/v1/media-sync/status"),
    retry: false,
  });
  const push = useMutation({
    mutationFn: () => api.post<MediaPush>("/api/v1/media-sync/push", {}),
    // Ook na een mislukte poging: de status toont dan de fout (VaultX bewaart ze).
    onSettled: () => void qc.invalidateQueries({ queryKey: ["media-sync"] }),
  });
  if (q.error || !q.data) return null; // plugin uit of geen beheerder
  const s = q.data;
  return (
    <Card id={MEDIA_CARD_ID} title={t("integrations.mediaSyncCard.snapshotsOnMedia")}>
      {!s.configured ? (
        <p className="muted small">{t("integrations.mediaSyncCard.fillInTheUrl")}</p>
      ) : (
        <>
          <p className="small">
            {s.last ? (
              <>
                {t("integrations.mediaSyncCard.lastTime", { date: formatDate(s.last.at) })}{" "}
                {s.last.outcome === "success" ? <Badge tone="good">{t("integrations.mediaSyncCard.done")}</Badge> : <Badge tone="warn">{t("integrations.mediaSyncCard.failed")}</Badge>}
              </>
            ) : (
              t("integrations.mediaSyncCard.noSnapshotSentYet")
            )}{" "}
            {s.interval_hours > 0 ? t("integrations.mediaSyncCard.automaticallyEveryHours", { interval_hours: s.interval_hours }) : t("integrations.mediaSyncCard.onlyWithTheButton")}
          </p>
          {s.health && <MediaHealth h={s.health} />}
          {s.health && <MediaVerify h={s.health} />}
          {s.error && <p className="small"><Badge tone="warn">media</Badge> {s.error}</p>}
          {s.snapshots && <MediaSnapshots s={s} />}
          {restored ? (
            <MediaRestored r={restored} />
          ) : (
            s.restorable &&
            s.snapshots &&
            s.snapshots.length > 0 && <MediaRestore snapshots={s.snapshots} onDone={setRestored} />
          )}
          <ErrorBox error={push.error} />
          {push.data && (
            <p className="small" role="status">
              <Badge tone="good">{t("integrations.mediaSyncCard.done")}</Badge>{" "}{t("integrations.mediaSyncCard.snapshot")}{" "}<code>{push.data.id}</code>{" "}{t("integrations.mediaSyncCard.isOnMedia", { sizeText: sizeText(push.data.size) })}
            </p>
          )}
          <div className="row">
            <button className="btn" disabled={push.isPending} onClick={() => push.mutate()}>
              {push.isPending ? t("common.busy") : t("integrations.mediaSyncCard.sendToMediaNow")}
            </button>
            <a className="btn btn-ghost" href="/api/v1/media-sync/viewer">
              {t("integrations.mediaSyncCard.downloadTheViewer")}
            </a>
          </div>
          <p className="muted small">
            {t("integrations.mediaSyncCard.lostVaultxCompletelySteps")}{" "}<code>docs/runbook-herstel-media.md</code>.
          </p>
        </>
      )}
    </Card>
  );
}

export function IntegrationsPage() {
  const t = useT();
  const q = useQuery({
    queryKey: ["integrations"],
    queryFn: () => api.get<{ groups: Group[] }>("/api/v1/integrations"),
  });
  const mediaOn = usePluginOn("media-sync");
  return (
    <>
      <PageHeader
        title={t("integrations.integrationsPage.integrations")}
        subtitle={t("integrations.integrationsPage.connectionsBetweenVaultxAnd")}
      />
      <ErrorBox error={q.error} />
      {q.isLoading && <Loading />}
      {q.data?.groups.map((g) => (
        <GroupCard key={g.id} group={g} />
      ))}
      {mediaOn && <MediaSyncCard />}
      <NpmCard />
      <Card title={t("integrations.integrationsPage.otherConnections")}>
        <p className="muted small">
          {t("integrations.integrationsPage.clusterforgeAndDashboardsUse")}
        </p>
      </Card>
    </>
  );
}
