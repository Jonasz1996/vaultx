// Export van de NPM- en Authentik-config naar JSON (N1): elke nacht automatisch, en op vraag.
// Geheimen (private keys, client secrets, wachtwoorden, tokens) gaan er nooit in.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { ConfigExport, ConfigExportList } from "../api/types";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader } from "../components/ui";
import { formatDate } from "../format";
import { t } from "../i18n";

const STATUS: Record<string, { label: string; tone: "good" | "warn" | "bad" | "neutral" }> = {
  ok: { get label() { return t("configsUi.configExports.succeeded"); }, tone: "good" },
  partial: { get label() { return t("configsUi.configExports.partial"); }, tone: "warn" },
  failed: { get label() { return t("configsUi.configExports.failed"); }, tone: "bad" },
  running: { get label() { return t("configsUi.configExports.running"); }, tone: "neutral" },
};

function counts(e: ConfigExport): string {
  const s = e.summary as {
    npm_connections?: number;
    npm?: Record<string, number>;
    authentik?: Record<string, number>;
  };
  const npm = s.npm ?? {};
  const ak = s.authentik ?? {};
  const parts = [t("configsUi.configExports.vNpmConnectionS", { v: s.npm_connections ?? 0 }), `${npm.proxy_hosts ?? 0} proxy hosts`];
  if (Object.keys(ak).length > 0) {
    const providers = (ak.providers_oauth2 ?? 0) + (ak.providers_proxy ?? 0) + (ak.providers_ldap ?? 0);
    parts.push(t("configsUi.configExports.vAuthentikApplications", { v: ak.applications ?? 0 }), `${providers} providers`, t("configsUi.configExports.vGroups", { v: ak.groups ?? 0 }));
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
        title={t("nav.configBackup")}
        subtitle={t("configsUi.configExports.theConfigOfNpmAnd")}
        actions={
          <button className="btn btn-primary" disabled={create.isPending} onClick={() => create.mutate()}>
            {create.isPending ? t("configsUi.configExports.working") : t("configsUi.configExports.exportNow")}
          </button>
        }
      />
      <ErrorBox error={create.error} />
      <p className="small muted">
        {enabled
          ? t("configsUi.configExports.everyNightFromHour00", { hour, keep })
          : t("configsUi.configExports.theNightlyExportIsOff")}{" "}
        {t("configsUi.configExports.whatSInItProxy")}
      </p>
      <Card title={`Exports (${items.length})`}>
        {items.length === 0 ? (
          <Empty>{t("configsUi.configExports.noExportYetClickExport")}</Empty>
        ) : (
          <table>
            <thead>
              <tr>
                <th>{t("configsUi.configExports.when")}</th>
                <th>{t("configsUi.configExports.kind")}</th>
                <th>Status</th>
                <th>{t("configsUi.configExports.contents")}</th>
                <th><span className="sr-only">{t("configsUi.configExports.actions")}</span></th>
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
                          {t("configsUi.configExports.download")}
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
