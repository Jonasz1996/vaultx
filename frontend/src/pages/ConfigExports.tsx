// Export van de NPM- en Authentik-config naar JSON (N1): elke nacht automatisch, en op vraag.
// Geheimen (private keys, client secrets, wachtwoorden, tokens) gaan er nooit in.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { ConfigExport, ConfigExportList } from "../api/types";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { formatDate } from "../format";

const STATUS: Record<string, { label: string; tone: "good" | "warn" | "bad" | "neutral" }> = {
  ok: { label: "gelukt", tone: "good" },
  partial: { label: "deels", tone: "warn" },
  failed: { label: "mislukt", tone: "bad" },
  running: { label: "bezig", tone: "neutral" },
};

function counts(e: ConfigExport): string {
  const s = e.summary as {
    npm_connections?: number;
    npm?: Record<string, number>;
    authentik?: Record<string, number>;
  };
  const npm = s.npm ?? {};
  const ak = s.authentik ?? {};
  const parts = [`${s.npm_connections ?? 0} NPM-koppeling(en)`, `${npm.proxy_hosts ?? 0} proxy hosts`];
  if (Object.keys(ak).length > 0) {
    const providers = (ak.providers_oauth2 ?? 0) + (ak.providers_proxy ?? 0) + (ak.providers_ldap ?? 0);
    parts.push(`${ak.applications ?? 0} Authentik-applicaties`, `${providers} providers`, `${ak.groups ?? 0} groepen`);
  }
  return parts.join(", ");
}

export function ConfigExportsPage() {
  const qc = useQueryClient();
  const list = useQuery({
    queryKey: ["config-exports"],
    queryFn: () => api.get<ConfigExportList>("/api/v1/config-exports"),
  });
  const create = useMutation({
    mutationFn: () => api.post<ConfigExport>("/api/v1/config-exports", {}),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["config-exports"] }),
  });
  if (list.isLoading) return <Loading />;
  if (list.error || !list.data) return <ErrorBox error={list.error} />;
  const { items, enabled, hour, keep } = list.data;
  return (
    <>
      <PageHeader
        title="Config-back-up"
        subtitle="De config van NPM en Authentik als JSON, zonder geheimen. Ze staat in de database, dus de databasedump neemt ze mee."
        actions={
          <button className="btn btn-primary" disabled={create.isPending} onClick={() => create.mutate()}>
            {create.isPending ? "Bezig…" : "Nu exporteren"}
          </button>
        }
      />
      <ErrorBox error={create.error} />
      <p className="small muted">
        {enabled
          ? `Elke nacht vanaf ${hour}:00 (tijd van de server). VaultX bewaart de laatste ${keep}.`
          : "De nachtelijke export staat uit (VAULTX_CONFIG_EXPORT_ENABLED=false)."}{" "}
        Wat erin staat: proxy hosts met hun Advanced-config, redirection hosts, 404-hosts, streams, access lists en
        certificaten (zonder sleutels) uit NPM, en applicaties, providers, outposts, groepen en bindings uit Authentik.
      </p>
      <Card title={`Exports (${items.length})`}>
        {items.length === 0 ? (
          <Empty>Nog geen export. Klik op Nu exporteren.</Empty>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Wanneer</th>
                <th>Soort</th>
                <th>Status</th>
                <th>Inhoud</th>
                <th><span className="sr-only">Acties</span></th>
              </tr>
            </thead>
            <tbody>
              {items.map((e) => {
                const st = STATUS[e.status] ?? STATUS.running;
                return (
                  <tr key={e.id}>
                    <td>{formatDate(e.created_at)}</td>
                    <td>{e.trigger === "nightly" ? "nachtelijk" : "handmatig"}</td>
                    <td>
                      <Badge tone={st.tone} title={e.errors.join("\n")}>
                        {st.label}
                      </Badge>
                      {e.errors.length > 0 && <div className="small muted">{e.errors[0]}</div>}
                    </td>
                    <td className="small">{counts(e)}</td>
                    <td>
                      {e.status !== "running" && (
                        <a className="btn btn-ghost" href={`/api/v1/config-exports/${e.id}/download`}>
                          Downloaden
                        </a>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
