// Fase 6: een nieuwe app in één stap online zetten via NPM (host, certificaat, Authentik, catalogus),
// en een app die VaultX publiceerde weer offline halen.
import { useMutation, useQuery } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { api } from "../api/client";
import type {
  DiscoveredHost,
  NpmCertificate,
  NpmChange,
  NpmConnection,
  PublishPlan,
  PublishRequest,
  UnpublishPlan,
} from "../api/types";
import { AccessPicker, ChangeResult, renderConfig } from "./npmProtection";
import { ErrorBox, Loading, Modal } from "./ui";
import { t } from "../i18n";

function themeFor(template: string | null, name: string): string {
  if (!template) return "";
  const slug = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "") || "app";
  return template.replaceAll("{app}", slug);
}

function covers(cert: NpmCertificate, domain: string): boolean {
  const d = domain.trim().toLowerCase();
  return cert.domain_names.some((n) => {
    const name = n.toLowerCase();
    if (name === d) return true;
    return name.startsWith("*.") && d.endsWith(name.slice(1)) && !d.slice(0, -name.length + 1).includes(".");
  });
}

function Checks({ checks }: { checks: PublishPlan["checks"] }) {
  if (!checks.length) return null;
  return (
    <ul className="checks">
      {checks.map((c) => (
        <li key={c.code} className={`check-${c.level}`} title={c.code}>
          {c.message}
        </li>
      ))}
    </ul>
  );
}

function Steps({ title, steps }: { title: string; steps: string[] }) {
  if (!steps.length) return null;
  return (
    <div>
      <strong>{title}</strong>
      <ol className="steps">
        {steps.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ol>
    </div>
  );
}

const LETSENCRYPT = -1;

export function PublishDialog({
  base,
  orgId,
  conn,
  onClose,
  onDone,
}: {
  base: string;
  orgId: string;
  conn: NpmConnection;
  onClose: () => void;
  onDone: () => void;
}) {
  const certs = useQuery({
    queryKey: ["npm-certs", base],
    queryFn: () => api.get<NpmCertificate[]>(`${base}/certificates`),
    staleTime: 30_000,
  });
  const [form, setForm] = useState<PublishRequest>({
    name: "",
    domain: "",
    forward_scheme: "http",
    forward_host: "",
    forward_port: 80,
    certificate_id: 0,
    ssl_forced: true,
    websockets: true,
    block_exploits: true,
    security_headers: true,
    theme_css_url: null,
    description: null,
    protect: true,
    access: "organization",
  });
  // Zolang de beheerder het thema niet zelf aanpaste, volgt het de naam van de app.
  const [themeTouched, setThemeTouched] = useState(false);
  const [certTouched, setCertTouched] = useState(false);
  const [verify, setVerify] = useState(true);
  const set = <K extends keyof PublishRequest>(k: K, v: PublishRequest[K]) => setForm((f) => ({ ...f, [k]: v }));

  const theme = themeTouched ? (form.theme_css_url ?? "") : themeFor(conn.theme_css_template, form.name);
  const autoCert =
    !certTouched && form.domain.includes(".")
      ? ((certs.data ?? []).find((c) => covers(c, form.domain))?.id ?? 0)
      : form.certificate_id;
  // -1 in de keuzelijst: een nieuw Let's Encrypt-certificaat laten aanvragen via NPM.
  const request: PublishRequest = {
    ...form,
    certificate_id: Math.max(autoCert, 0),
    letsencrypt: autoCert === LETSENCRYPT,
    theme_css_url: theme.trim() || null,
    description: form.description?.trim() || null,
  };

  const preview = useMutation({
    mutationFn: (r: PublishRequest) => api.post<PublishPlan>(`${base}/publish/preview`, r),
  });
  const apply = useMutation({
    mutationFn: (r: PublishRequest) =>
      api.post<NpmChange>(`${base}/publish`, { ...r, verify: verify && preview.data?.probe_url !== null }),
    onSettled: onDone,
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    preview.mutate(request);
  };

  if (apply.data) {
    return (
      <Modal title={t("npmUi.publish.publishAppDomain", { domain: apply.data.domain })} open onClose={onClose} wide>
        <ChangeResult change={apply.data} />
        <div className="form-actions">
          <button className="btn" onClick={onClose}>
            {t("npmUi.publish.close")}
          </button>
        </div>
      </Modal>
    );
  }

  const plan = preview.data;
  if (plan) {
    const canVerify = plan.probe_url !== null;
    return (
      <Modal title={t("npmUi.publish.publishAppDomain", { domain: plan.domain })} open onClose={onClose} wide>
        <div className="form">
          <Checks checks={plan.checks} />
          <Steps
            title={plan.authentik ? t("npmUi.publish.whatVaultxDoesInAuthentik") : t("npmUi.publish.whatVaultxDoes")}
            steps={plan.steps}
          />
          {plan.can_apply && (
            <details>
              <summary>{t("npmUi.publish.viewTheConfigOfThe")}</summary>
              <pre>{renderConfig(plan.host)}</pre>
            </details>
          )}
          {plan.can_apply && (
            <label className="check">
              <input
                type="checkbox"
                checked={verify && canVerify}
                disabled={!canVerify}
                onChange={(e) => setVerify(e.target.checked)}
              />
              <span>
                {t("npmUi.publish.checkAndRollEverythingBack")}{" "}
                {canVerify && <span className="muted small mono">{plan.probe_url}</span>}
              </span>
            </label>
          )}
          <ErrorBox error={apply.error} />
          <div className="form-actions row">
            <button className="btn" onClick={() => preview.reset()} disabled={apply.isPending}>
              {t("npmUi.publish.back")}
            </button>
            <button
              className="btn btn-primary"
              disabled={!plan.can_apply || apply.isPending}
              onClick={() => apply.mutate(request)}
            >
              {apply.isPending ? t("npmUi.publish.workingPleaseWait") : t("npmUi.publish.publish")}
            </button>
          </div>
        </div>
      </Modal>
    );
  }

  return (
    <Modal title={t("npmUi.publish.publishApp")} open onClose={onClose} wide>
      <form className="form" onSubmit={submit}>
        <p className="muted small">
          {t("npmUi.publish.vaultxCreatesANewProxy")}
        </p>
        <div className="grid-form">
          <label className="field">
            <span>{t("npmUi.publish.name")}</span>
            <input required placeholder="Proxmox VE" value={form.name} onChange={(e) => set("name", e.target.value)} />
          </label>
          <label className="field">
            <span>{t("npmUi.publish.domain")}</span>
            <input
              required
              placeholder="pve.example.be"
              value={form.domain}
              onChange={(e) => set("domain", e.target.value.trim())}
            />
          </label>
        </div>
        <div className="grid-form grid-upstream">
          <label className="field">
            <span>Schema</span>
            <select
              value={form.forward_scheme}
              onChange={(e) => set("forward_scheme", e.target.value as "http" | "https")}
            >
              <option value="http">http</option>
              <option value="https">https</option>
            </select>
          </label>
          <label className="field">
            <span>App (host of IP)</span>
            <input
              required
              placeholder="192.168.0.10"
              value={form.forward_host}
              onChange={(e) => set("forward_host", e.target.value.trim())}
            />
          </label>
          <label className="field">
            <span>{t("npmUi.publish.port")}</span>
            <input
              required
              type="number"
              min={1}
              max={65535}
              value={form.forward_port}
              onChange={(e) => set("forward_port", Number(e.target.value))}
            />
          </label>
        </div>
        <label className="field">
          <span>{t("npmUi.publish.certificate")}</span>
          <select
            value={autoCert}
            onChange={(e) => {
              setCertTouched(true);
              set("certificate_id", Number(e.target.value));
            }}
          >
            <option value={0}>{t("npmUi.publish.noneHttpOnly")}</option>
            <option value={LETSENCRYPT}>{t("npmUi.publish.requestANewLetS")}</option>
            {(certs.data ?? []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.nice_name || c.domain_names.join(", ")}
                {form.domain && covers(c, form.domain) ? " ✓" : ""}
                {c.expires_on ? ` (${t("npmUi.publish.untilDate", { date: c.expires_on.slice(0, 10) })})` : ""}
              </option>
            ))}
          </select>
          <small className="muted">
            {certs.isLoading
              ? t("npmUi.publish.fetchingCertificatesFromNpm")
              : autoCert === LETSENCRYPT
                ? t("npmUi.publish.npmRequestsTheCertificateWith")
                : certs.error
                  ? t("npmUi.publish.certificatesCanTBeFetched")
                  : t("npmUi.publish.aCertificateThatSAlready")}
          </small>
        </label>
        {autoCert !== 0 && (
          <label className="check">
            <input type="checkbox" checked={form.ssl_forced} onChange={(e) => set("ssl_forced", e.target.checked)} />
            {t("npmUi.publish.enforceTlsHttpToHttps")}
          </label>
        )}
        <label className="field">
          <span>{t("npmUi.publish.cssTheme")}</span>
          <input
            placeholder="https://css.example.be/app.css"
            value={theme}
            onChange={(e) => {
              setThemeTouched(true);
              set("theme_css_url", e.target.value);
            }}
          />
          <small className="muted">{t("npmUi.publish.optionalAStylesheetThatGoes")}</small>
        </label>
        <label className="field">
          <span>{t("npmUi.publish.description")}</span>
          <input
            placeholder={t("npmUi.publish.optionalForTheCatalog")}
            value={form.description ?? ""}
            onChange={(e) => set("description", e.target.value)}
          />
        </label>
        <fieldset className="form-group">
          <legend>{t("npmUi.publish.access")}</legend>
          <label className="check">
            <input type="checkbox" checked={form.protect} onChange={(e) => set("protect", e.target.checked)} />
            {t("npmUi.publish.protectWithAuthentik")}
          </label>
          {form.protect && conn.authentik_outpost_pk && (
            <AccessPicker orgId={orgId} value={form.access} onChange={(v) => set("access", v)} />
          )}
          {form.protect && !conn.authentik_outpost_pk && (
            <small className="muted">
              {t("npmUi.publish.thereSNoOutpostOn")}
            </small>
          )}
        </fieldset>
        <details>
          <summary>{t("npmUi.publish.moreOptions")}</summary>
          <div className="stack">
            <label className="check">
              <input
                type="checkbox"
                checked={form.security_headers}
                onChange={(e) => set("security_headers", e.target.checked)}
              />
              {t("npmUi.publish.securityHeaders")} (X-Frame-Options, nosniff, Referrer-Policy, frame-ancestors)
            </label>
            <label className="check">
              <input type="checkbox" checked={form.websockets} onChange={(e) => set("websockets", e.target.checked)} />
              Websockets
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={form.block_exploits}
                onChange={(e) => set("block_exploits", e.target.checked)}
              />
              Block Common Exploits
            </label>
          </div>
        </details>
        <ErrorBox error={preview.error} />
        <div className="form-actions row">
          <button type="button" className="btn" onClick={onClose}>
            {t("npmUi.publish.cancel")}
          </button>
          <button className="btn btn-primary" disabled={preview.isPending}>
            {preview.isPending ? t("npmUi.publish.checking") : t("npmUi.publish.preview")}
          </button>
        </div>
      </form>
    </Modal>
  );
}

export function UnpublishDialog({
  base,
  host,
  onClose,
  onDone,
}: {
  base: string;
  host: DiscoveredHost;
  onClose: () => void;
  onDone: () => void;
}) {
  const url = `${base}/hosts/${host.id}/unpublish`;
  const plan = useQuery({
    queryKey: ["npm-unpublish", host.id],
    queryFn: () => api.get<UnpublishPlan>(url),
    staleTime: 0,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const apply = useMutation({ mutationFn: () => api.post<NpmChange>(url, {}), onSettled: onDone });
  let body;
  if (apply.data) {
    body = (
      <>
        <ChangeResult change={apply.data} />
        <div className="form-actions">
          <button className="btn" onClick={onClose}>
            {t("npmUi.publish.close")}
          </button>
        </div>
      </>
    );
  } else if (plan.isLoading) {
    body = <Loading />;
  } else if (!plan.data) {
    body = <ErrorBox error={plan.error} />;
  } else {
    const p = plan.data;
    body = (
      <div className="form">
        <Checks checks={p.checks} />
        <Steps title={t("npmUi.publish.whatVaultxDoes")} steps={p.steps} />
        <ErrorBox error={apply.error} />
        <div className="form-actions row">
          <button className="btn" onClick={onClose}>
            {t("npmUi.publish.cancel")}
          </button>
          <button className="btn btn-danger" disabled={!p.can_apply || apply.isPending} onClick={() => apply.mutate()}>
            {apply.isPending ? t("npmUi.publish.working") : t("npmUi.publish.unpublish")}
          </button>
        </div>
      </div>
    );
  }
  return (
    <Modal title={t("npmUi.publish.unpublishV", { v: host.domain_names[0] })} open onClose={onClose} wide>
      {body}
    </Modal>
  );
}
