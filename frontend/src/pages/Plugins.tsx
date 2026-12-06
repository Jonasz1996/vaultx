// Instellingen > Plugins: onderdelen van VaultX aan- of uitzetten. De kern (kluis, lokale login,
// gebruikers, organisaties, audit, integraties) staat altijd aan; inloggen zonder Authentik hangt
// van geen enkele plugin af.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api/client";
import { Badge, Card, ErrorBox, Loading, PageHeader } from "../components/ui";

interface PluginInfo {
  key: string;
  name: string;
  description: string;
  category: string;
  category_label: string;
  enabled: boolean;
  switched_on: boolean;
  requires: string[];
  blocked_by: string[];
  pages: string[];
  integration_groups: string[];
  background: string[];
  source: "vaultx" | "env" | "standaard";
}

interface PluginsResponse {
  enabled: string[];
  plugins: PluginInfo[];
  categories: Record<string, string>;
}

const SOURCE: Record<PluginInfo["source"], string> = {
  vaultx: "ingesteld in VaultX",
  env: "uit VAULTX_PLUGINS_DISABLED",
  standaard: "standaard",
};

export function PluginsPage() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["plugins", "admin"], queryFn: () => api.get<PluginsResponse>("/api/v1/plugins") });
  const save = useMutation({
    mutationFn: (changes: Record<string, boolean | null>) => api.put<PluginsResponse>("/api/v1/plugins", { changes }),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["plugins"] });
    },
  });
  if (q.isLoading) return <Loading />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const names = Object.fromEntries(q.data.plugins.map((p) => [p.key, p.name]));
  return (
    <>
      <PageHeader
        title="Plugins"
        subtitle="Zet onderdelen aan of uit. De kern (kluis, inloggen zonder Authentik, gebruikers, organisaties, audit, integraties) staat altijd aan."
      />
      {save.error && <ErrorBox error={save.error} />}
      {Object.entries(q.data.categories).map(([cat, label]) => (
        <Card key={cat} title={label}>
          <ul className="plugin-list">
            {q.data.plugins
              .filter((p) => p.category === cat)
              .map((p) => (
                <li key={p.key} className="plugin-row">
                  <label className="row">
                    <input
                      type="checkbox"
                      checked={p.switched_on}
                      disabled={save.isPending}
                      onChange={(e) => save.mutate({ [p.key]: e.target.checked })}
                    />
                    <strong>{p.name}</strong>
                    {p.enabled ? <Badge tone="good">aan</Badge> : <Badge tone="neutral">uit</Badge>}
                    <span className="muted small">{SOURCE[p.source]}</span>
                  </label>
                  <p className="muted small">{p.description}</p>
                  {p.blocked_by.length > 0 && (
                    <p className="small">
                      <Badge tone="warn">wacht op</Badge> {p.blocked_by.map((k) => names[k] ?? k).join(", ")}
                    </p>
                  )}
                  {p.background.length > 0 && <p className="muted small">Achtergrond: {p.background.join(", ")}</p>}
                  {p.enabled && (p.pages.length > 0 || p.integration_groups.length > 0) && (
                    <p className="small row">
                      {p.pages.length > 0 && (
                        <Link to={p.pages[0]}>
                          Openen<span className="sr-only">: {p.name}</span>
                        </Link>
                      )}
                      {p.integration_groups.length > 0 && (
                        <Link to="/instellingen/integraties">
                          Instellen bij Integraties<span className="sr-only">: {p.name}</span>
                        </Link>
                      )}
                    </p>
                  )}
                  {p.source === "vaultx" && (
                    <button className="btn btn-ghost" disabled={save.isPending} onClick={() => save.mutate({ [p.key]: null })}>
                      Terug naar standaard<span className="sr-only">: {p.name}</span>
                    </button>
                  )}
                </li>
              ))}
          </ul>
        </Card>
      ))}
    </>
  );
}
