// Punt 7 (30/11): een lege catalogus in één stap vullen. VaultX probeert eerst of NPM de gegevens
// aanvaardt, maakt zo nodig een organisatie ("Home", of "Thuis" in het Nederlands), bewaart de koppeling en
// synchroniseert meteen. Teksten in de naamruimte npmSetup (Integraties, Catalogus en SSO-migratie laden die).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { Card, ErrorBox } from "./ui";
import { useT } from "../i18n";

interface SetupStatus {
  organizations: number;
  npm_connections: number;
  applications: number;
  can_setup: boolean;
}

interface SetupResult {
  organization_id: string;
  organization_created: boolean;
  organization_name?: string;
  connection_id: string;
  sync: { hosts_total: number; applications_created: number; npm_version: string | null };
}

/** Aanbevolen: een apart NPM-account voor VaultX, zonder tweestapsverificatie. */
export function NpmAccountHint() {
  const t = useT();
  return (
    <div className="info-box small">
      <strong>{t("npmSetup.npmAccountHint.useASeparateNpm")}</strong>{t("npmSetup.npmAccountHint.withoutTwoStepVerification")}{" "}<em>Users</em> &gt; <em>Add User</em>{t("npmSetup.npmAccountHint.eG")}{" "}<code>vaultx@…</code>{t("npmSetup.npmAccountHint.notAnAdministratorTo")}{" "}<em>Permissions</em>{t("npmSetup.npmAccountHint.visibility")}{" "}<em>All Items</em>{" "}{t("npmSetup.npmAccountHint.and")}{" "}
      <em>View</em>{" "}{t("npmSetup.npmAccountHint.forProxyHostsRead")}{" "}<em>Manage</em>{" "}{t("npmSetup.npmAccountHint.onThePartsYou")}
    </div>
  );
}

export function QuickNpmSetup({ always = false, title }: { always?: boolean; title?: string }) {
  const t = useT();
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["setup"], queryFn: () => api.get<SetupStatus>("/api/v1/setup/status") });
  const [url, setUrl] = useState("http://");
  const [identity, setIdentity] = useState("");
  const [secret, setSecret] = useState("");
  const [verifyTls, setVerifyTls] = useState(true);
  const [done, setDone] = useState<SetupResult | null>(null);
  const [tested, setTested] = useState<{ ok: boolean; message: string } | null>(null);
  const test = useMutation({
    mutationFn: () =>
      api.post<{ ok: boolean; message: string }>("/api/v1/integrations/npm/test", {
        base_url: url,
        identity,
        secret,
        verify_tls: verifyTls,
      }),
    onSuccess: setTested,
  });

  const go = useMutation({
    mutationFn: () =>
      api.post<SetupResult>("/api/v1/setup/npm", { base_url: url, identity, secret, verify_tls: verifyTls }),
    onSuccess: (r) => {
      setSecret("");
      setDone(r);
      for (const key of ["setup", "catalog", "orgs", "npm", "sso-migration"])
        void qc.invalidateQueries({ queryKey: [key] });
    },
  });

  const s = status.data;
  if (done)
    return (
      <Card title={t("npmSetup.quickNpmSetup.catalogFilled")}>
        <p>
          {t("npmSetup.quickNpmSetup.vaultxReadProxyHosts", { hosts_total: done.sync.hosts_total })}
          {done.sync.npm_version ? t("npmSetup.quickNpmSetup.version", { npm_version: done.sync.npm_version }) : ""}{" "}{t("npmSetup.quickNpmSetup.andMade")}{" "}
          <b>{t("npmSetup.quickNpmSetup.apps", { applications_created: done.sync.applications_created })}</b>{" "}{t("npmSetup.quickNpmSetup.outOfThem")}
          {done.organization_created ? t("npmSetup.quickNpmSetup.inTheNewOrganization", { organization_name: done.organization_name ?? "" }) : ""}{t("npmSetup.quickNpmSetup.fromNowOnVaultx")}
        </p>
        <p className="muted small">
          {t("npmSetup.quickNpmSetup.nextStepThe")}{" "}<Link to="/sso">{t("npmSetup.quickNpmSetup.ssoMigrationPage")}</Link>{" "}{t("npmSetup.quickNpmSetup.showsPerAppHow")}
        </p>
      </Card>
    );
  if (!s?.can_setup || (s.npm_connections > 0 && !always)) return null;
  return (
    <Card title={title ?? t("npmSetup.quickNpmSetup.fillTheCatalogFrom")}>
      <p className="muted small" style={{ marginTop: 0 }}>
        {t("npmSetup.quickNpmSetup.theCatalogIsEmpty")}
        {s.organizations === 0 && t("npmSetup.quickNpmSetup.thereIsNoOrganization")}
      </p>
      <NpmAccountHint />
      <form
        className="form"
        style={{ maxWidth: 520 }}
        onSubmit={(e) => {
          e.preventDefault();
          go.mutate();
        }}
      >
        <label className="field">
          <span>{t("npmSetup.quickNpmSetup.npmAdminUrlE")}</span>
          <input required value={url} onChange={(e) => setUrl(e.target.value)} />
        </label>
        <label className="field">
          <span>{t("npmSetup.quickNpmSetup.eMailAddressOf")}</span>
          <input required autoComplete="off" value={identity} onChange={(e) => setIdentity(e.target.value)} />
        </label>
        <label className="field">
          <span>{t("npmSetup.quickNpmSetup.passwordOfThatAccount")}</span>
          <input
            required
            type="password"
            autoComplete="new-password"
            value={secret}
            onChange={(e) => setSecret(e.target.value)}
          />
        </label>
        {url.startsWith("https://") && (
          <label className="check">
            <input type="checkbox" checked={verifyTls} onChange={(e) => setVerifyTls(e.target.checked)} />{" "}{t("npmSetup.quickNpmSetup.verifyTheNpmCertificate")}
          </label>
        )}
        <ErrorBox error={go.error ?? test.error} />
        {tested && <div className={tested.ok ? "info-box small" : "error-box small"}>{tested.message}</div>}
        <div className="form-actions row">
          <button
            type="button"
            className="btn"
            disabled={test.isPending || !identity || !secret}
            onClick={() => test.mutate()}
          >
            {test.isPending ? t("common.busy") : t("npmSetup.quickNpmSetup.testConnection")}
          </button>
          <button className="btn btn-primary" disabled={go.isPending}>
            {go.isPending ? t("npmSetup.quickNpmSetup.readingNpm") : t("npmSetup.quickNpmSetup.connectAndFillThe")}
          </button>
        </div>
      </form>
    </Card>
  );
}
