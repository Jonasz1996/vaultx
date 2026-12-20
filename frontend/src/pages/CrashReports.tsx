// Crashrapporten op Beheer > Over & updates (plugin crashrapporten, docs/crashrapporten.md): aanzetten,
// bekijken, exporteren als JSON, wissen en een rapport als bug op GitHub melden (formulier alvast ingevuld).

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import { usePluginOn, usePlugins } from "../api/hooks";
import { Badge, Card, ErrorBox, Loading } from "../components/ui";
import { formatDate, relative } from "../format";
import { useT } from "../i18n";
import { type CrashOverview, exportJson, exportName, issueUrl } from "./crashModel";

const KEY = ["crash-reports"];

export function CrashReportsCard({ repo, version, commit }: { repo: string | null; version: string; commit: string | null }) {
  const t = useT();
  const qc = useQueryClient();
  const plugins = usePlugins();
  const on = usePluginOn("crashrapporten") && !!plugins.data;
  const toggle = useMutation({
    mutationFn: (value: boolean) => api.put("/api/v1/plugins", { changes: { crashrapporten: value } }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["plugins"] }),
  });
  const q = useQuery({
    queryKey: KEY,
    queryFn: () => api.get<CrashOverview>("/api/v1/crash-reports"),
    enabled: on,
    refetchInterval: on ? 30_000 : false,
  });
  const clear = useMutation({
    mutationFn: () => api.delete("/api/v1/crash-reports"),
    onSuccess: () => void qc.invalidateQueries({ queryKey: KEY }),
  });
  const o = q.data;

  const download = () => {
    if (!o) return;
    const url = URL.createObjectURL(new Blob([exportJson(o)], { type: "application/json" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = exportName();
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  return (
    <Card
      title={t("about.crash.title")}
      actions={
        on ? (
          <div className="row wrap">
            <button className="btn" onClick={download} disabled={!o?.reports.length}>
              {t("about.crash.export")}
            </button>
            <button
              className="btn"
              disabled={!o?.reports.length || clear.isPending}
              onClick={() => confirm(t("about.crash.clearConfirm")) && clear.mutate()}
            >
              {t("about.crash.clear")}
            </button>
            <button className="btn btn-ghost" disabled={toggle.isPending} onClick={() => toggle.mutate(false)}>
              {t("about.crash.turnOff")}
            </button>
          </div>
        ) : undefined
      }
    >
      <ErrorBox error={toggle.error ?? q.error ?? clear.error} />
      {!on ? (
        <>
          <p className="small">{t("about.crash.intro")}</p>
          <p className="small muted">{t("about.crash.privacy")}</p>
          <div className="row wrap">
            <button className="btn btn-primary" disabled={toggle.isPending || !plugins.data} onClick={() => toggle.mutate(true)}>
              {t("about.crash.turnOn")}
            </button>
            {repo && (
              <a className="btn" href={issueUrl(repo, { version, commit }, null)} target="_blank" rel="noopener noreferrer">
                {t("about.crash.reportBug")}
              </a>
            )}
          </div>
        </>
      ) : q.isLoading ? (
        <Loading />
      ) : o ? (
        <>
          <p className="small muted">{t("about.crash.on", { max: o.max })}</p>
          {repo && (
            <p>
              <a className="btn" href={issueUrl(repo, o, null)} target="_blank" rel="noopener noreferrer">
                {t("about.crash.reportBug")}
              </a>
            </p>
          )}
          {!o.reports.length ? (
            <p className="muted">{t("about.crash.none")}</p>
          ) : (
            <ul className="plain-list crash-list">
              {o.reports.map((r) => (
                <li key={r.id}>
                  <details>
                    <summary>
                      <Badge tone={r.source === "server" ? "bad" : "warn"}>{t(`about.crash.source.${r.source}`)}</Badge>{" "}
                      <strong>{r.kind}</strong> <span className="muted">{[r.method, r.path].filter(Boolean).join(" ")}</span>{" "}
                      <span className="small muted">
                        {t("about.crash.seen", { count: r.count, when: relative(r.last_seen) })}
                      </span>
                    </summary>
                    <p className="small">{r.message || <span className="muted">{t("about.crash.noMessage")}</span>}</p>
                    <p className="small muted">
                      {t("about.crash.details", {
                        first: formatDate(r.first_seen),
                        version: r.version,
                        node: r.node ?? "?",
                        request: r.request_id ?? "-",
                      })}
                    </p>
                    {r.stack && <pre className="log">{r.stack}</pre>}
                    {repo && (
                      <a className="btn" href={issueUrl(repo, o, r)} target="_blank" rel="noopener noreferrer">
                        {t("about.crash.reportThis")}
                      </a>
                    )}
                  </details>
                </li>
              ))}
            </ul>
          )}
        </>
      ) : null}
    </Card>
  );
}
