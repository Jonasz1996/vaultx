// NPM volledig beheren: proxy hosts, redirects, 404-hosts, streams, access lists en certificaten.
// Elke wijziging gaat via een voorbeeld (wat VaultX zou doen, met controles) en wordt daarna
// uitgevoerd met controle en rollback door de backend (services/npm_manage.py).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type ReactNode, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { api } from "../api/client";
import { canManageOrg, useMe } from "../api/hooks";
import type { NpmConnection, ProbeResult } from "../api/types";
import { MAINTENANCE_BLOCK, MaintenanceBadge, MaintenanceDialog } from "../components/npmMaintenance";
import { ChangeStatusBadge } from "../components/npmProtection";
import { Badge, Card, Empty, ErrorBox, Loading, Modal, PageHeader } from "../components/ui";
import { formatDate, relative } from "../format";
import { t as tx, useT } from "../i18n";
import { HardeningCard } from "./npmHardening";
import { type HardeningInfo, candidates } from "./npmHardeningModel";

export type Kind = "proxy_host" | "redirection_host" | "dead_host" | "stream" | "access_list" | "certificate";
type Action = "create" | "update" | "delete" | "enable" | "disable" | "renew" | "upload";
type Data = Record<string, unknown>;

export interface Row extends Data {
  id: number;
  label: string;
  modified_on?: string;
  enabled?: boolean;
  nginx_online?: boolean | null;
  nginx_err?: string | null;
  domain_names?: string[];
  certificate_id?: number;
  managed_blocks?: string[];
  vaultx_published?: boolean;
  vaultx_protected?: boolean;
  used_by?: string[];
  hardening?: HardeningInfo;
}

export type Overview = Record<Kind, Row[]>;

interface Check {
  code: string;
  level: "block" | "warn" | "info";
  message: string;
}

export interface Plan {
  kind: Kind;
  action: Action;
  npm_id: number | null;
  label: string;
  modified_on: string | null;
  can_apply: boolean;
  checks: Check[];
  steps: string[];
  changes: { field: string; before: unknown; after: unknown }[];
  expect: string | null;
  probe_url: string | null;
  certificate_check: { cn: string | null; issuer: string | null; valid_to: string | null } | null;
}

export interface ManageChange {
  id: string;
  object_type: Kind;
  npm_id: number;
  domain: string;
  action: string;
  status: string;
  verified: boolean;
  actor_label: string | null;
  message: string | null;
  nginx_error: string | null;
  before: Data;
  after: { object?: Data; changes?: Plan["changes"]; steps?: string[] } | null;
  probe_before: ProbeResult | null;
  probe_after: ProbeResult | null;
  created_at: string;
  finished_at: string | null;
}

interface DnsProvider {
  id: string;
  name: string | null;
  credentials: string | null;
}

const KINDS: { key: Kind; tab: string; one: string; nieuw: string }[] = [
  { key: "proxy_host", tab: "Proxy hosts", one: "proxy host", get nieuw() { return tx("npmUi.npmManage.newProxyHost"); } },
  { key: "redirection_host", tab: "Redirects", one: "redirection host", get nieuw() { return tx("npmUi.npmManage.newRedirect"); } },
  { key: "dead_host", tab: "404-hosts", one: "404-host", get nieuw() { return tx("npmUi.npmManage.new404Host"); } },
  { key: "stream", tab: "Streams", one: "stream", get nieuw() { return tx("npmUi.npmManage.newStream"); } },
  { key: "access_list", tab: "Access lists", one: "access list", get nieuw() { return tx("npmUi.npmManage.newAccessList"); } },
  { key: "certificate", get tab() { return tx("npmUi.npmManage.certificates"); }, get one() { return tx("npmUi.npmManage.certificate"); }, get nieuw() { return tx("npmUi.npmManage.newCertificate"); } },
];
const kindInfo = (k: Kind) => KINDS.find((x) => x.key === k)!;

export const manageActionLabels: Record<string, string> = {
  get create() { return tx("npmUi.npmManage.create"); },
  get update() { return tx("npmUi.npmManage.edit"); },
  get delete() { return tx("npmUi.npmManage.delete"); },
  get enable() { return tx("npmUi.npmManage.turnOn"); },
  get disable() { return tx("npmUi.npmManage.turnOff"); },
  get renew() { return tx("npmUi.npmManage.renew"); },
  get upload() { return tx("npmUi.npmManage.newFile"); },
};

const FIELD_LABELS: Record<string, string> = {
  get domain_names() { return tx("npmUi.npmManage.domainNames"); },
  get forward_scheme() { return tx("npmUi.npmManage.scheme"); },
  get forward_host() { return tx("npmUi.npmManage.targetHost"); },
  get forward_port() { return tx("npmUi.npmManage.targetPort"); },
  get certificate_id() { return tx("npmUi.npmManage.certificate2"); },
  ssl_forced: "Force SSL",
  hsts_enabled: "HSTS",
  get hsts_subdomains() { return tx("npmUi.npmManage.hstsSubdomains"); },
  get trust_forwarded_proto() { return tx("npmUi.npmManage.trustProto"); },
  http2_support: "HTTP/2",
  block_exploits: "Block common exploits",
  caching_enabled: "Cache",
  allow_websocket_upgrade: "Websockets",
  access_list_id: "Access list",
  advanced_config: "Advanced",
  locations: "Custom locations",
  forward_http_code: "HTTP-code",
  get forward_domain_name() { return tx("npmUi.npmManage.targetDomain"); },
  get preserve_path() { return tx("npmUi.npmManage.keepPath"); },
  get incoming_port() { return tx("npmUi.npmManage.incomingPort"); },
  get forwarding_host() { return tx("npmUi.npmManage.targetHost"); },
  get forwarding_port() { return tx("npmUi.npmManage.targetPort"); },
  tcp_forwarding: "TCP",
  udp_forwarding: "UDP",
  get name() { return tx("npmUi.npmManage.name"); },
  satisfy_any: "Satisfy Any",
  get pass_auth() { return tx("npmUi.npmManage.passAuth"); },
  get items() { return tx("npmUi.npmManage.users"); },
  get clients() { return tx("npmUi.npmManage.addresses"); },
  get provider() { return tx("npmUi.npmManage.kind"); },
  get nice_name() { return tx("npmUi.npmManage.name"); },
  get meta() { return tx("npmUi.npmManage.options"); },
};

// ---------------------------------------------------------------- pagina

export function NpmManagePage() {
  const { orgId = "", connId = "" } = useParams();
  const { data: me } = useMe();
  const qc = useQueryClient();
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") ?? "proxy_host") as Kind | "journal" | "beveiliging";
  const base = `/api/v1/organizations/${orgId}/npm-connections/${connId}`;
  const mbase = `${base}/manage`;
  const manage = canManageOrg(me, orgId);
  const [editor, setEditor] = useState<EditorState | null>(null);
  const [maintain, setMaintain] = useState<Row | null>(null);

  const conn = useQuery({ queryKey: ["npm-conn", connId], queryFn: () => api.get<NpmConnection>(base) });
  const overview = useQuery({
    queryKey: ["npm-manage", connId],
    queryFn: () => api.get<Overview>(mbase),
    enabled: manage,
    refetchOnWindowFocus: false,
  });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["npm-manage", connId] });
    void qc.invalidateQueries({ queryKey: ["npm-manage-changes", connId] });
    void qc.invalidateQueries({ queryKey: ["npm-hosts", connId] });
    void qc.invalidateQueries({ queryKey: ["npm-changes", base] });
    void qc.invalidateQueries({ queryKey: ["catalog"] });
  };

  if (!manage)
    return (
      <div className="content">
        <ErrorBox error={new Error(tx("npmUi.npmManage.onlyAdministratorsOfTheOrganization"))} />
      </div>
    );
  if (conn.isLoading) return <Loading />;
  if (!conn.data) return <ErrorBox error={conn.error} />;
  const c = conn.data;
  const ov = overview.data;
  const write = c.write_enabled;
  const open = (state: EditorState) => setEditor(state);

  return (
    <>
      <PageHeader
        title={tx("npmUi.npmManage.manageNpmName", { name: c.name })}
        subtitle={
          <>
            <Link to="/npm">NPM</Link> · <Link to={`/npm/${orgId}/${connId}`}>{c.name}</Link> ·{" "}
            <span className="mono">{c.base_url}</span>
          </>
        }
        actions={
          <button className="btn" onClick={refresh} disabled={overview.isFetching}>
            {overview.isFetching ? tx("npmUi.npmManage.working") : tx("npmUi.npmManage.refresh")}
          </button>
        }
      />
      {!write && (
        <div className="warn-box">
          {tx("npmUi.npmManage.readOnlyTurnOn")} <strong>{tx("npmUi.npmManage.vaultxMayChange")}</strong> {tx("npmUi.npmManage.onThe")} <Link to={`/npm/${orgId}/${connId}`}>{tx("npmUi.npmManage.connection")}</Link>{tx("npmUi.npmManage.theNpmAccountThenNeeds")} <em>Manage</em> {tx("npmUi.npmManage.onHostsStreamsAccessLists")}
        </div>
      )}
      <div className="info-box small">
        {tx("npmUi.npmManage.everyChangeFirstShowsA")} <code>sub_filter</code> ({tx("npmUi.npmManage.cssTheme")}) {tx("npmUi.npmManage.or")} <code>add_header</code> {tx("npmUi.npmManage.inAdvancedAreKept")}
      </div>
      <nav className="page-tabs manage-tabs" aria-label={tx("npmUi.npmManage.partsOfNpm")}>
        {KINDS.map((k) => (
          <a
            key={k.key}
            href={`?tab=${k.key}`}
            className={tab === k.key ? "active" : undefined}
            onClick={(e) => {
              e.preventDefault();
              setParams({ tab: k.key });
            }}
          >
            {k.tab}
            {ov && <span className="muted small"> {ov[k.key].length}</span>}
          </a>
        ))}
        <a
          href="?tab=beveiliging"
          className={tab === "beveiliging" ? "active" : undefined}
          onClick={(e) => {
            e.preventDefault();
            setParams({ tab: "beveiliging" });
          }}
        >
          {tx("npmUi.npmManage.security")}
          {ov && <span className="muted small"> {candidates(ov.proxy_host).open.length}</span>}
        </a>
        <a
          href="?tab=journal"
          className={tab === "journal" ? "active" : undefined}
          onClick={(e) => {
            e.preventDefault();
            setParams({ tab: "journal" });
          }}
        >
          {tx("npmUi.npmManage.journal")}
        </a>
      </nav>
      <ErrorBox error={overview.error} />
      {tab === "journal" ? (
        <Card title={tx("npmUi.npmManage.changesThroughManageNpm")}>
          <ManageJournal
            mbase={mbase}
            connId={connId}
            onRestore={
              write
                ? (ch) =>
                    open({
                      kind: ch.object_type,
                      action: "create",
                      initial: restoreData(ch),
                      title: tx("npmUi.npmManage.createVAgain", { v: kindInfo(ch.object_type).one }),
                    })
                : undefined
            }
          />
        </Card>
      ) : overview.isLoading ? (
        <Loading />
      ) : !ov ? null : tab === "beveiliging" ? (
        <HardeningCard rows={ov.proxy_host} mbase={mbase} write={write} onDone={refresh} />
      ) : (
        <Card
          title={kindInfo(tab).tab}
          actions={
            write && (
              <button className="btn btn-primary" onClick={() => open({ kind: tab, action: "create", initial: {} })}>
                {kindInfo(tab).nieuw}
              </button>
            )
          }
        >
          <KindTable kind={tab} ov={ov} write={write} open={open} maintain={setMaintain} />
        </Card>
      )}
      {editor && ov && (
        <ManageDialog
          mbase={mbase}
          state={editor}
          ov={ov}
          onClose={() => setEditor(null)}
          onDone={refresh}
        />
      )}
      {maintain && (
        <MaintenanceDialog
          base={base}
          npmId={maintain.id}
          label={maintain.label}
          onClose={() => setMaintain(null)}
          onDone={refresh}
        />
      )}
    </>
  );
}

function restoreData(ch: ManageChange): Data {
  const data: Data = { ...ch.before };
  if (ch.object_type === "access_list" && Array.isArray(data.items))
    data.items = (data.items as Data[]).map((i) => ({ username: i.username, password: "" }));
  return data;
}

// ---------------------------------------------------------------- tabellen

interface EditorState {
  kind: Kind;
  action: Action;
  row?: Row;
  initial: Data;
  title?: string;
}

function certName(ov: Overview, id: unknown): string | null {
  if (!id) return null;
  return ov.certificate.find((c) => c.id === id)?.label ?? `#${String(id)}`;
}

function StatusBadges({ r }: { r: Row }) {
  return (
    <>
      {r.enabled === false && <Badge tone="bad">{tx("npmUi.npmManage.off")}</Badge>}
      {r.nginx_online === false && (
        <Badge tone="bad" title={r.nginx_err ?? ""}>
          {tx("npmUi.npmManage.nginxError")}
        </Badge>
      )}
      {r.vaultx_published && <Badge tone="info">{tx("npmUi.npmManage.publishedByVaultx")}</Badge>}
      {r.vaultx_protected && <Badge tone="info">{tx("npmUi.npmManage.authentikByVaultx")}</Badge>}
      {(r.managed_blocks ?? []).map((b) =>
        b === MAINTENANCE_BLOCK ? (
          <MaintenanceBadge key={b} />
        ) : (
          <Badge key={b} tone="info" title={tx("npmUi.npmManage.managedBlockInAdvancedVaultx")}>
            vaultx:{b}
          </Badge>
        ),
      )}
    </>
  );
}

function SslCell({ r, ov }: { r: Row; ov: Overview }) {
  const name = certName(ov, r.certificate_id);
  if (!name) return <Badge tone="warn">{tx("npmUi.npmManage.noTls")}</Badge>;
  return (
    <div className="stack">
      <span className="small">{name}</span>
      <div className="row wrap">
        {r.ssl_forced ? <Badge tone="good">Force SSL</Badge> : null}
        {r.http2_support ? <Badge>HTTP/2</Badge> : null}
        {r.hsts_enabled ? <Badge>HSTS{r.hsts_subdomains ? "+sub" : ""}</Badge> : null}
      </div>
    </div>
  );
}

function RowActions({
  kind,
  r,
  write,
  open,
  maintain,
}: {
  kind: Kind;
  r: Row;
  write: boolean;
  open: (s: EditorState) => void;
  maintain?: (r: Row) => void;
}) {
  const t = useT();
  if (!write) return null;
  const toggles = kind !== "access_list" && kind !== "certificate";
  return (
    <div className="row wrap">
      {kind !== "certificate" && (
        <button className="btn btn-ghost small" onClick={() => open({ kind, action: "update", row: r, initial: r })}>
          {tx("npmUi.npmManage.edit")}
        </button>
      )}
      {kind === "proxy_host" && maintain && (
        <button className="btn btn-ghost small" onClick={() => maintain(r)}>
          {t("npm.maintenance.action")}
        </button>
      )}
      {kind === "certificate" && r.provider === "letsencrypt" && (
        <button className="btn btn-ghost small" onClick={() => open({ kind, action: "renew", row: r, initial: {} })}>
          {tx("npmUi.npmManage.renew")}
        </button>
      )}
      {kind === "certificate" && r.provider === "other" && (
        <button className="btn btn-ghost small" onClick={() => open({ kind, action: "upload", row: r, initial: {} })}>
          {tx("npmUi.npmManage.newFile")}
        </button>
      )}
      {toggles && (
        <button
          className="btn btn-ghost small"
          onClick={() => open({ kind, action: r.enabled === false ? "enable" : "disable", row: r, initial: {} })}
        >
          {r.enabled === false ? tx("npmUi.npmManage.turnOn") : tx("npmUi.npmManage.turnOff")}
        </button>
      )}
      <button
        className="btn btn-ghost small btn-danger-text"
        onClick={() => open({ kind, action: "delete", row: r, initial: {} })}
      >
        {tx("npmUi.npmManage.delete")}
      </button>
    </div>
  );
}

function Domains({ r }: { r: Row }) {
  return (
    <div className="stack">
      {(r.domain_names ?? []).map((d) => (
        <span key={d} className="mono small">
          {d}
        </span>
      ))}
    </div>
  );
}

function KindTable({
  kind,
  ov,
  write,
  open,
  maintain,
}: {
  kind: Kind;
  ov: Overview;
  write: boolean;
  open: (s: EditorState) => void;
  maintain?: (r: Row) => void;
}) {
  const rows = ov[kind];
  if (!rows.length) return <Empty>{tx("npmUi.npmManage.nothingInNpmYet")}</Empty>;
  const actions = (r: Row) => <RowActions kind={kind} r={r} write={write} open={open} maintain={maintain} />;
  let head: ReactNode;
  let body: (r: Row) => ReactNode;
  if (kind === "proxy_host") {
    head = [tx("npmUi.npmManage.domains"), tx("npmUi.npmManage.target"), "TLS", tx("npmUi.npmManage.access"), tx("npmUi.npmManage.options"), ""];
    body = (r) => (
      <>
        <td>
          <Domains r={r} />
          <div className="row wrap small">
            <span className="muted">#{r.id}</span>
            <StatusBadges r={r} />
          </div>
        </td>
        <td className="mono small">
          {String(r.forward_scheme)}://{String(r.forward_host)}:{String(r.forward_port)}
          {Array.isArray(r.locations) && r.locations.length > 0 && (
            <div className="muted">+ {r.locations.length} custom location(s)</div>
          )}
        </td>
        <td>
          <SslCell r={r} ov={ov} />
        </td>
        <td className="small">
          {r.access_list_id ? (
            (ov.access_list.find((a) => a.id === r.access_list_id)?.label ?? `#${String(r.access_list_id)}`)
          ) : (
            <span className="muted">{tx("npmUi.npmManage.public")}</span>
          )}
        </td>
        <td>
          <div className="row wrap">
            {r.allow_websocket_upgrade ? <Badge>websockets</Badge> : null}
            {r.block_exploits ? <Badge>exploits</Badge> : null}
            {r.caching_enabled ? <Badge>cache</Badge> : null}
            {r.advanced_config ? <Badge tone="info">Advanced</Badge> : null}
          </div>
        </td>
        <td>{actions(r)}</td>
      </>
    );
  } else if (kind === "redirection_host") {
    head = [tx("npmUi.npmManage.domains"), tx("npmUi.npmManage.target"), "TLS", ""];
    body = (r) => (
      <>
        <td>
          <Domains r={r} />
          <div className="row wrap small">
            <StatusBadges r={r} />
          </div>
        </td>
        <td className="small">
          <span className="mono">
            {String(r.forward_http_code)} → {r.forward_scheme === "auto" ? "" : `${String(r.forward_scheme)}://`}
            {String(r.forward_domain_name)}
          </span>
          {r.preserve_path ? <div className="muted">{tx("npmUi.npmManage.keepPath2")}</div> : null}
        </td>
        <td>
          <SslCell r={r} ov={ov} />
        </td>
        <td>{actions(r)}</td>
      </>
    );
  } else if (kind === "dead_host") {
    head = [tx("npmUi.npmManage.domains"), "TLS", ""];
    body = (r) => (
      <>
        <td>
          <Domains r={r} />
          <div className="row wrap small">
            <StatusBadges r={r} />
          </div>
        </td>
        <td>
          <SslCell r={r} ov={ov} />
        </td>
        <td>{actions(r)}</td>
      </>
    );
  } else if (kind === "stream") {
    head = [tx("npmUi.npmManage.incoming"), tx("npmUi.npmManage.target"), "Protocol", ""];
    body = (r) => (
      <>
        <td className="mono">
          :{String(r.incoming_port)}
          <div className="row wrap small">
            <StatusBadges r={r} />
          </div>
        </td>
        <td className="mono small">
          {String(r.forwarding_host)}:{String(r.forwarding_port)}
        </td>
        <td>
          {r.tcp_forwarding ? <Badge>TCP</Badge> : null}
          {r.udp_forwarding ? <Badge>UDP</Badge> : null}
        </td>
        <td>{actions(r)}</td>
      </>
    );
  } else if (kind === "access_list") {
    head = [tx("npmUi.npmManage.name"), tx("npmUi.npmManage.users"), tx("npmUi.npmManage.addresses"), tx("npmUi.npmManage.usedBy"), ""];
    body = (r) => (
      <>
        <td>
          <strong>{r.label}</strong>
          <div className="row wrap small">
            {r.satisfy_any ? <Badge tone="warn">Satisfy Any</Badge> : <Badge>Satisfy All</Badge>}
            {r.pass_auth ? <Badge>{tx("npmUi.npmManage.passAuth2")}</Badge> : null}
          </div>
        </td>
        <td className="small">{((r.items as Data[]) ?? []).map((i) => String(i.username)).join(", ") || "—"}</td>
        <td className="small mono">
          {((r.clients as Data[]) ?? []).map((cl) => `${String(cl.directive)} ${String(cl.address)}`).join(", ") ||
            "—"}
        </td>
        <td className="small">{(r.used_by ?? []).join(", ") || <span className="muted">{tx("npmUi.npmManage.nothing")}</span>}</td>
        <td>{actions(r)}</td>
      </>
    );
  } else {
    head = [tx("npmUi.npmManage.name"), tx("npmUi.npmManage.domains"), tx("npmUi.npmManage.kind"), tx("npmUi.npmManage.expires"), tx("npmUi.npmManage.usedBy"), ""];
    body = (r) => (
      <>
        <td>
          <strong>{r.label}</strong>
        </td>
        <td>
          <Domains r={r} />
        </td>
        <td>{r.provider === "letsencrypt" ? "Let's Encrypt" : tx("npmUi.npmManage.ownCertificate")}</td>
        <td className="small">
          <Expiry value={r.expires_on as string | undefined} />
        </td>
        <td className="small">{(r.used_by ?? []).join(", ") || <span className="muted">{tx("npmUi.npmManage.nothing")}</span>}</td>
        <td>{actions(r)}</td>
      </>
    );
  }
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {(head as string[]).map((h, i) => (
              <th key={i}>{h}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id} className={r.enabled === false ? "dim" : undefined}>
              {body(r)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Expiry({ value }: { value?: string }) {
  if (!value) return <span className="muted">—</span>;
  const days = Math.round((new Date(value.replace(" ", "T") + "Z").getTime() - Date.now()) / 86_400_000);
  const tone = days < 0 ? "bad" : days < 21 ? "warn" : "good";
  return (
    <>
      {value.slice(0, 10)}{" "}
      <Badge tone={tone}>{days < 0 ? "vervallen" : tx("npmUi.npmManage.daysDaysLeft", { days })}</Badge>
    </>
  );
}

// ---------------------------------------------------------------- dialoog: formulier → voorbeeld → resultaat

function ManageDialog({
  mbase,
  state,
  ov,
  onClose,
  onDone,
}: {
  mbase: string;
  state: EditorState;
  ov: Overview;
  onClose: () => void;
  onDone: () => void;
}) {
  const { kind, action, row } = state;
  const needsForm = action === "create" || action === "update" || action === "upload";
  const [data, setData] = useState<Data>(() => formData(kind, action, state.initial));
  const [step, setStep] = useState<"form" | "preview">(needsForm ? "form" : "preview");
  const [confirmRemovals, setConfirmRemovals] = useState(false);
  const [verify, setVerify] = useState(true);
  const request = () => ({
    action,
    npm_id: row?.id ?? null,
    data: needsForm ? cleanData(kind, action, data) : {},
    confirm_removals: confirmRemovals,
  });
  const plan = useQuery({
    queryKey: ["npm-manage-plan", kind, action, row?.id, JSON.stringify(request())],
    queryFn: () => api.post<Plan>(`${mbase}/${kind}/preview`, request()),
    enabled: step === "preview",
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const apply = useMutation({
    mutationFn: (p: Plan) =>
      api.post<ManageChange>(`${mbase}/${kind}/apply`, {
        ...request(),
        expected_modified_on: p.modified_on,
        verify: verify && p.probe_url !== null,
      }),
    onSettled: onDone,
  });
  const info = kindInfo(kind);
  const title =
    state.title ??
    (action === "create" ? info.nieuw : `${manageActionLabels[action]}: ${row?.label ?? info.one}`);

  let body: ReactNode;
  if (apply.data) {
    body = (
      <>
        <ManageResult change={apply.data} />
        <div className="form-actions">
          <button className="btn" onClick={onClose}>
            {tx("npmUi.npmManage.close")}
          </button>
        </div>
      </>
    );
  } else if (step === "form") {
    body = (
      <form
        className="form"
        onSubmit={(e) => {
          e.preventDefault();
          setStep("preview");
        }}
      >
        <KindForm kind={kind} action={action} data={data} set={setData} ov={ov} row={row} mbase={mbase} />
        <div className="form-actions row">
          <button type="button" className="btn" onClick={onClose}>
            {tx("npmUi.npmManage.cancel")}
          </button>
          <button type="submit" className="btn btn-primary">
            {tx("npmUi.npmManage.preview")}
          </button>
        </div>
      </form>
    );
  } else if (plan.isLoading) {
    body = <Loading />;
  } else if (!plan.data) {
    body = (
      <>
        <ErrorBox error={plan.error} />
        <div className="form-actions row">
          {needsForm && (
            <button className="btn" onClick={() => setStep("form")}>
              {tx("npmUi.npmManage.backToTheForm")}
            </button>
          )}
          <button className="btn" onClick={onClose}>
            {tx("npmUi.npmManage.close")}
          </button>
        </div>
      </>
    );
  } else {
    const p = plan.data;
    const canVerify = p.probe_url !== null;
    const removals = p.checks.some((c) => c.code.startsWith("removes_"));
    body = (
      <div className="form">
        {p.checks.length > 0 && (
          <ul className="checks">
            {p.checks.map((c, i) => (
              <li key={`${c.code}-${i}`} className={`check-${c.level}`} title={c.code}>
                {c.message}
              </li>
            ))}
          </ul>
        )}
        {removals && (
          <label className="check warn-box">
            <input type="checkbox" checked={confirmRemovals} onChange={(e) => setConfirmRemovals(e.target.checked)} />
            <span>{tx("npmUi.npmManage.protectedRulesMayGoI")}</span>
          </label>
        )}
        {p.steps.length > 0 && (
          <div>
            <strong>{tx("npmUi.npmManage.whatVaultxDoesInNpm")}</strong>
            <ol className="steps">
              {p.steps.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ol>
          </div>
        )}
        {p.certificate_check && (
          <dl className="kv">
            <dt>{tx("npmUi.npmManage.certificate2")}</dt>
            <dd>{p.certificate_check.cn}</dd>
            <dt>{tx("npmUi.npmManage.issuer")}</dt>
            <dd>{p.certificate_check.issuer}</dd>
            <dt>{tx("npmUi.npmManage.validUntil")}</dt>
            <dd>{p.certificate_check.valid_to}</dd>
          </dl>
        )}
        {p.changes.length > 0 && <ChangesTable changes={p.changes} />}
        {p.can_apply && p.expect && (
          <label className="check">
            <input
              type="checkbox"
              checked={verify && canVerify}
              disabled={!canVerify}
              onChange={(e) => setVerify(e.target.checked)}
            />
            <span>
              {tx("npmUi.npmManage.checkExpected")} {p.expect}{tx("npmUi.npmManage.andRollBackOnAn")}{" "}
              {canVerify ? (
                <span className="muted small mono">{p.probe_url}</span>
              ) : (
                <span className="muted small">{tx("npmUi.npmManage.notPossibleForThisHost")}</span>
              )}
            </span>
          </label>
        )}
        <ErrorBox error={apply.error} />
        <div className="form-actions row">
          {needsForm && (
            <button className="btn" onClick={() => setStep("form")} disabled={apply.isPending}>
              {tx("npmUi.npmManage.backToTheForm")}
            </button>
          )}
          <button className="btn" onClick={onClose}>
            {tx("npmUi.npmManage.cancel")}
          </button>
          <button
            className={action === "delete" || action === "disable" ? "btn btn-danger" : "btn btn-primary"}
            disabled={!p.can_apply || apply.isPending}
            onClick={() => apply.mutate(p)}
          >
            {apply.isPending ? tx("npmUi.npmManage.workingPleaseWait") : action === "update" ? tx("npmUi.npmManage.save") : manageActionLabels[action]}
          </button>
        </div>
      </div>
    );
  }
  return (
    <Modal title={title} open onClose={onClose} wide>
      {body}
    </Modal>
  );
}

function show(v: unknown): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "boolean") return v ? tx("npmUi.npmManage.on") : tx("npmUi.npmManage.off");
  if (typeof v === "string") return v;
  return JSON.stringify(v, null, 2);
}

function ChangesTable({ changes }: { changes: Plan["changes"] }) {
  return (
    <div className="table-wrap">
      <table className="changes-table">
        <thead>
          <tr>
            <th>{tx("npmUi.npmManage.field")}</th>
            <th>{tx("npmUi.npmManage.nowInNpm")}</th>
            <th>{tx("npmUi.npmManage.afterTheChange")}</th>
          </tr>
        </thead>
        <tbody>
          {changes.map((c) => (
            <tr key={c.field}>
              <td>{FIELD_LABELS[c.field] ?? c.field}</td>
              <td>
                <pre className="cell-pre">{show(c.before)}</pre>
              </td>
              <td>
                <pre className="cell-pre">{show(c.after)}</pre>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ManageResult({ change }: { change: ManageChange }) {
  const box = change.status === "applied" ? "good-box" : change.status === "refused" ? "info-box" : "warn-box";
  const probe = (label: string, p: ProbeResult | null) =>
    p && (
      <>
        <dt>{label}</dt>
        <dd>
          <span>{p.summary}</span>
          <span className="muted small mono">{p.url}</span>
        </dd>
      </>
    );
  return (
    <div className="form">
      <div className={change.status === "rollback_failed" ? "error-box" : box}>
        <ChangeStatusBadge status={change.status} /> {change.message}
      </div>
      <dl className="kv">
        {probe(tx("npmUi.npmManage.checkBefore"), change.probe_before)}
        {probe(tx("npmUi.npmManage.checkAfter"), change.probe_after)}
        {change.nginx_error && (
          <>
            <dt>{tx("npmUi.npmManage.nginxError")}</dt>
            <dd className="mono small">{change.nginx_error}</dd>
          </>
        )}
      </dl>
    </div>
  );
}

// ---------------------------------------------------------------- formulieren

const lines = (v: unknown) =>
  String(v ?? "")
    .split(/[\s,]+/)
    .map((s) => s.trim())
    .filter(Boolean);

function formData(kind: Kind, action: Action, initial: Data): Data {
  const d: Data = { ...initial };
  if (kind === "access_list") {
    d.items = ((initial.items as Data[]) ?? []).map((i) => ({ username: i.username, password: "" }));
    d.clients = ((initial.clients as Data[]) ?? []).map((c) => ({ address: c.address, directive: c.directive }));
  }
  if (kind === "proxy_host")
    d.locations = ((initial.locations as Data[]) ?? []).map((l) => ({
      id: l.id,
      path: l.path,
      forward_scheme: l.forward_scheme ?? "http",
      forward_host: l.forward_host ?? "",
      forward_port: l.forward_port ?? 80,
      forward_path: l.forward_path ?? "",
      advanced_config: l.advanced_config ?? "",
    }));
  if (Array.isArray(initial.domain_names)) d.domain_names_text = (initial.domain_names as string[]).join("\n");
  if (action === "create" && Object.keys(initial).length === 0) {
    if (kind === "proxy_host")
      Object.assign(d, { forward_scheme: "http", block_exploits: true, allow_websocket_upgrade: true });
    if (kind === "redirection_host")
      Object.assign(d, { forward_scheme: "auto", forward_http_code: 301, preserve_path: true, block_exploits: true });
    if (kind === "stream") Object.assign(d, { tcp_forwarding: true });
    if (kind === "certificate") Object.assign(d, { provider: "letsencrypt", key_type: "rsa" });
  }
  return d;
}

const FIELDS: Record<Kind, string[]> = {
  proxy_host: [
    "forward_scheme",
    "forward_host",
    "forward_port",
    "certificate_id",
    "ssl_forced",
    "hsts_enabled",
    "hsts_subdomains",
    "trust_forwarded_proto",
    "http2_support",
    "block_exploits",
    "caching_enabled",
    "allow_websocket_upgrade",
    "access_list_id",
    "advanced_config",
    "locations",
  ],
  redirection_host: [
    "forward_scheme",
    "forward_http_code",
    "forward_domain_name",
    "preserve_path",
    "certificate_id",
    "ssl_forced",
    "hsts_enabled",
    "hsts_subdomains",
    "http2_support",
    "block_exploits",
    "advanced_config",
  ],
  dead_host: ["certificate_id", "ssl_forced", "hsts_enabled", "hsts_subdomains", "http2_support", "advanced_config"],
  stream: ["incoming_port", "forwarding_host", "forwarding_port", "tcp_forwarding", "udp_forwarding"],
  access_list: ["name", "satisfy_any", "pass_auth", "items", "clients"],
  certificate: [
    "provider",
    "nice_name",
    "dns_challenge",
    "dns_provider",
    "dns_provider_credentials",
    "propagation_seconds",
    "key_type",
    "certificate",
    "certificate_key",
    "intermediate_certificate",
  ],
};
const NUMBERS = new Set([
  "forward_port",
  "forward_http_code",
  "incoming_port",
  "forwarding_port",
  "certificate_id",
  "access_list_id",
  "propagation_seconds",
]);

function cleanData(kind: Kind, action: Action, d: Data): Data {
  const out: Data = {};
  for (const f of FIELDS[kind]) {
    if (!(f in d) || d[f] === undefined) continue;
    let v = d[f];
    if (NUMBERS.has(f)) {
      if (v === "" || v === null) {
        if (f === "certificate_id" || f === "access_list_id") v = 0;
        else continue;
      } else v = Number(v);
    }
    if (f === "locations")
      v = (v as Data[]).map((l) => {
        const loc: Data = {
          path: l.path,
          forward_scheme: l.forward_scheme,
          forward_host: l.forward_host,
          forward_port: Number(l.forward_port),
          advanced_config: l.advanced_config ?? "",
        };
        if (l.id) loc.id = l.id;
        if (l.forward_path) loc.forward_path = l.forward_path;
        return loc;
      });
    if (f === "items") v = (v as Data[]).filter((i) => String(i.username ?? "").trim());
    if (f === "clients") v = (v as Data[]).filter((c) => String(c.address ?? "").trim());
    out[f] = v;
  }
  if (kind !== "stream" && kind !== "access_list" && "domain_names_text" in d)
    out.domain_names = lines(d.domain_names_text);
  if (kind === "certificate") {
    if (action === "upload") {
      for (const k of Object.keys(out))
        if (!["certificate", "certificate_key", "intermediate_certificate"].includes(k)) delete out[k];
    } else if (out.provider === "letsencrypt") {
      delete out.certificate;
      delete out.certificate_key;
      delete out.intermediate_certificate;
      if (!out.dns_challenge) {
        delete out.dns_provider;
        delete out.dns_provider_credentials;
        delete out.propagation_seconds;
      }
    } else {
      delete out.domain_names;
      delete out.dns_challenge;
      delete out.dns_provider;
      delete out.dns_provider_credentials;
      delete out.propagation_seconds;
      delete out.key_type;
    }
  }
  return out;
}

type Setter = (fn: (d: Data) => Data) => void;

function Text({
  label,
  name,
  data,
  set,
  placeholder,
  type = "text",
  hint,
  required,
}: {
  label: string;
  name: string;
  data: Data;
  set: Setter;
  placeholder?: string;
  type?: string;
  hint?: ReactNode;
  required?: boolean;
}) {
  return (
    <label className="field">
      <span>{label}</span>
      <input
        type={type}
        value={String(data[name] ?? "")}
        placeholder={placeholder}
        required={required}
        onChange={(e) => {
          const value = e.target.value;
          set((d) => ({ ...d, [name]: value }));
        }}
      />
      {hint && <small className="muted">{hint}</small>}
    </label>
  );
}

function Area({
  label,
  name,
  data,
  set,
  rows = 4,
  hint,
  mono = true,
  placeholder,
}: {
  label: string;
  name: string;
  data: Data;
  set: Setter;
  rows?: number;
  hint?: ReactNode;
  mono?: boolean;
  placeholder?: string;
}) {
  return (
    <label className="field">
      <span>{label}</span>
      <textarea
        className={mono ? "mono" : undefined}
        rows={rows}
        value={String(data[name] ?? "")}
        placeholder={placeholder}
        spellCheck={false}
        onChange={(e) => {
          const value = e.target.value;
          set((d) => ({ ...d, [name]: value }));
        }}
      />
      {hint && <small className="muted">{hint}</small>}
    </label>
  );
}

function Toggle({ label, name, data, set, hint }: { label: string; name: string; data: Data; set: Setter; hint?: string }) {
  return (
    <label className="check" title={hint}>
      <input
        type="checkbox"
        checked={!!data[name]}
        onChange={(e) => {
          const value = e.target.checked;
          set((d) => ({ ...d, [name]: value }));
        }}
      />
      <span>{label}</span>
    </label>
  );
}

function Select({
  label,
  name,
  data,
  set,
  options,
}: {
  label: string;
  name: string;
  data: Data;
  set: Setter;
  options: [string | number, string][];
}) {
  return (
    <label className="field">
      <span>{label}</span>
      <select
        value={String(data[name] ?? options[0]?.[0] ?? "")}
        onChange={(e) => {
          const value = e.target.value;
          set((d) => ({ ...d, [name]: value }));
        }}
      >
        {options.map(([v, l]) => (
          <option key={String(v)} value={String(v)}>
            {l}
          </option>
        ))}
      </select>
    </label>
  );
}

function SslFields({ data, set, ov }: { data: Data; set: Setter; ov: Overview }) {
  const certs: [number, string][] = [[0, tx("npmUi.npmManage.noCertificateHttpOnly")]];
  for (const c of ov.certificate) certs.push([c.id, `${c.label} (${(c.domain_names ?? []).join(", ")})`]);
  return (
    <fieldset className="fieldset">
      <legend>TLS</legend>
      <Select label={tx("npmUi.npmManage.certificate2")} name="certificate_id" data={data} set={set} options={certs} />
      <small className="muted">
        {tx("npmUi.npmManage.noCertificateYetRequestOne")} <em>{tx("npmUi.npmManage.certificates")}</em> {tx("npmUi.npmManage.andThenChooseItHere")}
      </small>
      <div className="row wrap">
        <Toggle label="Force SSL" name="ssl_forced" data={data} set={set} />
        <Toggle label="HTTP/2" name="http2_support" data={data} set={set} />
        <Toggle label="HSTS" name="hsts_enabled" data={data} set={set} />
        <Toggle label={tx("npmUi.npmManage.hstsForSubdomainsToo")} name="hsts_subdomains" data={data} set={set} />
      </div>
    </fieldset>
  );
}

function AdvancedField({ data, set, row }: { data: Data; set: Setter; row?: Row }) {
  const blocks = row?.managed_blocks ?? [];
  return (
    <Area
      label={tx("npmUi.npmManage.advancedOwnNginxConfig")}
      name="advanced_config"
      data={data}
      set={set}
      rows={10}
      hint={
        <>
          {blocks.length > 0 && (
            <>
              {tx("npmUi.npmManage.blocksBetween")} <code># &gt;&gt;&gt; vaultx:…</code> {tx("npmUi.npmManage.and")} <code># &lt;&lt;&lt; vaultx:…</code> (
              {blocks.join(", ")}{tx("npmUi.npmManage.areManagedByVaultxItself")}{" "}
            </>
          )}
          {tx("npmUi.npmManage.rulesWithAuthentik")} <code>sub_filter</code> {tx("npmUi.npmManage.or")} <code>add_header</code> {tx("npmUi.npmManage.canOnlyBeRemovedWith")}
        </>
      }
    />
  );
}

function Locations({ data, set }: { data: Data; set: Setter }) {
  const locs = (data.locations as Data[]) ?? [];
  const update = (i: number, patch: Data) =>
    set((d) => ({ ...d, locations: (d.locations as Data[]).map((l, j) => (i === j ? { ...l, ...patch } : l)) }));
  return (
    <fieldset className="fieldset">
      <legend>Custom locations</legend>
      {locs.map((l, i) => (
        <div key={i} className="location-edit">
          <div className="grid-location">
            <input
              value={String(l.path ?? "")}
              placeholder={tx("npmUi.npmManage.pathPlaceholder")}
              onChange={(e) => update(i, { path: e.target.value })}
            />
            <select value={String(l.forward_scheme)} onChange={(e) => update(i, { forward_scheme: e.target.value })}>
              <option value="http">http</option>
              <option value="https">https</option>
            </select>
            <input
              value={String(l.forward_host ?? "")}
              placeholder="host"
              onChange={(e) => update(i, { forward_host: e.target.value })}
            />
            <input
              type="number"
              value={String(l.forward_port ?? "")}
              onChange={(e) => update(i, { forward_port: e.target.value })}
            />
            <button
              type="button"
              className="btn btn-ghost small btn-danger-text"
              onClick={() => set((d) => ({ ...d, locations: (d.locations as Data[]).filter((_, j) => j !== i) }))}
            >
              {tx("npmUi.npmManage.remove")}
            </button>
          </div>
          <textarea
            className="mono"
            rows={3}
            spellCheck={false}
            placeholder={tx("npmUi.npmManage.ownConfigForThisLocation")}
            value={String(l.advanced_config ?? "")}
            onChange={(e) => update(i, { advanced_config: e.target.value })}
          />
        </div>
      ))}
      <button
        type="button"
        className="btn btn-ghost small"
        onClick={() =>
          set((d) => ({
            ...d,
            locations: [
              ...((d.locations as Data[]) ?? []),
              { path: "", forward_scheme: "http", forward_host: "", forward_port: 80, advanced_config: "" },
            ],
          }))
        }
      >
        {tx("npmUi.npmManage.addLocation")}
      </button>
    </fieldset>
  );
}

function PemFile({ label, name, set }: { label: string; name: string; set: Setter }) {
  return (
    <label className="small muted">
      {label}:{" "}
      <input
        type="file"
        accept=".pem,.crt,.cer,.key,text/plain"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void f.text().then((t) => set((d) => ({ ...d, [name]: t })));
        }}
      />
    </label>
  );
}

function KindForm({
  kind,
  action,
  data,
  set,
  ov,
  row,
  mbase,
}: {
  kind: Kind;
  action: Action;
  data: Data;
  set: Setter;
  ov: Overview;
  row?: Row;
  mbase: string;
}) {
  const domains = (
    <Area
      label={tx("npmUi.npmManage.domainNames")}
      name="domain_names_text"
      data={data}
      set={set}
      rows={2}
      placeholder="app.example.com"
      hint={tx("npmUi.npmManage.onePerLineOrSeparated")}
    />
  );
  if (kind === "proxy_host") {
    const lists: [number, string][] = [[0, tx("npmUi.npmManage.publicNoAccessList")]];
    for (const a of ov.access_list) lists.push([a.id, a.label]);
    return (
      <>
        {domains}
        <div className="grid-upstream grid-form">
          <Select
            label={tx("npmUi.npmManage.scheme")}
            name="forward_scheme"
            data={data}
            set={set}
            options={[
              ["http", "http"],
              ["https", "https"],
            ]}
          />
          <Text label={tx("npmUi.npmManage.targetHostOrIp")} name="forward_host" data={data} set={set} placeholder="192.168.1.20" />
          <Text label={tx("npmUi.npmManage.port")} name="forward_port" data={data} set={set} type="number" placeholder="8080" />
        </div>
        <div className="row wrap">
          <Toggle label="Websockets" name="allow_websocket_upgrade" data={data} set={set} />
          <Toggle label="Block common exploits" name="block_exploits" data={data} set={set} />
          <Toggle label="Cache assets" name="caching_enabled" data={data} set={set} />
          <Toggle
            label={tx("npmUi.npmManage.trustProto")}
            name="trust_forwarded_proto"
            data={data}
            set={set}
            hint={tx("npmUi.npmManage.forAnNpmBehindAnother")}
          />
        </div>
        <Select label="Access list" name="access_list_id" data={data} set={set} options={lists} />
        <SslFields data={data} set={set} ov={ov} />
        <Locations data={data} set={set} />
        <AdvancedField data={data} set={set} row={row} />
      </>
    );
  }
  if (kind === "redirection_host")
    return (
      <>
        {domains}
        <div className="grid-form">
          <Select
            label={tx("npmUi.npmManage.httpCode")}
            name="forward_http_code"
            data={data}
            set={set}
            options={[
              [301, "301 Permanent"],
              [302, tx("npmUi.npmManage.k302Temporary")],
              [307, tx("npmUi.npmManage.k307TemporaryKeepMethod")],
              [308, tx("npmUi.npmManage.k308PermanentKeepMethod")],
              [300, "300 Multiple choices"],
              [303, "303 See other"],
            ]}
          />
          <Select
            label={tx("npmUi.npmManage.scheme")}
            name="forward_scheme"
            data={data}
            set={set}
            options={[
              ["auto", tx("npmUi.npmManage.asTheVisitor")],
              ["https", "https"],
              ["http", "http"],
            ]}
          />
        </div>
        <Text label={tx("npmUi.npmManage.targetDomain")} name="forward_domain_name" data={data} set={set} placeholder={tx("npmUi.npmManage.newExampleCom")} />
        <div className="row wrap">
          <Toggle label={tx("npmUi.npmManage.keepPath")} name="preserve_path" data={data} set={set} />
          <Toggle label="Block common exploits" name="block_exploits" data={data} set={set} />
        </div>
        <SslFields data={data} set={set} ov={ov} />
        <AdvancedField data={data} set={set} row={row} />
      </>
    );
  if (kind === "dead_host")
    return (
      <>
        {domains}
        <SslFields data={data} set={set} ov={ov} />
        <AdvancedField data={data} set={set} row={row} />
      </>
    );
  if (kind === "stream")
    return (
      <>
        <div className="grid-form">
          <Text label={tx("npmUi.npmManage.incomingPort")} name="incoming_port" data={data} set={set} type="number" placeholder="2222" />
          <Text label={tx("npmUi.npmManage.targetPort")} name="forwarding_port" data={data} set={set} type="number" placeholder="22" />
        </div>
        <Text label={tx("npmUi.npmManage.targetHostOrIp")} name="forwarding_host" data={data} set={set} placeholder="192.168.1.30" />
        <div className="row wrap">
          <Toggle label="TCP" name="tcp_forwarding" data={data} set={set} />
          <Toggle label="UDP" name="udp_forwarding" data={data} set={set} />
        </div>
        <small className="muted">{tx("npmUi.npmManage.theIncomingPortMustAlso")}</small>
      </>
    );
  if (kind === "access_list") return <AccessListForm data={data} set={set} editing={action === "update"} />;
  return <CertificateForm action={action} data={data} set={set} mbase={mbase} />;
}

function AccessListForm({ data, set, editing }: { data: Data; set: Setter; editing: boolean }) {
  const items = (data.items as Data[]) ?? [];
  const clients = (data.clients as Data[]) ?? [];
  const setItem = (i: number, patch: Data) =>
    set((d) => ({ ...d, items: (d.items as Data[]).map((x, j) => (i === j ? { ...x, ...patch } : x)) }));
  const setClient = (i: number, patch: Data) =>
    set((d) => ({ ...d, clients: (d.clients as Data[]).map((x, j) => (i === j ? { ...x, ...patch } : x)) }));
  return (
    <>
      <Text label={tx("npmUi.npmManage.name")} name="name" data={data} set={set} placeholder="LAN" />
      <div className="row wrap">
        <Toggle
          label="Satisfy Any"
          name="satisfy_any"
          data={data}
          set={set}
          hint={tx("npmUi.npmManage.inWithAValidAddress")}
        />
        <Toggle label={tx("npmUi.npmManage.passAuthToTheApp")} name="pass_auth" data={data} set={set} />
      </div>
      <fieldset className="fieldset">
        <legend>{tx("npmUi.npmManage.usersBasicAuth")}</legend>
        {items.map((it, i) => (
          <div key={i} className="row">
            <input
              value={String(it.username ?? "")}
              placeholder={tx("npmUi.npmManage.username")}
              onChange={(e) => setItem(i, { username: e.target.value })}
            />
            <input
              type="password"
              autoComplete="new-password"
              value={String(it.password ?? "")}
              placeholder={editing ? tx("npmUi.npmManage.emptyUnchanged") : tx("npmUi.npmManage.password")}
              onChange={(e) => setItem(i, { password: e.target.value })}
            />
            <button
              type="button"
              className="btn btn-ghost small btn-danger-text"
              onClick={() => set((d) => ({ ...d, items: (d.items as Data[]).filter((_, j) => j !== i) }))}
            >
              {tx("npmUi.npmManage.remove")}
            </button>
          </div>
        ))}
        <button
          type="button"
          className="btn btn-ghost small"
          onClick={() => set((d) => ({ ...d, items: [...((d.items as Data[]) ?? []), { username: "", password: "" }] }))}
        >
          {tx("npmUi.npmManage.user")}
        </button>
      </fieldset>
      <fieldset className="fieldset">
        <legend>{tx("npmUi.npmManage.addresses")}</legend>
        {clients.map((cl, i) => (
          <div key={i} className="row">
            <select value={String(cl.directive ?? "allow")} onChange={(e) => setClient(i, { directive: e.target.value })}>
              <option value="allow">{tx("npmUi.npmManage.allow")}</option>
              <option value="deny">{tx("npmUi.npmManage.deny")}</option>
            </select>
            <input
              value={String(cl.address ?? "")}
              placeholder={tx("npmUi.npmManage.addressPlaceholder")}
              onChange={(e) => setClient(i, { address: e.target.value })}
            />
            <button
              type="button"
              className="btn btn-ghost small btn-danger-text"
              onClick={() => set((d) => ({ ...d, clients: (d.clients as Data[]).filter((_, j) => j !== i) }))}
            >
              {tx("npmUi.npmManage.remove")}
            </button>
          </div>
        ))}
        <button
          type="button"
          className="btn btn-ghost small"
          onClick={() =>
            set((d) => ({ ...d, clients: [...((d.clients as Data[]) ?? []), { address: "", directive: "allow" }] }))
          }
        >
          {tx("npmUi.npmManage.address")}
        </button>
      </fieldset>
    </>
  );
}

function CertificateForm({ action, data, set, mbase }: { action: Action; data: Data; set: Setter; mbase: string }) {
  const dns = useQuery({
    queryKey: ["npm-dns-providers", mbase],
    queryFn: () => api.get<DnsProvider[]>(`${mbase}/dns-providers`),
    enabled: action === "create" && data.provider === "letsencrypt" && !!data.dns_challenge,
    staleTime: 3_600_000,
  });
  const pem = (
    <>
      <Area label={tx("npmUi.npmManage.certificatePem")} name="certificate" data={data} set={set} rows={4} placeholder="-----BEGIN CERTIFICATE-----" />
      <PemFile label={tx("npmUi.npmManage.orChooseAFile")} name="certificate" set={set} />
      <Area label={tx("npmUi.npmManage.privateKeyPem")} name="certificate_key" data={data} set={set} rows={4} placeholder="-----BEGIN PRIVATE KEY-----" />
      <PemFile label={tx("npmUi.npmManage.orChooseAFile")} name="certificate_key" set={set} />
      <Area label={tx("npmUi.npmManage.intermediateCertificatesOptional")} name="intermediate_certificate" data={data} set={set} rows={3} />
      <small className="muted">{tx("npmUi.npmManage.thePrivateKeyGoesStraight")}</small>
    </>
  );
  if (action === "upload") return pem;
  const providers: [string, string][] = (dns.data ?? []).map((p) => [p.id, p.name ?? p.id]);
  return (
    <>
      <Select
        label={tx("npmUi.npmManage.kind")}
        name="provider"
        data={data}
        set={set}
        options={[
          ["letsencrypt", tx("npmUi.npmManage.requestLetSEncrypt")],
          ["other", tx("npmUi.npmManage.uploadOwnCertificate")],
        ]}
      />
      {data.provider === "letsencrypt" ? (
        <>
          <Area
            label={tx("npmUi.npmManage.domainNames")}
            name="domain_names_text"
            data={data}
            set={set}
            rows={2}
            placeholder="app.example.com"
            hint={tx("npmUi.npmManage.onePerLineAWildcard")}
          />
          <Text label={tx("npmUi.npmManage.nameOptional")} name="nice_name" data={data} set={set} />
          <Select
            label={tx("npmUi.npmManage.keyType")}
            name="key_type"
            data={data}
            set={set}
            options={[
              ["rsa", "RSA"],
              ["ecdsa", "ECDSA"],
            ]}
          />
          <Toggle label={tx("npmUi.npmManage.useDnsChallenge")} name="dns_challenge" data={data} set={set} />
          {!!data.dns_challenge && (
            <>
              {dns.isLoading ? (
                <Loading />
              ) : (
                <label className="field">
                  <span>DNS-provider</span>
                  <select
                    value={String(data.dns_provider ?? "")}
                    onChange={(e) => {
                      const id = e.target.value;
                      const tpl = dns.data?.find((p) => p.id === id)?.credentials ?? "";
                      set((d) => ({ ...d, dns_provider: id, dns_provider_credentials: d.dns_provider_credentials || tpl }));
                    }}
                  >
                    <option value="">{tx("npmUi.npmManage.choose")}</option>
                    {providers.map(([id, name]) => (
                      <option key={id} value={id}>
                        {name}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              <Area
                label={tx("npmUi.npmManage.detailsForTheDnsProvider")}
                name="dns_provider_credentials"
                data={data}
                set={set}
                rows={4}
                hint={tx("npmUi.npmManage.goesStraightToNpmVaultx")}
              />
              <Text label={tx("npmUi.npmManage.propagationTimeSecondsOptional")} name="propagation_seconds" data={data} set={set} type="number" />
            </>
          )}
        </>
      ) : (
        <>
          <Text label={tx("npmUi.npmManage.name")} name="nice_name" data={data} set={set} placeholder="example.com wildcard" />
          {pem}
        </>
      )}
    </>
  );
}

// ---------------------------------------------------------------- journaal

function ManageJournal({
  mbase,
  connId,
  onRestore,
}: {
  mbase: string;
  connId: string;
  onRestore?: (c: ManageChange) => void;
}) {
  const changes = useQuery({
    queryKey: ["npm-manage-changes", connId],
    queryFn: () => api.get<ManageChange[]>(`${mbase}/changes`),
  });
  const [open, setOpen] = useState<ManageChange | null>(null);
  if (changes.isLoading) return <Loading />;
  if (changes.error) return <ErrorBox error={changes.error} />;
  if (!changes.data?.length) return <Empty>{tx("npmUi.npmManage.vaultxHasnTChangedAnything")}</Empty>;
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>{tx("npmUi.npmManage.when")}</th>
            <th>Object</th>
            <th>{tx("npmUi.npmManage.change")}</th>
            <th>{tx("npmUi.npmManage.result")}</th>
            <th>{tx("npmUi.npmManage.by")}</th>
          </tr>
        </thead>
        <tbody>
          {changes.data.map((c) => (
            <tr key={c.id}>
              <td className="nowrap" title={formatDate(c.created_at)}>
                {relative(c.created_at)}
              </td>
              <td className="small">
                <div className="muted">{kindInfo(c.object_type)?.one ?? c.object_type}</div>
                <span className="mono">{c.domain}</span>
              </td>
              <td>
                {manageActionLabels[c.action] ?? c.action}
                {!c.verified && (
                  <div>
                    <Badge tone="warn">{tx("npmUi.npmManage.withoutCheck")}</Badge>
                  </div>
                )}
              </td>
              <td>
                <ChangeStatusBadge status={c.status} />
                <div className="small">{c.message}</div>
                <div className="row wrap">
                  <button className="btn btn-ghost small" onClick={() => setOpen(c)}>
                    Details
                  </button>
                  {onRestore &&
                    c.action === "delete" &&
                    c.status === "applied" &&
                    c.object_type !== "certificate" && (
                      <button className="btn btn-ghost small" onClick={() => onRestore(c)}>
                        {tx("npmUi.npmManage.createAgain")}
                      </button>
                    )}
                </div>
              </td>
              <td className="small">{c.actor_label ?? "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <Modal
        title={open ? `${manageActionLabels[open.action] ?? open.action}: ${open.domain}` : ""}
        open={open !== null}
        onClose={() => setOpen(null)}
        wide
      >
        {open && (
          <div className="form">
            <ManageResult change={open} />
            {open.after?.changes && open.after.changes.length > 0 && <ChangesTable changes={open.after.changes} />}
            {Object.keys(open.before).length > 0 && (
              <details open={open.status === "rollback_failed"}>
                <summary>{tx("npmUi.npmManage.fullConfigBefore")}</summary>
                <pre className="cell-pre">{JSON.stringify(open.before, null, 2)}</pre>
              </details>
            )}
            <div className="muted small">
              {formatDate(open.created_at)} {tx("npmUi.npmManage.by2")} {open.actor_label ?? "?"}
              {open.finished_at && tx("npmUi.npmManage.doneDate", { date: formatDate(open.finished_at) })}
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
