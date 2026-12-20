// SSO stap 2: de LDAP-outpost van Authentik opzetten vanuit VaultX, voor apps zonder OIDC
// (OPNsense, TrueNAS). Authentik blijft de enige gebruikersdirectory.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type {
  LdapConfig,
  LdapDeployment,
  LdapInput,
  LdapMfa,
  LdapPlan,
  LdapSetup,
  LdapState,
  LdapTestResult,
} from "../api/types";
import { formatDate } from "../format";
import { emptyItem, encryptCipher, type RawCipher } from "../vault/items";
import { useWebVault } from "../vault/webSession";
import { AccessPicker } from "./npmProtection";
import { Badge, Card, ErrorBox, Loading, Modal } from "./ui";
import { t as tx, useT } from "../i18n";

function Checks({ plan }: { plan: LdapPlan }) {
  const t = useT();
  return (
    <>
      {plan.checks.length > 0 && (
        <ul className="checks">
          {plan.checks.map((c, i) => (
            <li
              key={`${c.code}-${i}`}
              className={`check-${c.level}`}
              title={c.code}
            >
              {c.message}
            </li>
          ))}
        </ul>
      )}
      <strong>{t("ssoMigration.checks.dryRunWhatVaultx")}</strong>
      <ol className="steps">
        {plan.steps.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ol>
    </>
  );
}

function SetupForm({
  orgId,
  base,
  state,
  onDone,
}: {
  orgId: string;
  base: string;
  state: LdapState;
  onDone: () => void;
}) {
  const t = useT();
  const [baseDn, setBaseDn] = useState(state.suggested_base_dn);
  const [url, setUrl] = useState("");
  const [verify, setVerify] = useState(true);
  const [access, setAccess] = useState("organization");
  const [conn, setConn] = useState("");
  const input = (): LdapInput => ({
    base_dn: baseDn.trim(),
    access,
    ldap_url: url.trim() || null,
    verify_tls: verify,
    service_connection: conn || null,
  });
  const preview = useMutation({
    mutationFn: () => api.post<LdapPlan>(`${base}/preview`, input()),
  });
  const apply = useMutation({
    mutationFn: () => api.post<LdapSetup>(base, input()),
    onSuccess: onDone,
  });
  const reset = () => {
    preview.reset();
    apply.reset();
  };
  const on =
    <T,>(fn: (v: T) => void) =>
    (v: T) => {
      fn(v);
      reset();
    };
  const plan = preview.data;
  return (
    <div className="form">
      <p className="small muted">
        {t("ssoMigration.setupForm.forAppsWithoutOidc")}
      </p>
      <div className="grid-form">
        <label className="field">
          <span>{t("ssoMigration.setupForm.baseDn")}</span>
          <input
            value={baseDn}
            onChange={(e) => on(setBaseDn)(e.target.value)}
          />
        </label>
        <label className="field">
          <span>{t("ssoMigration.setupForm.addressOfTheOutpost")}</span>
          <input
            value={url}
            placeholder="ldaps://192.168.1.162:636"
            onChange={(e) => on(setUrl)(e.target.value)}
          />
          <small className="muted">
            {t("ssoMigration.setupForm.youCanFillThis")}
          </small>
        </label>
        <label className="field">
          <span>{t("ssoMigration.setupForm.deploy")}</span>
          <select value={conn} onChange={(e) => on(setConn)(e.target.value)}>
            <option value="">{t("ssoMigration.setupForm.yourselfDockerComposeSnippet")}</option>
            {state.service_connections.map((c) => (
              <option key={c.pk} value={c.pk}>
                {t("ssoMigration.setupForm.byAuthentikThrough", { name: c.name })}
              </option>
            ))}
          </select>
        </label>
        <label className="field checkbox">
          <input
            type="checkbox"
            checked={verify}
            onChange={(e) => on(setVerify)(e.target.checked)}
          />
          <span>{t("ssoMigration.setupForm.verifyTheTlsCertificate")}</span>
        </label>
      </div>
      <AccessPicker
        orgId={orgId}
        value={access}
        onChange={on(setAccess)}
        label={t("ssoMigration.setupForm.whoMayBindOver")}
      />
      {plan && <Checks plan={plan} />}
      <ErrorBox error={preview.error ?? apply.error} />
      <div className="row">
        {!plan ? (
          <button
            className="btn btn-primary"
            disabled={preview.isPending}
            onClick={() => preview.mutate()}
          >
            {preview.isPending ? t("common.busy") : t("ssoMigration.setupForm.dryRun")}
          </button>
        ) : (
          <>
            <button className="btn" onClick={reset}>
              {t("ssoMigration.setupForm.again")}
            </button>
            <button
              className="btn btn-primary"
              disabled={!plan.can_apply || apply.isPending}
              onClick={() => apply.mutate()}
            >
              {apply.isPending
                ? t("ssoMigration.setupForm.workingOneMoment")
                : t("ssoMigration.setupForm.setUpLdapOutpost")}
            </button>
          </>
        )}
      </div>
    </div>
  );
}

function DeploymentDialog({
  base,
  onClose,
}: {
  base: string;
  onClose: () => void;
}) {
  const t = useT();
  const dep = useQuery({
    queryKey: ["ldap-deployment", base],
    queryFn: () => api.get<LdapDeployment>(`${base}/deployment`),
    staleTime: 0,
    gcTime: 0,
  });
  return (
    <Modal title={t("ssoMigration.deploymentDialog.deployLdapOutpost")} open onClose={onClose} wide>
      {dep.isLoading ? (
        <Loading />
      ) : !dep.data ? (
        <ErrorBox error={dep.error} />
      ) : (
        <div className="form">
          <div>
            <strong>{t("ssoMigration.deploymentDialog.status")}</strong>{" "}
            {dep.data.health.length ? (
              dep.data.health.map((h) => (
                <Badge key={h.hostname ?? "?"} tone="good">
                  {h.hostname} · {h.version} ·{" "}
                  {h.last_seen ? formatDate(h.last_seen) : "?"}
                </Badge>
              ))
            ) : (
              <Badge tone="warn">{t("ssoMigration.deploymentDialog.notConnectedYet")}</Badge>
            )}
          </div>
          {dep.data.compose ? (
            <>
              <div className="warn-box small">
                {t("ssoMigration.deploymentDialog.containsTheOutpostsToken")}
              </div>
              <p className="small">
                {t("ssoMigration.deploymentDialog.startThisOnA")}
              </p>
              <div className="row">
                <strong>docker-compose.yml</strong>
                <button
                  className="btn btn-ghost small"
                  onClick={() =>
                    void navigator.clipboard?.writeText(dep.data.compose ?? "")
                  }
                >
                  {t("common.copy")}
                </button>
              </div>
              <pre className="snippet">{dep.data.compose}</pre>
            </>
          ) : (
            <p className="small">
              {t("ssoMigration.deploymentDialog.authentikDeploysTheOutpost")}
            </p>
          )}
        </div>
      )}
    </Modal>
  );
}

function ConfigDialog({
  base,
  onClose,
}: {
  base: string;
  onClose: () => void;
}) {
  const t = useT();
  const { key, request } = useWebVault();
  const qc = useQueryClient();
  const cfg = useQuery({
    queryKey: ["ldap-config", base],
    queryFn: () => api.get<LdapConfig>(`${base}/config`),
    staleTime: 0,
    gcTime: 0,
  });
  const save = useMutation({
    mutationFn: async () => {
      if (!key || !cfg.data) throw new Error(t("ssoMigration.configDialog.unlockYourVaultFirst"));
      const item = emptyItem(1);
      item.name = t("ssoMigration.configDialog.ldapBindAccountAuthentik");
      item.login.username = cfg.data.bind_dn ?? "";
      item.login.password = cfg.data.bind_password;
      item.login.uris = cfg.data.ldap_url
        ? [{ uri: cfg.data.ldap_url, match: null }]
        : [];
      item.notes = cfg.data.text;
      item.fields = [
        { name: "vx:invullen", value: "nee", type: 0, linkedId: null },
      ];
      await request<RawCipher>(
        "POST",
        "/api/ciphers",
        await encryptCipher(item, key),
      );
      void qc.invalidateQueries({ queryKey: ["webvault", "sync"] });
    },
  });
  return (
    <Modal title={t("ssoMigration.configDialog.ldapSettingsForApps")} open onClose={onClose} wide>
      {cfg.isLoading ? (
        <Loading />
      ) : !cfg.data ? (
        <ErrorBox error={cfg.error} />
      ) : (
        <div className="form">
          <div className="warn-box small">
            {t("ssoMigration.configDialog.containsTheBindPassword")}
          </div>
          <div className="row wrap">
            <strong>{t("ssoMigration.configDialog.settings")}</strong>
            <button
              className="btn btn-ghost small"
              onClick={() => void navigator.clipboard?.writeText(cfg.data.text)}
            >
              {t("common.copy")}
            </button>
            <button
              className="btn btn-ghost small"
              disabled={!key || save.isPending || save.isSuccess}
              onClick={() => save.mutate()}
            >
              {save.isSuccess
                ? t("ssoMigration.configDialog.savedInYourVault")
                : key
                  ? t("ssoMigration.configDialog.saveInMyVault")
                  : t("ssoMigration.configDialog.vaultLocked")}
            </button>
          </div>
          <ErrorBox error={save.error} />
          <pre className="snippet">{cfg.data.text}</pre>
        </div>
      )}
    </Modal>
  );
}

function TestBox({ base, onDone }: { base: string; onDone: () => void }) {
  const t = useT();
  const [user, setUser] = useState("");
  const [password, setPassword] = useState("");
  const test = useMutation({
    mutationFn: () =>
      api.post<LdapTestResult>(`${base}/test`, {
        username: user.trim() || null,
        password: password || null,
      }),
    onSuccess: () => {
      setPassword("");
      onDone();
    },
  });
  const r = test.data;
  return (
    <div className="form">
      <div className="grid-form">
        <label className="field">
          <span>{t("ssoMigration.testBox.alsoTestAUser")}</span>
          <input
            value={user}
            autoComplete="off"
            placeholder={t("ssoMigration.testBox.yourAuthentikUsername")}
            onChange={(e) => setUser(e.target.value)}
          />
        </label>
        <label className="field">
          <span>{t("ssoMigration.testBox.passwordOfThatUser")}</span>
          <input
            type="password"
            autoComplete="off"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <small className="muted">
            {t("ssoMigration.testBox.withTotpPassword123456")}
          </small>
        </label>
      </div>
      <div className="row">
        <button
          className="btn btn-primary"
          disabled={test.isPending}
          onClick={() => test.mutate()}
        >
          {test.isPending ? t("common.busy") : t("ssoMigration.testBox.testBind")}
        </button>
      </div>
      <ErrorBox error={test.error} />
      {r && (
        <div className={r.ok ? "info-box small" : "error-box"}>
          <div>{r.message}</div>
          {r.sample_users.length > 0 && (
            <div className="muted">{t("ssoMigration.testBox.users", { join: r.sample_users.join(", ") })}</div>
          )}
          {r.sample_groups.length > 0 && (
            <div className="muted">{t("ssoMigration.testBox.groups", { join: r.sample_groups.join(", ") })}</div>
          )}
          {r.user_message && (
            <div>
              {r.user_ok ? "✓" : "✗"} {r.user_message}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function AddressForm({
  base,
  setup,
  onDone,
}: {
  base: string;
  setup: LdapSetup;
  onDone: () => void;
}) {
  const t = useT();
  const [url, setUrl] = useState(setup.ldap_url ?? "");
  const [verify, setVerify] = useState(setup.verify_tls);
  const save = useMutation({
    mutationFn: () =>
      api.patch<LdapSetup>(base, {
        ldap_url: url.trim() || null,
        verify_tls: verify,
      }),
    onSuccess: onDone,
  });
  return (
    <div className="form">
      <div className="row wrap">
        <input
          value={url}
          placeholder="ldaps://192.168.1.162:636"
          onChange={(e) => setUrl(e.target.value)}
          aria-label={t("ssoMigration.addressForm.addressOfTheOutpost")}
        />
        <label className="row small">
          <input
            type="checkbox"
            checked={verify}
            onChange={(e) => setVerify(e.target.checked)}
          />{" "}{t("ssoMigration.addressForm.verifyTls")}
        </label>
        <button
          className="btn"
          disabled={save.isPending}
          onClick={() => save.mutate()}
        >
          {t("ssoMigration.addressForm.saveAddress")}
        </button>
      </div>
      <ErrorBox error={save.error} />
    </div>
  );
}

const MFA_MODE: Record<LdapMfa["mode"], [string, "good" | "warn" | "bad"]> = {
  required: ["authentikUi.ldapOutpost.mfaRequired", "good"],
  optional: ["authentikUi.ldapOutpost.mfaOptional", "warn"],
  none: ["authentikUi.ldapOutpost.mfaNone", "bad"],
};

// MFA op de LDAP-outpost: code achter het wachtwoord (wachtwoord;123456) of een Duo-push.
function MfaBox({ base, onDone }: { base: string; onDone: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const key = ["ldap-mfa", base];
  const [confirm, setConfirm] = useState(false);
  const mfa = useQuery({ queryKey: key, queryFn: () => api.get<LdapMfa>(`${base}/mfa`) });
  const done = (data: LdapMfa) => {
    qc.setQueryData(key, data);
    setConfirm(false);
    onDone();
  };
  const enforce = useMutation({ mutationFn: () => api.post<LdapMfa>(`${base}/mfa`), onSuccess: done });
  const relax = useMutation({ mutationFn: () => api.post<LdapMfa>(`${base}/mfa/relax`), onSuccess: done });
  if (mfa.isLoading) return <Loading />;
  if (!mfa.data) return <ErrorBox error={mfa.error} />;
  const m = mfa.data;
  const [labelKey, tone] = MFA_MODE[m.mode];
  const label = t(labelKey);
  const ways = [m.code && t("ssoMigration.mfaBox.codeAfterThePassword"), m.push && t("ssoMigration.mfaBox.duoPush")].filter(Boolean).join(` ${tx("authentikUi.ldapOutpost.or")} `);
  return (
    <div className="form">
      <div>
        <strong>{t("ssoMigration.mfaBox.secondFactorForLdap")}</strong> <Badge tone={tone}>{label}</Badge>{" "}
        {m.mode !== "none" && ways && <span className="small muted">({ways})</span>}{" "}
        {m.managed && <Badge tone="good">{t("ssoMigration.mfaBox.vaultxFlow")}</Badge>}
      </div>
      {m.messages.length > 0 && (
        <ul className="checks">
          {m.messages.map((t) => (
            <li key={t} className="check-warn">
              {t}
            </li>
          ))}
        </ul>
      )}
      <p className="small muted">
        {t("ssoMigration.mfaBox.withACodePassword")}<code>{t("authentikUi.ldapOutpost.passwordCodeExample")}</code>{t("ssoMigration.mfaBox.withDuoOnlyThe")}
      </p>
      {confirm && !m.managed && (
        <>
          <strong>{t("ssoMigration.mfaBox.dryRunWhatVaultx")}</strong>
          <ol className="steps">
            {m.plan.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
        </>
      )}
      <ErrorBox error={enforce.error ?? relax.error} />
      <div className="row wrap">
        {m.managed ? (
          <button className="btn" disabled={relax.isPending} onClick={() => relax.mutate()}>
            {relax.isPending ? t("common.busy") : t("ssoMigration.mfaBox.restoreThePreviousFlow")}
          </button>
        ) : m.leftover ? (
          <button className="btn" disabled={relax.isPending} onClick={() => relax.mutate()}>
            {relax.isPending ? t("common.busy") : t("ssoMigration.mfaBox.cleanUpTheVaultx")}
          </button>
        ) : confirm ? (
          <>
            <button className="btn" onClick={() => setConfirm(false)}>
              {t("common.cancel")}
            </button>
            <button className="btn btn-primary" disabled={enforce.isPending} onClick={() => enforce.mutate()}>
              {enforce.isPending ? t("common.busy") : t("ssoMigration.mfaBox.yesMakeMfaRequired")}
            </button>
          </>
        ) : (
          m.mode !== "required" && (
            <button className="btn" onClick={() => setConfirm(true)}>
              {t("ssoMigration.mfaBox.makeMfaRequired")}
            </button>
          )
        )}
      </div>
    </div>
  );
}

export function LdapOutpostCard({
  orgId,
  orgName,
}: {
  orgId: string;
  orgName?: string;
}) {
  const t = useT();
  const base = `/api/v1/organizations/${orgId}/ldap`;
  const qc = useQueryClient();
  const state = useQuery({
    queryKey: ["ldap", orgId],
    queryFn: () => api.get<LdapState>(base),
  });
  const [dialog, setDialog] = useState<"deploy" | "config" | "remove" | null>(
    null,
  );
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["ldap", orgId] });
    void qc.invalidateQueries({ queryKey: ["sso-migration"] });
  };
  const remove = useMutation({
    mutationFn: () => api.post<LdapSetup | null>(`${base}/remove`),
    onSuccess: () => {
      setDialog(null);
      refresh();
    },
  });

  let body;
  if (state.isLoading) body = <Loading />;
  else if (!state.data) body = <ErrorBox error={state.error} />;
  else if (!state.data.setup) {
    body = !state.data.configured ? (
      <p className="muted">
        {t("ssoMigration.ldapOutpostCard.theAuthentikApiIs")}{" "}<a href="/instellingen/integraties">{t("ssoMigration.ldapOutpostCard.integrationsAuthentikApi")}</a>.
      </p>
    ) : (
      <>
        {state.data.error && (
          <div className="error-box">{t("ssoMigration.ldapOutpostCard.authentik", { error: state.data.error })}</div>
        )}
        <SetupForm
          orgId={orgId}
          base={base}
          state={state.data}
          onDone={refresh}
        />
      </>
    );
  } else {
    const s = state.data.setup;
    body = (
      <div className="form">
        {s.cleanup_error && (
          <div className="error-box">
            {t("ssoMigration.ldapOutpostCard.cleaningUpInAuthentik", { cleanup_error: s.cleanup_error })}
          </div>
        )}
        <dl className="kv">
          <dt>{t("ssoMigration.ldapOutpostCard.authentik2")}</dt>
          <dd>
            {t("ssoMigration.ldapOutpostCard.providerOutpost", { provider_name: s.provider_name ?? "", outpost_name: s.outpost_name ?? "" })}{" "}
            {s.groups.length > 0 && (
              <span className="muted small">{t("ssoMigration.ldapOutpostCard.bind", { join: s.groups.join(", ") })}</span>
            )}
          </dd>
          <dt>{t("ssoMigration.ldapOutpostCard.bindDn")}</dt>
          <dd className="mono small">{s.bind_dn}</dd>
          <dt>{t("ssoMigration.ldapOutpostCard.baseDn")}</dt>
          <dd className="mono small">{s.base_dn}</dd>
          <dt>{t("ssoMigration.ldapOutpostCard.address")}</dt>
          <dd>
            <AddressForm
              key={s.ldap_url ?? ""}
              base={base}
              setup={s}
              onDone={refresh}
            />
          </dd>
          <dt>{t("ssoMigration.ldapOutpostCard.lastTest")}</dt>
          <dd>
            {s.last_test_at == null ? (
              <Badge tone="warn">{t("ssoMigration.ldapOutpostCard.notTestedYet")}</Badge>
            ) : (
              <>
                <Badge tone={s.last_test_ok ? "good" : "bad"}>
                  {s.last_test_ok ? tx("authentikUi.ldapOutpost.succeeded") : tx("authentikUi.ldapOutpost.failed")}
                </Badge>{" "}
                <span className="small muted">
                  {formatDate(s.last_test_at)} · {s.last_test_message}
                </span>
              </>
            )}
          </dd>
          <dt>{t("ssoMigration.ldapOutpostCard.monitoring")}</dt>
          <dd>
            {s.last_check_at == null ? (
              <span className="small muted">
                {s.ldap_url
                  ? t("ssoMigration.ldapOutpostCard.vaultxBindsEvery10")
                  : t("ssoMigration.ldapOutpostCard.startsOnceTheAddress")}
              </span>
            ) : (
              <>
                <Badge tone={s.last_check_ok ? "good" : "bad"}>
                  {s.last_check_ok ? tx("authentikUi.ldapOutpost.answers") : t("ssoMigration.ldapOutpostCard.doesntAnswer")}
                </Badge>{" "}
                <span className="small muted">
                  {s.failing_since && !s.last_check_ok
                    ? t("ssoMigration.ldapOutpostCard.since", { date: formatDate(s.failing_since) })
                    : ""}
                  {t("ssoMigration.ldapOutpostCard.last", { date: formatDate(s.last_check_at), value: s.last_check_ok ? "" : ` · ${s.last_check_message ?? ""}` })}
                </span>
              </>
            )}
          </dd>
        </dl>
        <TestBox base={base} onDone={refresh} />
        <MfaBox base={base} onDone={refresh} />
        <div className="row wrap">
          <button className="btn" onClick={() => setDialog("deploy")}>
            {t("ssoMigration.ldapOutpostCard.deploymentAndStatus")}
          </button>
          <button className="btn" onClick={() => setDialog("config")}>
            {t("ssoMigration.ldapOutpostCard.showLdapSettings")}
          </button>
          <button
            className="btn btn-danger"
            onClick={() => setDialog("remove")}
          >
            {t("ssoMigration.ldapOutpostCard.remove")}
          </button>
        </div>
      </div>
    );
  }

  return (
    <Card title={t("ssoMigration.ldapOutpostCard.authentikLdapOutpost", { value: orgName ? ` (${orgName})` : "" })}>
      {body}
      {dialog === "deploy" && (
        <DeploymentDialog base={base} onClose={() => setDialog(null)} />
      )}
      {dialog === "config" && (
        <ConfigDialog base={base} onClose={() => setDialog(null)} />
      )}
      {dialog === "remove" && (
        <Modal
          title={t("ssoMigration.ldapOutpostCard.removeLdapOutpost")}
          open
          onClose={() => setDialog(null)}
        >
          <div className="form">
            <p>
              {t("ssoMigration.ldapOutpostCard.vaultxDeletesInAuthentik")}
            </p>
            <ErrorBox error={remove.error} />
            <div className="form-actions row">
              <button className="btn" onClick={() => setDialog(null)}>
                {t("common.cancel")}
              </button>
              <button
                className="btn btn-danger"
                disabled={remove.isPending}
                onClick={() => remove.mutate()}
              >
                {remove.isPending ? t("common.busy") : t("ssoMigration.ldapOutpostCard.remove")}
              </button>
            </div>
          </div>
        </Modal>
      )}
    </Card>
  );
}
