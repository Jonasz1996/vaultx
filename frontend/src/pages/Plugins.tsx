// Instellingen > Plugins: onderdelen van VaultX aan- of uitzetten. De kern (kluis, lokale login,
// gebruikers, organisaties, audit, integraties) staat altijd aan; inloggen zonder Authentik hangt
// van geen enkele plugin af. Teksten in de namespace plugins, ook de naam, beschrijving en
// achtergrondtaken van elke plugin (plugins.registry.<sleutel>; een backendtest houdt ze gelijk met
// app/plugins.py). Plugins die nog niet stabiel zijn, krijgen het label Experimental.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";
import { api } from "../api/client";
import { Badge, Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import { labels, useT } from "../i18n";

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
  experimental: boolean;
  source: "vaultx" | "env" | "standaard";
}

interface PluginsResponse {
  enabled: string[];
  plugins: PluginInfo[];
  categories: Record<string, string>;
}

const SOURCE = labels("plugins.source", ["vaultx", "env", "standaard"]);

/** De vertaalde tekst, of die van de server (Nederlands) voor een plugin die nog niet vertaald is. */
function translated(t: (key: string) => string, key: string, fallback: string): string {
  const text = t(key);
  return text === key ? fallback : text;
}

export function PluginsPage() {
  const t = useT();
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
  const field = (p: PluginInfo, name: "name" | "description" | "background", fallback: string) =>
    translated(t, `plugins.registry.${p.key}.${name}`, fallback);
  const names = Object.fromEntries(q.data.plugins.map((p) => [p.key, field(p, "name", p.name)]));
  return (
    <>
      <PageHeader title={t("plugins.title")} subtitle={t("plugins.subtitle")} />
      {save.error && <ErrorBox error={save.error} />}
      {Object.entries(q.data.categories).map(([cat, label]) => (
        <Card key={cat} title={translated(t, `plugins.categories.${cat}`, label)}>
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
                    <strong>{names[p.key]}</strong>
                    {p.enabled ? (
                      <Badge tone="good">{t("plugins.on")}</Badge>
                    ) : (
                      <Badge tone="neutral">{t("plugins.off")}</Badge>
                    )}
                    {p.experimental && (
                      <Badge tone="warn" title={t("plugins.experimentalHint")}>
                        {t("plugins.experimental")}
                      </Badge>
                    )}
                    <span className="muted small">{SOURCE[p.source]}</span>
                  </label>
                  <p className="muted small">{field(p, "description", p.description)}</p>
                  {p.blocked_by.length > 0 && (
                    <p className="small">
                      <Badge tone="warn">{t("plugins.waitsFor")}</Badge> {p.blocked_by.map((k) => names[k] ?? k).join(", ")}
                    </p>
                  )}
                  {p.background.length > 0 && (
                    <p className="muted small">
                      {t("plugins.background", { list: field(p, "background", p.background.join(", ")) })}
                    </p>
                  )}
                  {p.enabled && (p.pages.length > 0 || p.integration_groups.length > 0) && (
                    <p className="small row">
                      {p.pages.length > 0 && (
                        <Link to={p.pages[0]}>
                          {t("plugins.open")}
                          <span className="sr-only">: {names[p.key]}</span>
                        </Link>
                      )}
                      {p.integration_groups.length > 0 && (
                        <Link to="/instellingen/integraties">
                          {t("plugins.integrations")}
                          <span className="sr-only">: {names[p.key]}</span>
                        </Link>
                      )}
                    </p>
                  )}
                  {p.source === "vaultx" && (
                    <button className="btn btn-ghost" disabled={save.isPending} onClick={() => save.mutate({ [p.key]: null })}>
                      {t("plugins.reset")}
                      <span className="sr-only">: {names[p.key]}</span>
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
