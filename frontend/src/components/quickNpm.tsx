// Punt 7 (30/11): een lege catalogus in één stap vullen. VaultX probeert eerst of NPM de gegevens
// aanvaardt, maakt zo nodig de organisatie "Thuis", bewaart de koppeling en synchroniseert meteen.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api/client";
import { Card, ErrorBox } from "./ui";

interface SetupStatus {
  organizations: number;
  npm_connections: number;
  applications: number;
  can_setup: boolean;
}

interface SetupResult {
  organization_id: string;
  organization_created: boolean;
  connection_id: string;
  sync: { hosts_total: number; applications_created: number; npm_version: string | null };
}

export function QuickNpmSetup() {
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["setup"], queryFn: () => api.get<SetupStatus>("/api/v1/setup/status") });
  const [url, setUrl] = useState("http://");
  const [identity, setIdentity] = useState("");
  const [secret, setSecret] = useState("");
  const [verifyTls, setVerifyTls] = useState(true);
  const [done, setDone] = useState<SetupResult | null>(null);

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
      <Card title="Catalogus gevuld">
        <p>
          VaultX las {done.sync.hosts_total} proxy hosts uit NPM
          {done.sync.npm_version ? ` (versie ${done.sync.npm_version})` : ""} en maakte er{" "}
          <b>{done.sync.applications_created} apps</b> van
          {done.organization_created ? ', in de nieuwe organisatie "Thuis"' : ""}. Vanaf nu werkt VaultX de catalogus
          bij elke sync zelf bij.
        </p>
        <p className="muted small">
          Volgende stap: de <Link to="/sso">SSO-migratiepagina</Link> toont per app hoe je er nu inlogt.
        </p>
      </Card>
    );
  if (!s?.can_setup || s.npm_connections > 0) return null;
  return (
    <Card title="Catalogus vullen vanuit Nginx Proxy Manager">
      <p className="muted small" style={{ marginTop: 0 }}>
        De catalogus is leeg omdat VaultX nog niet met NPM gekoppeld is. Vul de beheer-URL van NPM en een NPM-account
        in; VaultX leest dan alle proxy hosts in en maakt er apps van. Er wordt niets in NPM gewijzigd.
        {s.organizations === 0 && ' Er is nog geen organisatie: VaultX maakt "Thuis" aan.'}
      </p>
      <form
        className="form"
        style={{ maxWidth: 520 }}
        onSubmit={(e) => {
          e.preventDefault();
          go.mutate();
        }}
      >
        <label className="field">
          <span>Beheer-URL van NPM (bv. http://192.168.10.5:81)</span>
          <input required value={url} onChange={(e) => setUrl(e.target.value)} />
        </label>
        <label className="field">
          <span>E-mailadres van het NPM-account</span>
          <input required autoComplete="off" value={identity} onChange={(e) => setIdentity(e.target.value)} />
        </label>
        <label className="field">
          <span>Wachtwoord van dat account</span>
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
            <input type="checkbox" checked={verifyTls} onChange={(e) => setVerifyTls(e.target.checked)} /> Certificaat
            van NPM controleren (uitzetten bij een zelfondertekend certificaat)
          </label>
        )}
        <ErrorBox error={go.error} />
        <div className="form-actions">
          <button className="btn btn-primary" disabled={go.isPending}>
            {go.isPending ? "NPM uitlezen…" : "Koppelen en catalogus vullen"}
          </button>
        </div>
      </form>
    </Card>
  );
}
