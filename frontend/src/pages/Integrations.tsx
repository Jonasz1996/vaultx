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

const SOURCE: Record<
  FieldInfo["source"],
  { label: string; tone: "good" | "neutral" | "warn" }
> = {
  vaultx: { label: "ingesteld in VaultX", tone: "good" },
  env: { label: "uit env-variabele", tone: "neutral" },
  leeg: { label: "niet ingesteld", tone: "warn" },
  onleesbaar: { label: "niet te lezen, vul opnieuw in", tone: "warn" },
};

/** Testknop per groep: welk veld van de aanvraag (sleutel) uit welk formulierveld (waarde) komt. Een leeg
 * veld laat de server de opgeslagen waarde gebruiken; een geheim komt nooit terug naar de browser. */
const TESTS: Record<string, { path: string; label: string; body: Record<string, string> }> = {
  authentik: {
    path: "/api/v1/integrations/authentik/test",
    label: "Verbinding testen",
    body: { url: "authentik_api_url", token: "authentik_api_token" },
  },
  ntfy: {
    path: "/api/v1/integrations/ntfy/test",
    label: "Testmelding sturen",
    body: { url: "ntfy_url", token: "ntfy_token", topic: "ntfy_topic" },
  },
  push: {
    path: "/api/v1/integrations/push/test",
    label: "Verbinding testen",
    body: {
      region: "push_region",
      installation_id: "push_installation_id",
      installation_key: "push_installation_key",
    },
  },
};

const INTRO: Record<string, string> = {
  authentik:
    "VaultX praat met de API van Authentik voor de SSO-migratie, Beschermen met Authentik, de LDAP-outpost en de groepen. Inloggen met Authentik (OIDC) staat hier los van.",
  login:
    "Authentik is een toevoeging: een Authentik-account koppel je altijd zelf aan een bestaand VaultX-account (gebruikersmenu > Authentik-accounts). Enkel de allereerste gebruiker van een lege VaultX komt er vanzelf.",
  ntfy: "VaultX stuurt meldingen naar je gsm: logins van buitenaf, nieuwe toestellen, vergrendelde accounts, noodtoegang, back-ups en alles wat op het dashboard als waarschuwing staat, met Opgelost als het weg is. Hoogstens één keer per uur dezelfde melding, nooit geheimen of namen. Zonder token staat melden uit; ClusterForge zet NTFY_URL, NTFY_TOKEN en NTFY_TOPIC.",
  hibp: "",
  push: "De Bitwarden-app op iPhone en Android hoort een wijziging enkel via een pushmelding van Apple of Google, over de relay van Bitwarden. Vraag gratis een installatie-id en -sleutel aan op bitwarden.com/host en kies hier dezelfde regio (Data Region). Test en bewaar ze, en log daarna op je gsm uit en opnieuw in in de Bitwarden-app. Naar Bitwarden gaan enkel willekeurige id's, het pushtoken van de app en het soort wijziging, nooit inhoud, namen of e-mailadressen.",
};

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
  return bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} kB`;
}

/** Na Opslaan bij Sync met media: meteen een snapshot proberen en het resultaat hier tonen (de kaart
 * "Snapshots op media" staat lager op de pagina). */
function MediaFirstPush({ pending, data, error }: { pending: boolean; data?: MediaPush; error: unknown }) {
  const show = () => document.getElementById(MEDIA_CARD_ID)?.scrollIntoView({ behavior: "smooth", block: "start" });
  const more = (
    <button type="button" className="btn btn-ghost small" onClick={show}>
      Status bekijken
    </button>
  );
  if (pending) return <p className="small muted" role="status">Meteen een snapshot naar media sturen…</p>;
  if (data)
    return (
      <div className="info-box small" role="status">
        <Badge tone="good">gelukt</Badge> Snapshot <code>{data.id}</code> ({sizeText(data.size)}) staat op media. {more}
      </div>
    );
  if (error)
    return (
      <div role="status">
        <p className="small">
          <Badge tone="warn">mislukt</Badge> De snapshot naar media lukte niet. Controleer URL, token en wachtzin, en
          aan de kant van media de rechten op de map. {more}
        </p>
        <ErrorBox error={error} />
      </div>
    );
  return null;
}

function GroupCard({ group }: { group: Group }) {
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
      const t = TESTS[group.id];
      const value = (key: string) => {
        const v = draft[key];
        return typeof v === "string" || typeof v === "number" ? v : null;
      };
      return api.post<{ ok: boolean; message: string }>(
        t.path,
        Object.fromEntries(Object.entries(t.body).map(([name, key]) => [name, value(key)])),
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
    <Card title={group.label}>
      {INTRO[group.id] && <p className="muted small">{INTRO[group.id]}</p>}
      <form className="form" onSubmit={submit}>
        {group.fields.map((f) => {
          const src = SOURCE[f.source];
          const head = (
            <span>
              {f.label} <Badge tone={src.tone}>{src.label}</Badge>
            </span>
          );
          const clear =
            f.source === "vaultx" || f.source === "onleesbaar" ? (
              <button
                type="button"
                className="btn btn-ghost small"
                onClick={() => save.mutate({ clear: [f.key] })}
                disabled={save.isPending}
                title={`Terug naar ${f.env_name}`}
              >
                Wissen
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
                  />{" "}
                  aan
                  {clear}
                </label>
                {f.help && <small className="muted">{f.help}</small>}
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
                      {o.label}
                    </option>
                  ))}
                </select>
                <small className="muted">
                  {f.help} Fallback: <code>{f.env_name}</code>.
                  {f.updated_at && ` Gewijzigd ${formatDate(f.updated_at)}.`}{" "}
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
                      ? "niet te lezen met deze VAULTX_SECRET_KEY: vul opnieuw in"
                      : f.is_set
                        ? `ingesteld${f.hint ? ` (${f.hint})` : ""}; leeg laten = ongewijzigd`
                        : "nog niet ingesteld"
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
                  "De bewaarde waarde gaat niet open met deze VAULTX_SECRET_KEY (sleutel veranderd?): vul ze opnieuw in of kies Wissen. "}
                {f.help} Fallback: <code>{f.env_name}</code>.
                {f.updated_at && ` Gewijzigd ${formatDate(f.updated_at)}.`}{" "}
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
              {test.isPending ? "Bezig…" : TESTS[group.id].label}
            </button>
          )}
          <button
            type="submit"
            className="btn btn-primary"
            disabled={!changed || save.isPending}
          >
            {save.isPending ? "Bezig…" : "Opslaan"}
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
          <Badge>uit</Badge>
        ) : c.last_sync_status === "error" ? (
          <Badge tone="bad">fout</Badge>
        ) : c.last_sync_status === "ok" ? (
          <Badge tone="good">ok</Badge>
        ) : (
          <Badge>nog niet gesynchroniseerd</Badge>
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
            {test.isPending ? "Bezig…" : "Verbinding testen"}
          </button>
          <button
            className="btn small"
            onClick={() => sync.mutate()}
            disabled={sync.isPending}
          >
            {sync.isPending ? "Bezig…" : "Nu opnieuw uitlezen"}
          </button>
        </div>
      </td>
    </tr>
  );
}

function NpmCard() {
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
          VaultX leest de proxy hosts uit NPM voor de catalogus en de
          SSO-migratie, en zet er op jouw vraag Authentik-bescherming op. Het
          wachtwoord staat versleuteld in de database; instellingen per
          koppeling wijzig je op de pagina van de koppeling.
        </p>
        <NpmAccountHint />
        <ErrorBox error={q.error} />
        {q.data && !conns.length && <Empty>Nog geen NPM-koppeling.</Empty>}
        {conns.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Koppeling</th>
                  <th>Beheer-URL</th>
                  <th>NPM-account</th>
                  <th>Status</th>
                  <th><span className="sr-only">Acties</span></th>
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
            ? "Nog een NPM koppelen"
            : "NPM koppelen en catalogus vullen"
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
  const qc = useQueryClient();
  const check = useMutation({
    mutationFn: () => api.post<VerifyReport>("/api/v1/media-sync/verify", {}),
    onSettled: () => void qc.invalidateQueries({ queryKey: ["media-sync"] }),
  });
  const at = h.last_verify_at ?? null;
  const old = at !== null && Date.now() - new Date(at).getTime() > VERIFY_MAX_AGE_HOURS * 3_600_000;
  const badge =
    at === null ? (
      <Badge tone="warn">nooit gecontroleerd</Badge>
    ) : h.last_verify_level === "fail" ? (
      <Badge tone="bad">controle mislukt</Badge>
    ) : h.last_verify_level === "warn" ? (
      <Badge tone="warn">met opmerkingen</Badge>
    ) : old ? (
      <Badge tone="warn">controle te oud</Badge>
    ) : (
      <Badge tone="good">snapshot werkt</Badge>
    );
  return (
    <div className="small media-verify">
      <p>
        Controle: {badge}{" "}
        {at === null
          ? "VaultX heeft nog geen snapshot van media gehaald en geopend."
          : `laatste controle ${formatDate(at)}.`}
        {h.last_verify_level && h.last_verify_level !== "ok" && h.last_verify_error && (
          <span className="muted"> {h.last_verify_error}</span>
        )}
        {old && h.last_verify_level === "ok" && (
          <span className="muted"> Draait de timer <code>vaultx-media-verify.timer</code> nog?</span>
        )}
      </p>
      <p className="muted">
        Een controle haalt de nieuwste snapshot van media, opent hem met de wachtzin en legt de aantallen
        naast deze VaultX. Er verandert niets.
      </p>
      <ErrorBox error={check.error} />
      {check.data && (
        <div role="status" aria-label="Uitkomst van de controle">
          <ul className="media-verify-findings">
            {check.data.findings.map((f, i) => (
              <li key={i}>
                <Badge tone={f.level === "fail" ? "bad" : f.level === "warn" ? "warn" : f.level === "ok" ? "good" : "info"}>
                  {f.level === "fail" ? "fout" : f.level === "warn" ? "let op" : f.level === "ok" ? "ok" : "info"}
                </Badge>{" "}
                {f.message}
              </li>
            ))}
          </ul>
        </div>
      )}
      <button className="btn" disabled={check.isPending} onClick={() => check.mutate()}>
        {check.isPending ? "Bezig met controleren…" : "Nu controleren"}
      </button>
    </div>
  );
}

/** Op tijd, achter of mislukt, uit de stand die VaultX zelf bijhoudt (zonder media te vragen). */
function MediaHealth({ h }: { h: NonNullable<MediaStatus["health"]> }) {
  const age =
    h.age_hours === null
      ? "nog geen gelukte snapshot"
      : h.age_hours < 1
        ? "laatste gelukte snapshot minder dan een uur geleden"
        : `laatste gelukte snapshot ${Math.round(h.age_hours)} uur geleden`;
  const badge =
    h.last_ok === false ? (
      <Badge tone="bad">mislukt</Badge>
    ) : h.stale ? (
      <Badge tone="warn">achter</Badge>
    ) : h.last_ok ? (
      <Badge tone="good">op tijd</Badge>
    ) : null;
  const size = h.size_bytes == null ? null : sizeText(h.size_bytes);
  return (
    <div className="small">
      {badge} {age}
      {size && <> ({size})</>}.{" "}
      {h.too_big && <Badge tone="warn">groot: kijk naar grote bijlagen</Badge>}
      {h.last_ok === false && h.last_error && <div className="muted">Laatste fout: {h.last_error}</div>}
    </div>
  );
}

/** "20261208T031500Z" als datum in de tijdzone van de browser; een ander id blijft zoals het is. */
function snapshotWhen(id: string): string {
  const m = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z$/.exec(id);
  if (!m) return id;
  return formatDate(new Date(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6])).toISOString());
}

const KEPT: Record<string, string> = {
  laatste: "laatste",
  week: "week",
  maand: "maand",
  alles: "opruimen uit",
  onbekend: "ander formaat",
};

/** Wat de laatste gelukte push op media opruimde (uit de audit, zonder media te vragen). */
function pruneText(last: MediaStatus["last"]): string | null {
  if (!last || last.outcome !== "success") return null;
  const d = last.details;
  if (d.prune_unsupported) return "Bij de laatste push niets opgeruimd: media kent DELETE /snapshots/{id} nog niet.";
  if (typeof d.prune_error === "string") return `Opruimen bij de laatste push mislukt: ${d.prune_error}`;
  if (typeof d.pruned !== "number") return null;
  if (d.pruned === 0) return "Bij de laatste push hoefde er niets opgeruimd te worden.";
  const ids = Array.isArray(d.pruned_ids) ? (d.pruned_ids as string[]) : [];
  const span =
    ids.length > 1
      ? ` (van ${snapshotWhen(ids[ids.length - 1])} tot ${snapshotWhen(ids[0])})`
      : ids.length === 1
        ? ` (${snapshotWhen(ids[0])})`
        : "";
  return `Bij de laatste push opgeruimd: ${d.pruned} oudere snapshot(s)${span}.`;
}

/** De snapshots op media met waarom elk blijft (backlog 105). */
function MediaSnapshots({ s }: { s: MediaStatus }) {
  const list = s.snapshots ?? [];
  const total = s.snapshot_count ?? list.length;
  const r = s.retention;
  const pruned = pruneText(s.last);
  return (
    <>
      {pruned && <p className="muted small">{pruned}</p>}
      <details className="media-snapshots">
        <summary className="small">
          {total} snapshot(s) op media, nieuwste {list[0] ? snapshotWhen(list[0].id) : "-"}
        </summary>
        {r && (
          <p className="muted small">
            {r.keep_last <= 0
              ? "Opruimen staat uit (VAULTX_MEDIA_SYNC_KEEP_LAST=0): alles blijft op media."
              : `VaultX houdt de laatste ${r.keep_last}, de nieuwste van elke week (${r.weekly} weken) en van elke maand (${r.monthly} maanden). De rest gaat weg bij de volgende push.`}
          </p>
        )}
        {list.length > 0 && (
          <div className="table-wrap">
            <table className="small">
              <thead>
                <tr>
                  <th>Snapshot</th>
                  <th>Grootte</th>
                  <th>Bewaard als</th>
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
                        <span className="muted">weg bij de volgende push</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {total > list.length && <p className="muted small">En nog {total - list.length} oudere.</p>}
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
  return (
    <p className="small" role="status">
      <Badge tone="good">teruggezet</Badge> {r.vault_accounts ?? 0} kluis(en), {r.vault_ciphers ?? 0} item(s),{" "}
      {r.vault_notes ?? 0} notitie(s). Log opnieuw in op je kluis met je master password.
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
      <summary>Terugzetten in deze VaultX…</summary>
      <p className="muted small">
        Deze VaultX heeft nog geen enkele kluis, dus je kan hier een snapshot van media terugzetten. Je opent
        daarna alles met hetzelfde master password als voordien.
      </p>
      <label className="field">
        <span>Snapshot</span>
        <select value={snapshot} onChange={(e) => setSnapshot(e.target.value)}>
          {snapshots.map((x) => (
            <option key={x.id} value={x.id}>
              {x.id} ({Math.round(x.size / 1024)} kB)
            </option>
          ))}
        </select>
      </label>
      {head.isLoading && <p className="muted small">Kop van de snapshot ophalen…</p>}
      <ErrorBox error={head.error} />
      {head.data && (
        <div className="small media-snapshot-head">
          <p>
            Gemaakt {formatDate(head.data.created_at)} op <code>{head.data.instance ?? "?"}</code> (VaultX{" "}
            {head.data.vaultx_version ?? "?"}, schema <code>{head.data.schema ?? "?"}</code>):{" "}
            {head.data.users ?? 0} kluis(en), {head.data.items ?? 0} item(s), {head.data.notes ?? 0} notitie(s).
          </p>
          {wrongSchema && (
            <div className="warn-box" role="alert">
              Deze snapshot heeft databaseschema <code>{head.data.schema}</code>, deze VaultX{" "}
              <code>{head.data.current_schema}</code>. Zet eerst met ClusterForge de VaultX-versie{" "}
              {head.data.vaultx_version} neer en zet dan terug.
            </div>
          )}
        </div>
      )}
      <label className="field">
        <span>Typ TERUGZETTEN om te bevestigen</span>
        <input value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />
      </label>
      <ErrorBox error={restore.error} />
      <button
        className="btn btn-danger"
        disabled={confirm !== "TERUGZETTEN" || wrongSchema || restore.isPending}
        onClick={() => restore.mutate()}
      >
        {restore.isPending ? "Bezig…" : "Terugzetten"}
      </button>
    </details>
  );
}

/** Sync met media: laatste snapshot, nu versturen en de viewer om te testen. */
function MediaSyncCard() {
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
    <Card id={MEDIA_CARD_ID} title="Snapshots op media">
      {!s.configured ? (
        <p className="muted small">Vul hierboven de URL, het token en de wachtzin in om snapshots naar media te sturen.</p>
      ) : (
        <>
          <p className="small">
            {s.last ? (
              <>
                Laatste keer: {formatDate(s.last.at)}{" "}
                {s.last.outcome === "success" ? <Badge tone="good">gelukt</Badge> : <Badge tone="warn">mislukt</Badge>}
              </>
            ) : (
              "Nog geen snapshot verstuurd."
            )}{" "}
            {s.interval_hours > 0 ? `Automatisch om de ${s.interval_hours} uur.` : "Enkel met de knop."}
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
              <Badge tone="good">gelukt</Badge> Snapshot <code>{push.data.id}</code> ({sizeText(push.data.size)}) staat op media.
            </p>
          )}
          <div className="row">
            <button className="btn" disabled={push.isPending} onClick={() => push.mutate()}>
              {push.isPending ? "Bezig…" : "Nu naar media sturen"}
            </button>
            <a className="btn btn-ghost" href="/api/v1/media-sync/viewer">
              Viewer downloaden
            </a>
          </div>
          <p className="muted small">
            VaultX helemaal kwijt? Stappen om alles terug te zetten: <code>docs/runbook-herstel-media.md</code>.
          </p>
        </>
      )}
    </Card>
  );
}

export function IntegrationsPage() {
  const q = useQuery({
    queryKey: ["integrations"],
    queryFn: () => api.get<{ groups: Group[] }>("/api/v1/integrations"),
  });
  const mediaOn = usePluginOn("media-sync");
  return (
    <>
      <PageHeader
        title="Integraties"
        subtitle="Koppelingen van VaultX met andere diensten. Wat je hier instelt, staat versleuteld in de database en geldt meteen op alle nodes; zonder waarde hier geldt de env-variabele."
      />
      <ErrorBox error={q.error} />
      {q.isLoading && <Loading />}
      {q.data?.groups.map((g) => (
        <GroupCard key={g.id} group={g} />
      ))}
      {mediaOn && <MediaSyncCard />}
      <NpmCard />
      <Card title="Andere koppelingen">
        <p className="muted small">
          ClusterForge en dashboards gebruiken een API-sleutel die je maakt op
          je eigen accountpagina (klik op je naam linksonder).
        </p>
      </Card>
    </>
  );
}
