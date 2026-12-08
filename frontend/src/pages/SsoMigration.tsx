// SSO-migratie: per app uit de catalogus van lokale accounts naar Authentik (OIDC, LDAP of
// forward-auth). Per app een break-glass account: het wachtwoord maakt deze browser, het gaat
// versleuteld rechtstreeks in je kluis en VaultX ziet het nooit. Omzetten kan pas als dat account
// bestaat en getest is; OPNsense gaat als laatste.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api/client";
import { useMe } from "../api/hooks";
import { AuthentikCleanupCard } from "../components/authentikCleanup";
import type {
  Organization,
  Page,
  ProtectionCheck,
  SsoApplyResult,
  SsoMethod,
  SsoMigration,
  SsoOverview,
  SsoPlan,
  SsoRequest,
  SsoStatus,
} from "../api/types";
import { ConfigDialog } from "../components/autoLogin";
import { LdapOutpostCard } from "../components/ldapOutpost";
import { AccessPicker } from "../components/npmProtection";
import {
  Badge,
  Card,
  Empty,
  ErrorBox,
  Loading,
  Modal,
  PageHeader,
} from "../components/ui";
import { formatDate } from "../format";
import { GENERATOR_DEFAULTS, generatePassword } from "../vault/generate";
import { emptyItem, encryptCipher, type RawCipher } from "../vault/items";
import { useWebVault } from "../vault/webSession";
import { QuickNpmSetup } from "../components/quickNpm";
import { SsoInventory } from "../components/ssoInventory";
import { LdapLoginCard } from "../components/ldapLogin";

const METHOD_LABEL: Record<SsoMethod, string> = {
  oidc: "OIDC",
  ldap: "LDAP",
  forward_auth: "forward-auth",
  keep_local: "lokaal laten",
};

const STATUS_INFO: Record<
  SsoStatus,
  { label: string; tone: "neutral" | "good" | "info" }
> = {
  local: { label: "lokaal", tone: "neutral" },
  sso_active: { label: "SSO actief", tone: "info" },
  local_disabled: { label: "lokaal uitgezet", tone: "good" },
};

const KEY = ["sso-migration"];

function StatusBadge({ status }: { status: SsoStatus }) {
  const s = STATUS_INFO[status];
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

function BreakglassBadge({ row }: { row: SsoMigration }) {
  const b = row.breakglass;
  if (!b.cipher_id) return <Badge tone="warn">ontbreekt</Badge>;
  if (!b.present) return <Badge tone="bad">kluisitem weg</Badge>;
  if (!b.tested_at) return <Badge tone="warn">niet getest</Badge>;
  return (
    <Badge tone="good" title={`Getest op ${formatDate(b.tested_at)}`}>
      getest
    </Badge>
  );
}

function Checks({ checks }: { checks: ProtectionCheck[] }) {
  if (!checks.length) return null;
  return (
    <ul className="checks">
      {checks.map((c, i) => (
        <li
          key={`${c.code}-${i}`}
          className={`check-${c.level}`}
          title={c.code}
        >
          {c.message}
        </li>
      ))}
    </ul>
  );
}

function base(row: SsoMigration) {
  return `/api/v1/organizations/${row.organization_id}/applications/${row.application_id}/sso-migration`;
}

// ---------------------------------------------------------------- break-glass

function BreakglassStep({
  row,
  onChange,
}: {
  row: SsoMigration;
  onChange: (r: SsoMigration) => void;
}) {
  const { key, request } = useWebVault();
  const qc = useQueryClient();
  const b = row.breakglass;
  const [username, setUsername] = useState(b.username ?? b.suggested_username);
  const [password, setPassword] = useState<string | null>(null);
  const [replacing, setReplacing] = useState(false);

  const create = useMutation({
    mutationFn: async () => {
      if (!key) throw new Error("Ontgrendel eerst je kluis.");
      const pw = generatePassword({ ...GENERATOR_DEFAULTS, length: 28 });
      const item = emptyItem(1);
      item.name = `Break-glass: ${row.name}`;
      item.login.username = username.trim();
      item.login.password = pw;
      item.login.uris = row.url ? [{ uri: row.url, match: null }] : [];
      item.notes =
        `Lokaal noodaccount voor ${row.name}, aangemaakt door de SSO-migratie van VaultX op ` +
        `${new Date().toLocaleString("nl-BE")}. Enkel gebruiken als aanmelden via Authentik niet werkt.`;
      // Niet automatisch invullen: normaal meld je je via Authentik aan (VaultX Invuller).
      item.fields = [
        { name: "vx:invullen", value: "nee", type: 0, linkedId: null },
      ];
      const raw = await request<RawCipher>(
        "POST",
        "/api/ciphers",
        await encryptCipher(item, key),
      );
      const updated = await api.post<SsoMigration>(`${base(row)}/breakglass`, {
        username: username.trim(),
        cipher_id: raw.id,
      });
      void qc.invalidateQueries({ queryKey: ["webvault", "sync"] });
      return { pw, updated };
    },
    onSuccess: ({ pw, updated }) => {
      setPassword(pw);
      setReplacing(false);
      onChange(updated);
    },
  });
  const tested = useMutation({
    mutationFn: () => api.post<SsoMigration>(`${base(row)}/breakglass/tested`),
    onSuccess: (r) => {
      setPassword(null);
      onChange(r);
    },
  });

  const ok = b.cipher_id && b.present;
  return (
    <section className="form">
      <h3>1. Break-glass account</h3>
      {ok && !replacing ? (
        <dl className="kv">
          <dt>Account</dt>
          <dd className="mono">{b.username}</dd>
          <dt>Wachtwoord</dt>
          <dd>
            In je kluis: <Link to="/vault">Break-glass: {row.name}</Link>
          </dd>
          <dt>Getest</dt>
          <dd>
            {b.tested_at ? (
              formatDate(b.tested_at)
            ) : (
              <Badge tone="warn">nog niet</Badge>
            )}
          </dd>
        </dl>
      ) : (
        <>
          {b.cipher_id && !b.present && (
            <div className="error-box">
              Het kluisitem van het vorige break-glass account staat niet meer
              in de kluis.
            </div>
          )}
          <p className="small muted">
            Een lokaal account in {row.name} zelf, voor als Authentik niet
            werkt. VaultX maakt een sterk wachtwoord en bewaart het versleuteld
            in je kluis; de server ziet het nooit.
          </p>
          <label className="field">
            <span>Gebruikersnaam in de app</span>
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </label>
          {!key ? (
            <div className="warn-box small">
              Je kluis is vergrendeld in dit tabblad.{" "}
              <Link to="/vault">Ontgrendel ze op Mijn kluis</Link> en kom daarna
              terug.
            </div>
          ) : (
            <div className="row">
              <button
                className="btn btn-primary"
                disabled={!username.trim() || create.isPending}
                onClick={() => create.mutate()}
              >
                {create.isPending
                  ? "Bezig…"
                  : "Wachtwoord maken en in de kluis bewaren"}
              </button>
              {replacing && (
                <button className="btn" onClick={() => setReplacing(false)}>
                  Annuleren
                </button>
              )}
            </div>
          )}
        </>
      )}
      <ErrorBox error={create.error ?? tested.error} />
      {password && (
        <div className="info-box">
          <p className="small">
            Zet dit wachtwoord nu in {row.name} voor <code>{username}</code>. Je
            vindt het later terug in je kluis.
          </p>
          <div className="row">
            <code className="mono breakglass-password">{password}</code>
            <button
              className="btn btn-ghost small"
              onClick={() => void navigator.clipboard?.writeText(password)}
            >
              Kopiëren
            </button>
          </div>
        </div>
      )}
      {ok && !replacing && <p className="small">{b.hint}</p>}
      {ok && !replacing && (
        <div className="row wrap">
          {!b.tested_at && (
            <button
              className="btn btn-primary"
              disabled={tested.isPending}
              onClick={() => tested.mutate()}
            >
              Ik ben met dit account binnen in {row.name}
            </button>
          )}
          <button className="btn btn-ghost" onClick={() => setReplacing(true)}>
            Nieuw break-glass account
          </button>
        </div>
      )}
    </section>
  );
}

// ---------------------------------------------------------------- doelmethode

function TargetStep({
  row,
  onChange,
}: {
  row: SsoMigration;
  onChange: (r: SsoMigration) => void;
}) {
  const save = useMutation({
    mutationFn: (target: SsoMethod | null) =>
      api.put<SsoMigration>(base(row), {
        target_method: target,
        notes: row.notes,
      }),
    onSuccess: onChange,
  });
  return (
    <section className="form">
      <label className="field">
        <span>Doelmethode</span>
        <select
          value={row.target_overridden ? row.target_method : ""}
          disabled={save.isPending}
          onChange={(e) =>
            save.mutate((e.target.value || null) as SsoMethod | null)
          }
        >
          <option value="">
            Aanbevolen: {METHOD_LABEL[row.recommended_method]}
          </option>
          {(Object.keys(METHOD_LABEL) as SsoMethod[]).map((m) => (
            <option key={m} value={m}>
              {METHOD_LABEL[m]}
            </option>
          ))}
        </select>
        <small className="muted">{row.recommended_reason}</small>
      </label>
      <ErrorBox error={save.error} />
    </section>
  );
}

// ---------------------------------------------------------------- dry-run en omzetten

function MigrateStep({
  row,
  onChange,
}: {
  row: SsoMigration;
  onChange: (r: SsoMigration) => void;
}) {
  const [redirects, setRedirects] = useState(
    row.suggested_redirect_uris.join("\n"),
  );
  const [access, setAccess] = useState("organization");
  const [showConfig, setShowConfig] = useState(false);
  const input = (plan?: SsoPlan): SsoRequest => ({
    redirect_uris: redirects
      .split("\n")
      .map((r) => r.trim())
      .filter(Boolean),
    access,
    app_url: null,
    expected_modified_on: plan?.modified_on ?? null,
  });
  const preview = useMutation({
    mutationFn: () => api.post<SsoPlan>(`${base(row)}/preview`, input()),
  });
  const apply = useMutation({
    mutationFn: () =>
      api.post<SsoApplyResult>(`${base(row)}/apply`, input(preview.data)),
    onSuccess: (r) => {
      onChange(r.migration);
      if (r.method === "oidc") setShowConfig(true);
    },
  });
  const reset = () => {
    preview.reset();
    apply.reset();
  };
  const plan = preview.data;
  const method = row.target_method;
  const done = apply.data;

  return (
    <section className="form">
      <h3>2. Omzetten</h3>
      {row.upgrade_pending && row.status === "local" && (
        <p className="small info-box">
          Authentik staat al voor de proxy host (forward-auth). Dat beschermt enkel de toegang; de app
          zelf meldt nog lokaal aan. Zet ze om naar {METHOD_LABEL[method]} zodat ze zelf via Authentik
          aanmeldt.
        </p>
      )}
      {row.status !== "local" ? (
        <p className="small">
          Omgezet
          {row.applied_method
            ? ` naar ${METHOD_LABEL[row.applied_method as SsoMethod] ?? row.applied_method}`
            : ""}
          {row.applied_at ? ` op ${formatDate(row.applied_at)}` : ""}.{" "}
          {row.auto_login && (
            <button
              className="btn btn-ghost small"
              onClick={() => setShowConfig(true)}
            >
              Instellingen tonen
            </button>
          )}
        </p>
      ) : method === "keep_local" ? (
        <p className="small muted">Deze app blijft bewust lokaal.</p>
      ) : (
        <>
          {method === "oidc" && (
            <label className="field">
              <span>Redirect URI's van de app (één per regel)</span>
              <textarea
                rows={2}
                value={redirects}
                onChange={(e) => {
                  setRedirects(e.target.value);
                  reset();
                }}
              />
              <small className="muted">
                Authentik aanvaardt enkel exact deze URI's.
              </small>
            </label>
          )}
          {method === "forward_auth" && (
            <p className="small">
              VaultX zet Authentik voor{" "}
              {row.hosts[0] ? <code>{row.hosts[0]}</code> : "de proxy host"} in
              NPM, met controle en automatisch terugzetten als de host daarna
              niet werkt.
            </p>
          )}
          {method === "ldap" && (
            <p className="small">
              LDAP loopt via de LDAP-outpost van deze organisatie (bovenaan de
              pagina). VaultX controleert dat die opgezet en getest is; daarna
              stel je de app in met de stappen hieronder en markeert VaultX ze
              als omgezet.
            </p>
          )}
          {method !== "ldap" && (
            <AccessPicker
              orgId={row.organization_id}
              value={access}
              onChange={(v) => {
                setAccess(v);
                reset();
              }}
              label="Wie mag zich via Authentik aanmelden?"
            />
          )}
          {plan && (
            <>
              <Checks checks={plan.checks} />
              {plan.steps.length > 0 && (
                <div>
                  <strong>Dry-run: wat VaultX doet</strong>
                  <ol className="steps">
                    {plan.steps.map((s) => (
                      <li key={s}>{s}</li>
                    ))}
                  </ol>
                </div>
              )}
            </>
          )}
          <ErrorBox error={preview.error ?? apply.error} />
          {done?.message && <p className="small muted">{done.message}</p>}
          <div className="row">
            {!plan ? (
              <button
                className="btn btn-primary"
                disabled={preview.isPending}
                onClick={() => preview.mutate()}
              >
                {preview.isPending ? "Bezig…" : "Dry-run"}
              </button>
            ) : (
              <>
                <button className="btn" onClick={reset}>
                  Opnieuw
                </button>
                <button
                  className="btn btn-primary"
                  disabled={!plan.can_apply || apply.isPending}
                  onClick={() => apply.mutate()}
                >
                  {apply.isPending ? "Bezig, even geduld…" : "Omzetten"}
                </button>
              </>
            )}
          </div>
        </>
      )}
      {showConfig && (
        <ConfigDialog
          base={`/api/v1/organizations/${row.organization_id}/applications/${row.application_id}/login`}
          onClose={() => setShowConfig(false)}
        />
      )}
    </section>
  );
}

// ---------------------------------------------------------------- status

function StatusStep({
  row,
  onChange,
}: {
  row: SsoMigration;
  onChange: (r: SsoMigration) => void;
}) {
  const set = useMutation({
    mutationFn: (status: SsoStatus) =>
      api.post<SsoMigration>(`${base(row)}/status`, { status }),
    onSuccess: onChange,
  });
  const [rollbackPlan, setRollbackPlan] = useState<SsoPlan | null>(null);
  const preview = useMutation({
    mutationFn: () => api.post<SsoPlan>(`${base(row)}/rollback/preview`, {}),
    onSuccess: setRollbackPlan,
  });
  const rollback = useMutation({
    mutationFn: () => api.post<SsoApplyResult>(`${base(row)}/rollback`, {}),
    onSuccess: (r) => {
      setRollbackPlan(null);
      onChange(r.migration);
    },
  });
  return (
    <section className="form">
      <h3>3. Lokaal uitzetten</h3>
      <p className="small">{row.disable_local}</p>
      <div className="row wrap">
        {row.status === "sso_active" && (
          <button
            className="btn btn-primary"
            disabled={set.isPending}
            onClick={() => set.mutate("local_disabled")}
          >
            Lokaal uitgezet markeren
          </button>
        )}
        {row.status === "local_disabled" && (
          <button
            className="btn"
            disabled={set.isPending}
            onClick={() => set.mutate("sso_active")}
          >
            Lokale login staat weer aan
          </button>
        )}
        {row.status === "local" && row.current_method !== "local" && !row.upgrade_pending && (
          <button
            className="btn"
            disabled={set.isPending}
            onClick={() => set.mutate("sso_active")}
          >
            SSO werkt al (buiten VaultX ingericht)
          </button>
        )}
        {row.status !== "local" && !rollbackPlan && (
          <button
            className="btn btn-ghost"
            disabled={preview.isPending}
            onClick={() => preview.mutate()}
          >
            {preview.isPending ? "Bezig…" : "SSO terugdraaien…"}
          </button>
        )}
      </div>
      {row.status !== "local" && !rollbackPlan && (
        <small className="muted">
          Terugdraaien toont eerst wat VaultX weghaalt (de provider in Authentik
          of de forward-auth in NPM) en zet daarna de status op lokaal. Het
          break-glass account blijft.
        </small>
      )}
      {rollbackPlan && (
        <div className="card">
          <strong>
            Terugdraaien naar lokaal ({METHOD_LABEL[rollbackPlan.method]})
          </strong>
          <Checks checks={rollbackPlan.checks} />
          <ol className="small">
            {rollbackPlan.steps.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
          {rollbackPlan.app_steps.map((s) => (
            <p className="small" key={s}>
              {s}
            </p>
          ))}
          <div className="row wrap">
            <button className="btn" onClick={() => setRollbackPlan(null)}>
              Annuleren
            </button>
            <button
              className="btn btn-danger"
              disabled={!rollbackPlan.can_apply || rollback.isPending}
              onClick={() => rollback.mutate()}
            >
              {rollback.isPending ? "Bezig, even geduld…" : "Terugdraaien"}
            </button>
          </div>
        </div>
      )}
      <ErrorBox error={set.error ?? preview.error ?? rollback.error} />
      <ErrorBox error={set.error} />
    </section>
  );
}

function DetailDialog({
  initial,
  onClose,
}: {
  initial: SsoMigration;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [row, setRow] = useState(initial);
  const onChange = (r: SsoMigration) => {
    setRow(r);
    void qc.invalidateQueries({ queryKey: KEY });
  };
  return (
    <Modal title={`SSO-migratie: ${row.name}`} open onClose={onClose} wide>
      <div className="form">
        <dl className="kv">
          <dt>Nu</dt>
          <dd>
            <Badge>{row.current_label}</Badge>{" "}
            <span className="small muted">{row.current_detail}</span>
          </dd>
          <dt>Status</dt>
          <dd>
            <StatusBadge status={row.status} />
          </dd>
          {row.url && (
            <>
              <dt>URL</dt>
              <dd className="mono small">{row.url}</dd>
            </>
          )}
        </dl>
        {row.warnings.map((w) => (
          <div key={w} className="warn-box small">
            {w}
          </div>
        ))}
        {(row.double_login?.length ?? 0) > 0 && (
          <div className="warn-box small">
            <strong>Dubbele login.</strong> {row.name} meldt zelf aan via Authentik, maar op{" "}
            {row.double_login!.join(", ")} staat ook nog forward-auth in NPM. Je meldt dan twee keer aan. Haal
            de forward-auth weg: bij een host die VaultX beschermde met <em>Bescherming weghalen</em> op de
            NPM-pagina, anders in <em>NPM beheren</em> &gt; de host &gt; <em>Advanced</em> (VaultX vraagt een
            bevestiging en toont eerst een voorbeeld). De login van de app zelf blijft via Authentik lopen.
          </div>
        )}
        {row.status === "local" && <Checks checks={row.blockers} />}
        <TargetStep row={row} onChange={onChange} />
        <BreakglassStep row={row} onChange={onChange} />
        <MigrateStep
          key={`${row.target_method}-${row.breakglass.tested_at ?? ""}-${row.breakglass.cipher_id ?? ""}`}
          row={row}
          onChange={onChange}
        />
        {row.app_steps.length > 0 && (
          <section>
            <strong>In {row.name} zelf</strong>
            <ol className="steps small">
              {row.app_steps.map((s) => (
                <li key={s}>{s}</li>
              ))}
            </ol>
          </section>
        )}
        <StatusStep row={row} onChange={onChange} />
      </div>
    </Modal>
  );
}

export function SsoMigrationPage() {
  const { data: me } = useMe();
  const [params, setParams] = useSearchParams();
  const orgFilter = params.get("organization_id") ?? "";
  const [open, setOpen] = useState<SsoMigration | null>(null);
  const orgs = useQuery({
    queryKey: ["orgs"],
    queryFn: () =>
      api.get<Page<Organization>>("/api/v1/organizations", { limit: 200 }),
  });
  const data = useQuery({
    queryKey: [...KEY, orgFilter],
    queryFn: () =>
      api.get<SsoOverview>("/api/v1/sso-migration", {
        organization_id: orgFilter,
      }),
  });
  const [showStale, setShowStale] = useState(false);
  const all = data.data?.items ?? [];
  // Apps die niet meer in NPM staan (bv. Plex, Tautulli): standaard verborgen, tellen niet mee.
  const staleCount = all.filter((r) => r.stale).length;
  const items = all.filter((r) => !r.stale);
  const shown = showStale ? all : items;
  // De LDAP-outpost hoort bij één organisatie: de gekozen, anders die van de eerste app.
  const ldapOrgId = orgFilter || items[0]?.organization_id || "";
  const ldapOrg = orgs.data?.items.find((o) => o.id === ldapOrgId);
  const needsLdap = items.some(
    (r) => r.organization_id === ldapOrgId && r.target_method === "ldap",
  );

  return (
    <>
      <PageHeader
        title="SSO-migratie"
        subtitle="Per app van lokale accounts naar Authentik, met een break-glass account in je kluis. OPNsense gaat als laatste."
      />
      {data.data && (
        <div className="stats">
          <div className="stat">
            <div className="stat-value">{items.length}</div>
            <div className="stat-label">Apps</div>
          </div>
          {(Object.keys(STATUS_INFO) as SsoStatus[]).map((s) => (
            <div key={s} className="stat">
              <div className="stat-value">{data.data.counts[s]}</div>
              <div className="stat-label">{STATUS_INFO[s].label}</div>
            </div>
          ))}
        </div>
      )}
      {data.data && !data.data.authentik_configured && (
        <div className="warn-box">
          De Authentik-API is niet ingesteld. Zet de URL en het token bij <a href="/instellingen/integraties">Integraties &gt; Authentik-API</a>. Je kunt break-glass accounts al
          klaarzetten; omzetten kan pas met het token.
        </div>
      )}
      <SsoInventory items={items} />
      {items.some((r) => r.target_method === "ldap" && r.status !== "local") && (
        <LdapLoginCard
          username={me?.username ?? ""}
          apps={items.filter((r) => r.target_method === "ldap" && r.status !== "local").map((r) => r.name)}
        />
      )}
      {ldapOrgId && needsLdap && (
        <LdapOutpostCard orgId={ldapOrgId} orgName={ldapOrg?.name ?? ""} />
      )}
      <Card
        actions={
          (orgs.data?.items.length ?? 0) > 1 && (
            <select
              value={orgFilter}
              onChange={(e) => {
                const next = new URLSearchParams(params);
                if (e.target.value) next.set("organization_id", e.target.value);
                else next.delete("organization_id");
                setParams(next, { replace: true });
              }}
            >
              <option value="">Alle organisaties</option>
              {orgs.data?.items.map((o) => (
                <option key={o.id} value={o.id}>
                  {o.name}
                </option>
              ))}
            </select>
          )
        }
      >
        <ErrorBox error={data.error} />
        {data.isLoading ? (
          <Loading />
        ) : !all.length ? (
          <>
          <Empty>
            {me?.is_admin
              ? "Nog geen apps in de catalogus. Koppel NPM hieronder of voeg een app toe in de catalogus."
              : "Geen apps in organisaties die je beheert."}
          </Empty>
          <QuickNpmSetup />
          </>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>App</th>
                  <th>Nu</th>
                  <th>Doel</th>
                  <th>Break-glass</th>
                  <th>Status</th>
                  <th>
                    <span className="sr-only">Acties</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {shown.map((r) => (
                  <tr key={r.application_id} className={r.stale ? "muted" : undefined}>
                    <td>
                      <Link
                        to={`/catalog/${r.organization_id}/${r.application_id}`}
                      >
                        <strong>{r.name}</strong>
                      </Link>
                      {r.last && (
                        <Badge tone="warn" title="Altijd als laatste omzetten">
                          laatste
                        </Badge>
                      )}
                      {(r.double_login?.length ?? 0) > 0 && (
                        <Badge tone="warn" title={`Ook forward-auth op ${r.double_login!.join(", ")}: twee keer aanmelden`}>
                          dubbele login
                        </Badge>
                      )}
                      {r.stale && (
                        <Badge
                          title={`Staat niet meer in NPM${r.stale_since ? ` sinds ${formatDate(r.stale_since)}` : ""}. Verwijder de app uit de catalogus als ze echt weg is.`}
                        >
                          verouderd
                        </Badge>
                      )}
                      {r.cluster.length > 0 && (
                        <Badge
                          tone="info"
                          title="Nodes van hetzelfde Proxmox-cluster: één realm en één break-glass account voor allemaal"
                        >
                          cluster · {r.cluster.length + 1} nodes
                        </Badge>
                      )}
                      {r.url && <div className="muted small mono">{r.url}</div>}
                      {r.cluster.length > 0 && (
                        <div className="muted small">
                          Ook: {r.cluster.map((n) => n.name).join(", ")}
                        </div>
                      )}
                    </td>
                    <td title={r.current_detail}>
                      <Badge>{r.current_label}</Badge>
                    </td>
                    <td title={r.recommended_reason}>
                      {METHOD_LABEL[r.target_method]}
                      {r.target_overridden && (
                        <div className="muted small">
                          aanbevolen: {METHOD_LABEL[r.recommended_method]}
                        </div>
                      )}
                    </td>
                    <td>
                      {r.target_method === "keep_local" ? (
                        <span className="muted">—</span>
                      ) : (
                        <BreakglassBadge row={r} />
                      )}
                    </td>
                    <td>
                      <StatusBadge status={r.status} />
                      {r.can_migrate && (
                        <Badge tone="info" title="Klaar om om te zetten">
                          klaar
                        </Badge>
                      )}
                    </td>
                    <td>
                      <button
                        className="btn btn-ghost"
                        onClick={() => setOpen(r)}
                      >
                        Openen
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {staleCount > 0 && (
          <label className="row small muted">
            <input type="checkbox" checked={showStale} onChange={(e) => setShowStale(e.target.checked)} />{" "}
            Verouderde apps tonen ({staleCount}): ze staan niet meer in NPM en tellen niet mee.
          </label>
        )}
      </Card>
      {me?.is_admin && data.data?.authentik_configured && <AuthentikCleanupCard />}
      {open && <DetailDialog initial={open} onClose={() => setOpen(null)} />}
    </>
  );
}
