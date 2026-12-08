// Systeemstatus (backlog 174): websockets voor de live sync in NPM herstellen met één klik. Eerst een
// voorbeeld (schrijft niets), dan uitvoeren via NPM beheren: controle, journaal en terugzetten.

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { api } from "../api/client";
import type { ProbeResult } from "../api/types";
import { DiffView } from "../components/DiffView";
import { Badge, ErrorBox, Loading, Modal } from "../components/ui";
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

const STATUS: Record<string, { label: string; tone: "good" | "warn" | "bad" | "neutral" }> = {
  applied: { label: "toegepast", tone: "good" },
  rolled_back: { label: "teruggezet", tone: "warn" },
  rollback_failed: { label: "terugzetten mislukt", tone: "bad" },
  refused: { label: "geweigerd", tone: "neutral" },
};

export function HubFixDialog({ host, onClose }: { host: HubHost; onClose: () => void }) {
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
  const status = done ? (STATUS[done.status] ?? { label: done.status, tone: "neutral" as const }) : null;
  return (
    <Modal title={`Websockets herstellen: ${host.domains.join(", ")}`} open onClose={onClose} wide>
      <div className="form">
        <p className="muted small">
          NPM-koppeling <b>{host.connection}</b>, proxy host {host.npm_id}: {host.gap}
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
              <strong>Wat VaultX in NPM doet</strong>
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
                label="Advanced van de host: nu en na het herstel"
              />
            ) : (
              <p>
                Websockets Support: <Badge>{p.before.allow_websocket_upgrade ? "aan" : "uit"}</Badge> wordt{" "}
                <Badge tone="good">{p.after.allow_websocket_upgrade ? "aan" : "uit"}</Badge>
              </p>
            )}
            {p.expect && (
              <p className="muted small">
                Daarna kijkt VaultX of de host nog werkt (verwacht: {p.expect}) en zet anders de vorige config terug
                {p.probe_url && <span className="mono"> ({p.probe_url})</span>}.
              </p>
            )}
            <div className="form-actions row">
              <button className="btn" onClick={onClose}>
                Annuleren
              </button>
              <button
                className="btn btn-primary"
                disabled={!p.can_apply || apply.isPending}
                onClick={() => apply.mutate()}
              >
                {apply.isPending ? "Bezig, even geduld…" : "Toepassen"}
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
              De controles lopen opnieuw. Blijft <code>live-sync</code> LET OP geven, dan laat de nginx op de nodes de
              upgrade nog vallen (zie de melding daar).
            </p>
            <div className="form-actions row">
              <button className="btn btn-primary" onClick={onClose}>
                Sluiten
              </button>
            </div>
          </>
        )}
      </div>
    </Modal>
  );
}
