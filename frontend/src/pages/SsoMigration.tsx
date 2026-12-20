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
import { SsoInventory, currentLabel } from "../components/ssoInventory";
import { LdapLoginCard } from "../components/ldapLogin";
import { labels, locale, t as tx, useT } from "../i18n";

const METHOD_LABEL = labels("ssoMigration.methods", ["oidc", "ldap", "forward_auth", "keep_local"]) as Record<
  SsoMethod,
  string
>;

const STATUS_TONE = { local: "neutral", sso_active: "info", local_disabled: "good" } as const;
const STATUS_LABEL = labels("ssoMigration.statuses", Object.keys(STATUS_TONE));
const STATUS_INFO = {
  local: { get label() { return STATUS_LABEL.local; }, tone: STATUS_TONE.local },
  sso_active: { get label() { return STATUS_LABEL.sso_active; }, tone: STATUS_TONE.sso_active },
  local_disabled: { get label() { return STATUS_LABEL.local_disabled; }, tone: STATUS_TONE.local_disabled },
} as Record<string, { readonly label: string; tone: "neutral" | "good" | "info" }>;

const KEY = ["sso-migration"];

function StatusBadge({ status }: { status: SsoStatus }) {
  const s = STATUS_INFO[status];
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

function BreakglassBadge({ row }: { row: SsoMigration }) {
  const t = useT();
  const b = row.breakglass;
  if (!b.cipher_id) return <Badge tone="warn">{t("ssoMigration.breakglassBadge.missing")}</Badge>;
  if (!b.present) return <Badge tone="bad">{t("ssoMigration.breakglassBadge.vaultItemGone")}</Badge>;
  if (!b.tested_at) return <Badge tone="warn">{t("ssoMigration.breakglassBadge.notTested")}</Badge>;
  return (
    <Badge tone="good" title={t("ssoMigration.breakglassBadge.testedOn", { date: formatDate(b.tested_at) })}>
      {t("ssoMigration.breakglassBadge.tested")}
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
  const t = useT();
  const { key, request } = useWebVault();
  const qc = useQueryClient();
  const b = row.breakglass;
  const [username, setUsername] = useState(b.username ?? b.suggested_username);
  const [password, setPassword] = useState<string | null>(null);
  const [replacing, setReplacing] = useState(false);

  const create = useMutation({
    mutationFn: async () => {
      if (!key) throw new Error(t("ssoMigration.breakglassStep.unlockYourVaultFirst"));
      const pw = generatePassword({ ...GENERATOR_DEFAULTS, length: 28 });
      const item = emptyItem(1);
      item.name = t("ssoMigration.breakglassStep.breakGlass", { name: row.name });
      item.login.username = username.trim();
      item.login.password = pw;
      item.login.uris = row.url ? [{ uri: row.url, match: null }] : [];
      item.notes =
        t("ssoMigration.breakglassStep.localEmergencyAccountFor", { name: row.name }) +
        t("ssoMigration.breakglassStep.onlyUseItWhen", { toLocaleString: new Date().toLocaleString((locale() === "nl" ? "nl-BE" : locale())) });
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
      <h3>{t("ssoMigration.breakglassStep.1BreakGlassAccount")}</h3>
      {ok && !replacing ? (
        <dl className="kv">
          <dt>{t("ssoMigration.breakglassStep.account")}</dt>
          <dd className="mono">{b.username}</dd>
          <dt>{t("ssoMigration.breakglassStep.password")}</dt>
          <dd>
            {t("ssoMigration.breakglassStep.inYourVault")}{" "}<Link to="/vault">{t("ssoMigration.breakglassStep.breakGlass", { name: row.name })}</Link>
          </dd>
          <dt>{t("ssoMigration.breakglassStep.tested")}</dt>
          <dd>
            {b.tested_at ? (
              formatDate(b.tested_at)
            ) : (
              <Badge tone="warn">{t("ssoMigration.breakglassStep.notYet")}</Badge>
            )}
          </dd>
        </dl>
      ) : (
        <>
          {b.cipher_id && !b.present && (
            <div className="error-box">
              {t("ssoMigration.breakglassStep.theVaultItemOf")}
            </div>
          )}
          <p className="small muted">
            {t("ssoMigration.breakglassStep.aLocalAccountIn", { name: row.name })}
          </p>
          <label className="field">
            <span>{t("ssoMigration.breakglassStep.usernameInTheApp")}</span>
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
            />
          </label>
          {!key ? (
            <div className="warn-box small">
              {t("ssoMigration.breakglassStep.yourVaultIsLocked")}{" "}
              <Link to="/vault">{t("ssoMigration.breakglassStep.unlockItOnMy")}</Link>{" "}{t("ssoMigration.breakglassStep.andComeBackAfterwards")}
            </div>
          ) : (
            <div className="row">
              <button
                className="btn btn-primary"
                disabled={!username.trim() || create.isPending}
                onClick={() => create.mutate()}
              >
                {create.isPending
                  ? t("common.busy")
                  : t("ssoMigration.breakglassStep.createAPasswordAnd")}
              </button>
              {replacing && (
                <button className="btn" onClick={() => setReplacing(false)}>
                  {t("common.cancel")}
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
            {t("ssoMigration.breakglassStep.setThisPasswordIn", { name: row.name })}{" "}<code>{username}</code>{t("ssoMigration.breakglassStep.youllFindItIn")}
          </p>
          <div className="row">
            <code className="mono breakglass-password">{password}</code>
            <button
              className="btn btn-ghost small"
              onClick={() => void navigator.clipboard?.writeText(password)}
            >
              {t("common.copy")}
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
              {t("ssoMigration.breakglassStep.imSignedInTo", { name: row.name })}
            </button>
          )}
          <button className="btn btn-ghost" onClick={() => setReplacing(true)}>
            {t("ssoMigration.breakglassStep.newBreakGlassAccount")}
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
  const t = useT();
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
        <span>{t("ssoMigration.targetStep.targetMethod")}</span>
        <select
          value={row.target_overridden ? row.target_method : ""}
          disabled={save.isPending}
          onChange={(e) =>
            save.mutate((e.target.value || null) as SsoMethod | null)
          }
        >
          <option value="">
            {t("ssoMigration.targetStep.recommended", { value: METHOD_LABEL[row.recommended_method] })}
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
  const t = useT();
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
      <h3>{t("ssoMigration.migrateStep.2Convert")}</h3>
      {row.upgrade_pending && row.status === "local" && (
        <p className="small info-box">
          {t("ssoMigration.migrateStep.authentikIsAlreadyIn", { value: METHOD_LABEL[method] })}
        </p>
      )}
      {row.status !== "local" ? (
        <p className="small">
          {t("ssoMigration.migrateStep.converted")}
          {row.applied_method
            ? t("ssoMigration.migrateStep.to", { value: METHOD_LABEL[row.applied_method as SsoMethod] ?? row.applied_method })
            : ""}
          {row.applied_at ? t("ssoMigration.migrateStep.on", { date: formatDate(row.applied_at) }) : ""}.{" "}
          {row.auto_login && (
            <button
              className="btn btn-ghost small"
              onClick={() => setShowConfig(true)}
            >
              {t("ssoMigration.migrateStep.showSettings")}
            </button>
          )}
        </p>
      ) : method === "keep_local" ? (
        <p className="small muted">{t("ssoMigration.migrateStep.thisAppDeliberatelyStays")}</p>
      ) : (
        <>
          {method === "oidc" && (
            <label className="field">
              <span>{t("ssoMigration.migrateStep.redirectUrisOfThe")}</span>
              <textarea
                rows={2}
                value={redirects}
                onChange={(e) => {
                  setRedirects(e.target.value);
                  reset();
                }}
              />
              <small className="muted">
                {t("ssoMigration.migrateStep.authentikOnlyAcceptsExactly")}
              </small>
            </label>
          )}
          {method === "forward_auth" && (
            <p className="small">
              {t("ssoMigration.migrateStep.vaultxPutsAuthentikIn")}{" "}
              {row.hosts[0] ? <code>{row.hosts[0]}</code> : t("ssoMigration.migrateStep.theProxyHost")}{" "}{t("ssoMigration.migrateStep.inNpmWithA")}
            </p>
          )}
          {method === "ldap" && (
            <p className="small">
              {t("ssoMigration.migrateStep.ldapGoesThroughThe")}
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
              label={t("ssoMigration.migrateStep.whoMaySignIn")}
            />
          )}
          {plan && (
            <>
              <Checks checks={plan.checks} />
              {plan.steps.length > 0 && (
                <div>
                  <strong>{t("ssoMigration.migrateStep.dryRunWhatVaultx")}</strong>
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
                {preview.isPending ? t("common.busy") : t("ssoMigration.migrateStep.dryRun")}
              </button>
            ) : (
              <>
                <button className="btn" onClick={reset}>
                  {t("ssoMigration.migrateStep.again")}
                </button>
                <button
                  className="btn btn-primary"
                  disabled={!plan.can_apply || apply.isPending}
                  onClick={() => apply.mutate()}
                >
                  {apply.isPending ? t("ssoMigration.migrateStep.workingOneMoment") : t("ssoMigration.migrateStep.convert")}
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
  const t = useT();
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
      <h3>{t("ssoMigration.statusStep.3SwitchOffLocal")}</h3>
      <p className="small">{row.disable_local}</p>
      <div className="row wrap">
        {row.status === "sso_active" && (
          <button
            className="btn btn-primary"
            disabled={set.isPending}
            onClick={() => set.mutate("local_disabled")}
          >
            {t("ssoMigration.statusStep.markLocalLoginAs")}
          </button>
        )}
        {row.status === "local_disabled" && (
          <button
            className="btn"
            disabled={set.isPending}
            onClick={() => set.mutate("sso_active")}
          >
            {t("ssoMigration.statusStep.localLoginIsOn")}
          </button>
        )}
        {row.status === "local" && row.current_method !== "local" && !row.upgrade_pending && (
          <button
            className="btn"
            disabled={set.isPending}
            onClick={() => set.mutate("sso_active")}
          >
            {t("ssoMigration.statusStep.ssoAlreadyWorksSet")}
          </button>
        )}
        {row.status !== "local" && !rollbackPlan && (
          <button
            className="btn btn-ghost"
            disabled={preview.isPending}
            onClick={() => preview.mutate()}
          >
            {preview.isPending ? t("common.busy") : t("ssoMigration.statusStep.rollBackSso")}
          </button>
        )}
      </div>
      {row.status !== "local" && !rollbackPlan && (
        <small className="muted">
          {t("ssoMigration.statusStep.rollingBackFirstShows")}
        </small>
      )}
      {rollbackPlan && (
        <div className="card">
          <strong>
            {t("ssoMigration.statusStep.rollBackToLocal", { value: METHOD_LABEL[rollbackPlan.method] })}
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
              {t("common.cancel")}
            </button>
            <button
              className="btn btn-danger"
              disabled={!rollbackPlan.can_apply || rollback.isPending}
              onClick={() => rollback.mutate()}
            >
              {rollback.isPending ? t("ssoMigration.statusStep.workingOneMoment") : t("ssoMigration.statusStep.rollBack")}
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
  const t = useT();
  const qc = useQueryClient();
  const [row, setRow] = useState(initial);
  const onChange = (r: SsoMigration) => {
    setRow(r);
    void qc.invalidateQueries({ queryKey: KEY });
  };
  return (
    <Modal title={t("ssoMigration.detailDialog.ssoMigration", { name: row.name })} open onClose={onClose} wide>
      <div className="form">
        <dl className="kv">
          <dt>{t("ssoMigration.detailDialog.now")}</dt>
          <dd>
            <Badge>{currentLabel(row)}</Badge>{" "}
            <span className="small muted">{row.current_detail}</span>
          </dd>
          <dt>{t("ssoMigration.detailDialog.status")}</dt>
          <dd>
            <StatusBadge status={row.status} />
          </dd>
          {row.url && (
            <>
              <dt>{t("ssoMigration.detailDialog.url")}</dt>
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
            <strong>{t("ssoMigration.detailDialog.doubleLogin")}</strong>{" "}{t("ssoMigration.detailDialog.signsInThroughAuthentik", { name: row.name, join: row.double_login!.join(", ") })}{" "}<em>{t("ssoMigration.detailDialog.removeProtection")}</em>{" "}{t("ssoMigration.detailDialog.onTheNpmPage")}{" "}<em>{t("ssoMigration.detailDialog.manageNpm")}</em>{" "}{t("ssoMigration.detailDialog.theHost")}{" "}<em>Advanced</em>{" "}{t("ssoMigration.detailDialog.vaultxAsksForConfirmation")}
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
            <strong>{t("ssoMigration.detailDialog.inItself", { name: row.name })}</strong>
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
  const t = useT();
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
        title={t("ssoMigration.ssoMigrationPage.ssoMigration")}
        subtitle={t("ssoMigration.ssoMigrationPage.perAppFromLocal")}
      />
      {data.data && (
        <div className="stats">
          <div className="stat">
            <div className="stat-value">{items.length}</div>
            <div className="stat-label">{t("ssoMigration.ssoMigrationPage.apps")}</div>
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
          {t("ssoMigration.ssoMigrationPage.theAuthentikApiIs")}{" "}<a href="/instellingen/integraties">{t("ssoMigration.ssoMigrationPage.integrationsAuthentikApi")}</a>{t("ssoMigration.ssoMigrationPage.youCanAlreadyPrepare")}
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
              <option value="">{t("ssoMigration.ssoMigrationPage.allOrganizations")}</option>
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
              ? t("ssoMigration.ssoMigrationPage.noAppsInThe")
              : t("ssoMigration.ssoMigrationPage.noAppsInOrganizations")}
          </Empty>
          <QuickNpmSetup />
          </>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("ssoMigration.ssoMigrationPage.app")}</th>
                  <th>{t("ssoMigration.ssoMigrationPage.now")}</th>
                  <th>{t("ssoMigration.ssoMigrationPage.target")}</th>
                  <th>{t("ssoMigration.ssoMigrationPage.breakGlass")}</th>
                  <th>{t("ssoMigration.ssoMigrationPage.status")}</th>
                  <th>
                    <span className="sr-only">{t("ssoMigration.ssoMigrationPage.actions")}</span>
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
                        <Badge tone="warn" title={t("ssoMigration.ssoMigrationPage.alwaysConvertLast")}>
                          {t("ssoMigration.ssoMigrationPage.last")}
                        </Badge>
                      )}
                      {(r.double_login?.length ?? 0) > 0 && (
                        <Badge tone="warn" title={t("ssoMigration.ssoMigrationPage.alsoForwardAuthOn", { join: r.double_login!.join(", ") })}>
                          {t("ssoMigration.ssoMigrationPage.doubleLogin")}
                        </Badge>
                      )}
                      {r.stale && (
                        <Badge
                          title={tx("ui.ssoMigration.noLongerInNpmWord", { word: r.stale_since ? t("ssoMigration.ssoMigrationPage.since", { date: formatDate(r.stale_since) }) : "" })}
                        >
                          {t("ssoMigration.ssoMigrationPage.stale")}
                        </Badge>
                      )}
                      {r.cluster.length > 0 && (
                        <Badge
                          tone="info"
                          title={t("ssoMigration.ssoMigrationPage.nodesOfTheSame")}
                        >
                          {t("ssoMigration.ssoMigrationPage.clusterNodes", { length: r.cluster.length + 1 })}
                        </Badge>
                      )}
                      {r.url && <div className="muted small mono">{r.url}</div>}
                      {r.cluster.length > 0 && (
                        <div className="muted small">
                          {t("ssoMigration.ssoMigrationPage.also", { join: r.cluster.map((n) => n.name).join(", ") })}
                        </div>
                      )}
                    </td>
                    <td title={r.current_detail}>
                      <Badge>{currentLabel(r)}</Badge>
                    </td>
                    <td title={r.recommended_reason}>
                      {METHOD_LABEL[r.target_method]}
                      {r.target_overridden && (
                        <div className="muted small">
                          {t("ssoMigration.ssoMigrationPage.recommended", { value: METHOD_LABEL[r.recommended_method] })}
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
                        <Badge tone="info" title={t("ssoMigration.ssoMigrationPage.readyToConvert")}>
                          {t("ssoMigration.ssoMigrationPage.ready")}
                        </Badge>
                      )}
                    </td>
                    <td>
                      <button
                        className="btn btn-ghost"
                        onClick={() => setOpen(r)}
                      >
                        {t("ssoMigration.ssoMigrationPage.open")}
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
            <input type="checkbox" checked={showStale} onChange={(e) => setShowStale(e.target.checked)} />{" "}{t("ssoMigration.ssoMigrationPage.showStaleAppsThey", { staleCount })}
          </label>
        )}
      </Card>
      {me?.is_admin && data.data?.authentik_configured && <AuthentikCleanupCard />}
      {open && <DetailDialog initial={open} onClose={() => setOpen(null)} />}
    </>
  );
}
