// Instellingen > Integraties: de Authentik-API (URL + token), ntfy en HIBP in VaultX zelf zetten,
// zonder env-bestand of ClusterForge. Waarden staan versleuteld in de database en winnen van de
// env-variabele; "Wissen" zet de env-variabele terug.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { api } from "../api/client";
import { Badge, Card, ErrorBox, Loading, PageHeader } from "../components/ui";
import { formatDate } from "../format";

interface FieldInfo {
  key: string;
  label: string;
  kind: "url" | "secret" | "bool";
  help: string;
  env_name: string;
  source: "vaultx" | "env" | "leeg";
  updated_at: string | null;
  value?: string | boolean | null;
  is_set?: boolean;
  hint?: string | null;
}

interface Group {
  id: string;
  label: string;
  fields: FieldInfo[];
}

const SOURCE: Record<FieldInfo["source"], { label: string; tone: "good" | "neutral" | "warn" }> = {
  vaultx: { label: "ingesteld in VaultX", tone: "good" },
  env: { label: "uit env-variabele", tone: "neutral" },
  leeg: { label: "niet ingesteld", tone: "warn" },
};

const TESTS: Record<string, { path: string; label: string; url: string; token: string }> = {
  authentik: {
    path: "/api/v1/integrations/authentik/test",
    label: "Verbinding testen",
    url: "authentik_api_url",
    token: "authentik_api_token",
  },
  ntfy: { path: "/api/v1/integrations/ntfy/test", label: "Testmelding sturen", url: "ntfy_url", token: "ntfy_token" },
};

const INTRO: Record<string, string> = {
  authentik:
    "VaultX praat met de API van Authentik voor de SSO-migratie, Beschermen met Authentik, de LDAP-outpost en de groepen. Inloggen met Authentik (OIDC) staat hier los van.",
  ntfy: "VaultX stuurt beveiligingsmeldingen (bv. een lokale login van buitenaf) naar dit ntfy-topic.",
  hibp: "",
};

function GroupCard({ group }: { group: Group }) {
  const qc = useQueryClient();
  const [draft, setDraft] = useState<Record<string, string | boolean>>({});
  const [result, setResult] = useState<{ ok: boolean; message: string } | null>(null);
  const changed = Object.keys(draft).length > 0;

  const save = useMutation({
    mutationFn: (body: { values?: Record<string, unknown>; clear?: string[] }) =>
      api.put<{ groups: Group[] }>("/api/v1/integrations", body),
    onSuccess: (data) => {
      qc.setQueryData(["integrations"], data);
      setDraft({});
      setResult(null);
    },
  });
  const test = useMutation({
    mutationFn: () => {
      const t = TESTS[group.id];
      return api.post<{ ok: boolean; message: string }>(t.path, {
        url: typeof draft[t.url] === "string" ? draft[t.url] : null,
        token: typeof draft[t.token] === "string" ? draft[t.token] : null,
      });
    },
    onSuccess: setResult,
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const values = Object.fromEntries(Object.entries(draft).filter(([, v]) => v !== ""));
    save.mutate({ values });
  };

  return (
    <Card title={group.label}>
      {INTRO[group.id] && <p className="muted small">{INTRO[group.id]}</p>}
      <form className="form" onSubmit={submit}>
        {group.fields.map((f) => {
          const src = SOURCE[f.source];
          const head = (
            <span>
              {f.label} <Badge tone={src.tone}>{src.label}</Badge>
            </span>
          );
          const clear =
            f.source === "vaultx" ? (
              <button
                type="button"
                className="btn btn-ghost small"
                onClick={() => save.mutate({ clear: [f.key] })}
                disabled={save.isPending}
                title={`Terug naar ${f.env_name}`}
              >
                Wissen
              </button>
            ) : null;
          if (f.kind === "bool") {
            const current = (draft[f.key] as boolean | undefined) ?? Boolean(f.value);
            return (
              <div key={f.key} className="field">
                {head}
                <label className="row small">
                  <input
                    type="checkbox"
                    checked={current}
                    onChange={(e) => setDraft({ ...draft, [f.key]: e.target.checked })}
                  />{" "}
                  aan
                  {clear}
                </label>
                {f.help && <small className="muted">{f.help}</small>}
              </div>
            );
          }
          return (
            <label key={f.key} className="field">
              {head}
              <input
                type={f.kind === "secret" ? "password" : "url"}
                autoComplete={f.kind === "secret" ? "new-password" : "off"}
                placeholder={
                  f.kind === "secret"
                    ? f.is_set
                      ? `ingesteld${f.hint ? ` (${f.hint})` : ""}; leeg laten = ongewijzigd`
                      : "nog niet ingesteld"
                    : ""
                }
                value={(draft[f.key] as string | undefined) ?? (f.kind === "secret" ? "" : ((f.value as string) ?? ""))}
                onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })}
              />
              <small className="muted">
                {f.help} Fallback: <code>{f.env_name}</code>.
                {f.updated_at && ` Gewijzigd ${formatDate(f.updated_at)}.`} {clear}
              </small>
            </label>
          );
        })}
        <ErrorBox error={save.error ?? test.error} />
        {result && <div className={result.ok ? "info-box small" : "error-box small"}>{result.message}</div>}
        <div className="row">
          {TESTS[group.id] && (
            <button type="button" className="btn" onClick={() => test.mutate()} disabled={test.isPending}>
              {test.isPending ? "Bezig…" : TESTS[group.id].label}
            </button>
          )}
          <button type="submit" className="btn btn-primary" disabled={!changed || save.isPending}>
            {save.isPending ? "Bezig…" : "Opslaan"}
          </button>
        </div>
      </form>
    </Card>
  );
}

export function IntegrationsPage() {
  const q = useQuery({ queryKey: ["integrations"], queryFn: () => api.get<{ groups: Group[] }>("/api/v1/integrations") });
  return (
    <>
      <PageHeader
        title="Integraties"
        subtitle="Koppelingen van VaultX met andere diensten. Wat je hier instelt, staat versleuteld in de database en geldt meteen op alle nodes; zonder waarde hier geldt de env-variabele."
      />
      <ErrorBox error={q.error} />
      {q.isLoading && <Loading />}
      {q.data?.groups.map((g) => <GroupCard key={g.id} group={g} />)}
      <Card title="Andere koppelingen">
        <p className="muted small">
          NPM koppel je op de pagina <a href="/npm">NPM</a>. ClusterForge en dashboards gebruiken een API-sleutel die je
          maakt op je eigen accountpagina (klik op je naam linksonder).
        </p>
      </Card>
    </>
  );
}
