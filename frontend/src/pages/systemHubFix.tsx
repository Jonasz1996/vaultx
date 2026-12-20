// Systeemstatus (backlog 174): websockets voor de live sync in NPM herstellen met één klik. Eerst een
// voorbeeld (schrijft niets), dan uitvoeren via NPM beheren: controle, journaal en terugzetten.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api } from "../api/client";
import type { ProbeResult } from "../api/types";
import { DiffView } from "../components/DiffView";
import { Badge, ErrorBox, Loading, Modal } from "../components/ui";
import { labels, t as tx, useT } from "../i18n";
import type { HubHost } from "./systemModel";

interface FixPlan {
  can_apply: boolean;
  checks: { code: string; level: "block" | "warn" | "info"; message: string }[];
  steps: string[];
  before: { advanced_config?: string; allow_websocket_upgrade?: boolean };
  after: { advanced_config?: string; allow_websocket_upgrade?: boolean };
  expect: string | null;
  probe_url: string | null;
}

interface FixChange {
  status: string;
  message: string | null;
  nginx_error: string | null;
  probe_after: ProbeResult | null;
}

const STATUS_TONE: Record<string, "good" | "warn" | "bad" | "neutral"> = {
  applied: "good",
  rolled_back: "warn",
  rollback_failed: "bad",
  refused: "neutral",
};
const STATUS_LABEL = labels("systemStatus.hubFix.status", Object.keys(STATUS_TONE));

export function HubFixDialog({ host, onClose }: { host: HubHost; onClose: () => void }) {
  const t = useT();
  const qc = useQueryClient();
  const url = `/api/v1/system/live-sync/npm/${host.connection_id}/${String(host.npm_id)}`;
  const preview = useMutation({ mutationFn: () => api.post<FixPlan>(`${url}/preview`) });
  const apply = useMutation({
    mutationFn: () => api.post<FixChange>(`${url}/apply`, { verify: true }),
    // Daarna opnieuw controleren: verdwijnt de melding, dan haalt de upgrade de hub.
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["systeem"] }),
  });
  const { mutate } = preview;
  useEffect(() => mutate(), [mutate]);

  const p = preview.data;
  const done = apply.data;
  const status = done
    ? { label: STATUS_LABEL[done.status] ?? done.status, tone: STATUS_TONE[done.status] ?? ("neutral" as const) }
    : null;
  return (
    <Modal title={t("systemStatus.hubFixDialog.fixWebsockets", { join: host.domains.join(", ") })} open onClose={onClose} wide>
      <div className="form">
        <p className="muted small">
          {t("systemStatus.hubFixDialog.npmConnection")}{" "}<b>{host.connection}</b>{t("systemStatus.hubFixDialog.proxyHost", { npm_id: host.npm_id, gap: host.gap })}
        </p>
        {preview.isPending && <Loading />}
        <ErrorBox error={preview.error ?? apply.error} />
        {p && !done && (
          <>
            {p.checks.length > 0 && (
              <ul className="checks">
                {p.checks.map((c, i) => (
                  <li key={`${c.code}-${i}`} className={`check-${c.level}`} title={c.code}>
                    {c.message}
                  </li>
                ))}
              </ul>
            )}
            <div>
              <strong>{t("systemStatus.hubFixDialog.whatVaultxDoesIn")}</strong>
              <ol className="steps">
                {p.steps.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ol>
            </div>
            {host.how === "block" ? (
              <DiffView
                before={p.before.advanced_config ?? ""}
                after={p.after.advanced_config ?? ""}
                label={t("systemStatus.hubFixDialog.advancedOfTheHost")}
              />
            ) : (
              <p>
                {t("systemStatus.hubFixDialog.websocketsSupport")}{" "}<Badge>{p.before.allow_websocket_upgrade ? tx("ui.systemHubFix.on") : tx("ui.systemHubFix.off")}</Badge>{" "}{t("systemStatus.hubFixDialog.becomes")}{" "}
                <Badge tone="good">{p.after.allow_websocket_upgrade ? tx("ui.systemHubFix.on") : tx("ui.systemHubFix.off")}</Badge>
              </p>
            )}
            {p.expect && (
              <p className="muted small">
                {t("systemStatus.hubFixDialog.thenVaultxChecksWhether", { expect: p.expect })}
                {p.probe_url && <span className="mono"> ({p.probe_url})</span>}.
              </p>
            )}
            <div className="form-actions row">
              <button className="btn" onClick={onClose}>
                {t("common.cancel")}
              </button>
              <button
                className="btn btn-primary"
                disabled={!p.can_apply || apply.isPending}
                onClick={() => apply.mutate()}
              >
                {apply.isPending ? t("systemStatus.hubFixDialog.workingOneMoment") : t("systemStatus.hubFixDialog.apply")}
              </button>
            </div>
          </>
        )}
        {done && status && (
          <>
            <div className={done.status === "applied" ? "good-box" : done.status === "rollback_failed" ? "error-box" : "warn-box"}>
              <Badge tone={status.tone}>{status.label}</Badge> {done.message}
            </div>
            {done.nginx_error && <p className="mono small">{done.nginx_error}</p>}
            <p className="muted small">
              {t("systemStatus.hubFixDialog.theChecksRunAgain")}{" "}<code>live-sync</code>{" "}{t("systemStatus.hubFixDialog.keepsGivingAttentionThe")}
            </p>
            <div className="form-actions row">
              <button className="btn btn-primary" onClick={onClose}>
                {t("common.close")}
              </button>
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}
