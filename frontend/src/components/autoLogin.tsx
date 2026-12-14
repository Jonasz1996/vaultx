import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { AppLogin, AppLoginConfig, AppLoginInput, AppLoginPlan, AppLoginState, Application } from "../api/types";
import { AccessPicker } from "./npmProtection";
import { Card, Empty, ErrorBox, Loading, Modal } from "./ui";
import { t, useT } from "../i18n";

function accessText(login: AppLogin): string {
  if (login.access === "all") return t("ssoMigration.accessText.allAuthentikUsers");
  return login.groups.join(", ") || login.access;
}

function PlanView({ plan }: { plan: AppLoginPlan }) {
  const t = useT();
  return (
    <>
      {plan.checks.length > 0 && (
        <ul className="checks">
          {plan.checks.map((c, i) => (
            <li key={`${c.code}-${i}`} className={`check-${c.level}`} title={c.code}>
              {c.message}
            </li>
          ))}
        </ul>
      )}
      {plan.steps.length > 0 && (
        <div>
          <strong>{t("ssoMigration.planView.whatVaultxDoes")}</strong>
          <ol className="steps">
            {plan.steps.map((s) => (
              <li key={s}>{s}</li>
            ))}
          </ol>
        </div>
      )}
    </>
  );
}

function SetupDialog({
  orgId,
  base,
  state,
  onClose,
  onDone,
}: {
  orgId: string;
  base: string;
  state: AppLoginState;
  onClose: () => void;
  onDone: (login: AppLogin) => void;
}) {
  const t = useT();
  const [appUrl, setAppUrl] = useState(state.suggested_app_url ?? "");
  const [access, setAccess] = useState("organization");
  const [redirects, setRedirects] = useState("");
  const input = (): AppLoginInput => ({
    redirect_uris: redirects
      .split("\n")
      .map((r) => r.trim())
      .filter(Boolean),
    access,
    app_url: appUrl.trim() || null,
  });
  const preview = useMutation({ mutationFn: () => api.post<AppLoginPlan>(`${base}/preview`, input()) });
  const apply = useMutation({
    mutationFn: () => api.post<AppLogin>(base, input()),
    onSuccess: onDone,
  });
  const reset = () => {
    preview.reset();
    apply.reset();
  };
  const set = <T,>(fn: (v: T) => void) => (v: T) => {
    fn(v);
    reset();
  };
  const plan = preview.data;

  return (
    <Modal title={t("ssoMigration.setupDialog.setUpAutomaticLogin")} open onClose={onClose} wide>
      <div className="form">
        <div className="info-box small">
          {t("ssoMigration.setupDialog.theAppSignsIn")}
        </div>
        <label className="field">
          <span>{t("ssoMigration.setupDialog.urlOfTheApp")}</span>
          <input value={appUrl} onChange={(e) => set(setAppUrl)(e.target.value)} placeholder="https://app.example.be" />
        </label>
        <label className="field">
          <span>{t("ssoMigration.setupDialog.redirectUrisOfThe")}</span>
          <textarea
            rows={3}
            value={redirects}
            onChange={(e) => set(setRedirects)(e.target.value)}
            placeholder={`${(appUrl.trim() || "https://app.example.be").replace(/\/+$/, "")}/oauth/callback`}
          />
          <small className="muted">
            {t("ssoMigration.setupDialog.foundInTheApps")}
          </small>
        </label>
        <AccessPicker orgId={orgId} value={access} onChange={set(setAccess)} label={t("ssoMigration.setupDialog.whoMaySignIn")} />
        {plan && <PlanView plan={plan} />}
        <ErrorBox error={preview.error ?? apply.error} />
        <div className="form-actions row">
          <button className="btn" onClick={onClose}>
            {t("common.cancel")}
          </button>
          {!plan ? (
            <button className="btn btn-primary" disabled={preview.isPending} onClick={() => preview.mutate()}>
              {preview.isPending ? t("common.busy") : t("ssoMigration.setupDialog.viewPreview")}
            </button>
          ) : (
            <button className="btn btn-primary" disabled={!plan.can_apply || apply.isPending} onClick={() => apply.mutate()}>
              {apply.isPending ? t("ssoMigration.setupDialog.workingOneMoment") : t("ssoMigration.setupDialog.setUp")}
            </button>
          )}
        </div>
      </div>
    </Modal>
  );
}

export function ConfigDialog({ base, onClose }: { base: string; onClose: () => void }) {
  const t = useT();
  const cfg = useQuery({
    queryKey: ["app-login-config", base],
    queryFn: () => api.get<AppLoginConfig>(`${base}/config`),
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  return (
    <Modal title={t("ssoMigration.configDialog.settingsForTheApp")} open onClose={onClose} wide>
      {cfg.isLoading ? (
        <Loading />
      ) : !cfg.data ? (
        <ErrorBox error={cfg.error} />
      ) : (
        <div className="form">
          <div className="warn-box small">
            {t("ssoMigration.configDialog.containsTheClientSecret")}
          </div>
          <p className="small">
            {t("ssoMigration.configDialog.fillThisInUnder")}
          </p>
          <div>
            <div className="row">
              <strong>{t("ssoMigration.configDialog.config")}</strong>
              <button className="btn btn-ghost small" onClick={() => void navigator.clipboard?.writeText(cfg.data.text)}>
                {t("common.copy")}
              </button>
            </div>
            <pre className="snippet">{cfg.data.text}</pre>
          </div>
        </div>
      )}
    </Modal>
  );
}

function RemoveDialog({
  base,
  login,
  onClose,
  onDone,
}: {
  base: string;
  login: AppLogin;
  onClose: () => void;
  onDone: (rest: AppLogin | null) => void;
}) {
  const t = useT();
  const remove = useMutation({
    mutationFn: () => api.post<AppLogin | null>(`${base}/remove`),
    onSuccess: onDone,
  });
  return (
    <Modal title={t("ssoMigration.removeDialog.removeAutomaticLogin")} open onClose={onClose}>
      <div className="form">
        <p>
          {t("ssoMigration.removeDialog.vaultxDeletesInAuthentik")}{" "}<code>{login.application_slug}</code>{" "}{t("ssoMigration.removeDialog.andProviderThenAlso", { provider_name: login.provider_name })}
        </p>
        <ErrorBox error={remove.error} />
        <div className="form-actions row">
          <button className="btn" onClick={onClose}>
            {t("common.cancel")}
          </button>
          <button className="btn btn-danger" disabled={remove.isPending} onClick={() => remove.mutate()}>
            {remove.isPending ? t("common.busy") : t("ssoMigration.removeDialog.remove")}
          </button>
        </div>
      </div>
    </Modal>
  );
}

export function AutoLoginCard({ orgId, app, manage }: { orgId: string; app: Application; manage: boolean }) {
  const t = useT();
  const base = `/api/v1/organizations/${orgId}/applications/${app.id}/login`;
  const qc = useQueryClient();
  const state = useQuery({ queryKey: ["app-login", app.id], queryFn: () => api.get<AppLoginState>(base) });
  const [dialog, setDialog] = useState<"setup" | "config" | "remove" | null>(null);
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["app-login", app.id] });
    void qc.invalidateQueries({ queryKey: ["app", app.id] });
    void qc.invalidateQueries({ queryKey: ["catalog"] });
    void qc.invalidateQueries({ queryKey: ["audit", "app", app.id] });
  };

  let body;
  if (state.isLoading) body = <Loading />;
  else if (!state.data) body = <ErrorBox error={state.error} />;
  else if (!state.data.login) {
    body = !state.data.configured ? (
      <Empty>
        {t("ssoMigration.autoLoginCard.theAuthentikApiIs")}{" "}<a href="/instellingen/integraties">{t("ssoMigration.autoLoginCard.integrationsAuthentikApi")}</a>.
      </Empty>
    ) : (
      <div className="form">
        <p className="muted">
          {t("ssoMigration.autoLoginCard.notSetUpYet", { name: app.name })}
        </p>
        {manage && (
          <div className="row">
            <button className="btn btn-primary" onClick={() => setDialog("setup")}>
              {t("ssoMigration.autoLoginCard.setUpAutomaticLogin")}
            </button>
          </div>
        )}
      </div>
    );
  } else {
    const l = state.data.login;
    body = (
      <div className="form">
        {l.cleanup_error && (
          <div className="error-box">
            {t("ssoMigration.autoLoginCard.cleaningUpInAuthentik", { cleanup_error: l.cleanup_error })}
          </div>
        )}
        <dl className="kv">
          <dt>{t("ssoMigration.autoLoginCard.app")}</dt>
          <dd className="mono small">{l.app_url}</dd>
          <dt>{t("ssoMigration.autoLoginCard.redirectUri")}</dt>
          <dd className="mono small">{l.redirect_uris.join(", ")}</dd>
          <dt>{t("ssoMigration.autoLoginCard.authentik")}</dt>
          <dd>
            <span>
              {t("ssoMigration.autoLoginCard.providerApplication", { provider_name: l.provider_name })}{" "}<code>{l.application_slug}</code>
            </span>
            <span className="muted small mono">{t("ssoMigration.autoLoginCard.client", { client_id: l.client_id })}</span>
          </dd>
          <dt>{t("ssoMigration.autoLoginCard.allowedToSignIn")}</dt>
          <dd>{accessText(l)}</dd>
        </dl>
        <p className="muted small">
          {manage
            ? t("ssoMigration.autoLoginCard.theAppItselfDoesnt")
            : t("ssoMigration.autoLoginCard.anAdministratorFillsIn")}
        </p>
        {manage && (
          <div className="row wrap">
            <button className="btn" onClick={() => setDialog("config")}>
              {t("ssoMigration.autoLoginCard.showSettings")}
            </button>
            <button className="btn btn-danger" onClick={() => setDialog("remove")}>
              {t("ssoMigration.autoLoginCard.remove")}
            </button>
          </div>
        )}
      </div>
    );
  }

  return (
    <Card title={t("ssoMigration.autoLoginCard.automaticLogin")}>
      {body}
      {dialog === "setup" && state.data && (
        <SetupDialog
          orgId={orgId}
          base={base}
          state={state.data}
          onClose={() => setDialog(null)}
          onDone={() => {
            refresh();
            setDialog("config");
          }}
        />
      )}
      {dialog === "config" && (
        <ConfigDialog
          base={base}
          onClose={() => {
            setDialog(null);
            refresh();
          }}
        />
      )}
      {dialog === "remove" && state.data?.login && (
        <RemoveDialog
          base={base}
          login={state.data.login}
          onClose={() => setDialog(null)}
          onDone={() => {
            refresh();
            setDialog(null);
          }}
        />
      )}
    </Card>
  );
}
