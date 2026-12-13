// Onderhoudspagina voor een proxy host (backlog 259): elke bezoeker krijgt 503 met Retry-After en je eigen
// titel en tekst, via een beheerd blok in Advanced met voorbeeld, controle en terugzetten zoals de rest van
// NPM beheren. Optioneel gaat je eigen LAN er wel door naar de app.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { ProbeResult } from "../api/types";
import { useT } from "../i18n";
import { Badge, ErrorBox, Loading, Modal } from "./ui";

export const MAINTENANCE_BLOCK = "onderhoud";

interface MaintenanceState {
  active: boolean;
  title: string | null;
  text: string | null;
  retry_after: number | null;
  lan: boolean;
  vaultx_self: boolean;
  durations: { seconds: number; label: string }[];
  lan_networks: string[];
  lan_possible: boolean;
  lan_skipped: string[];
  max_title: number;
  max_text: number;
}

interface Plan {
  can_apply: boolean;
  checks: { code: string; level: "block" | "warn" | "info"; message: string }[];
  steps: string[];
  expect: string | null;
  probe_url: string | null;
}

interface Change {
  status: string;
  message: string | null;
  nginx_error: string | null;
  probe_after: ProbeResult | null;
}

interface Form {
  title: string;
  text: string;
  retry_after: number;
  lan: boolean;
}

// De keuzes van de server (Retry-After in seconden), met een vertaalde naam.
export const DURATION_KEYS: Record<number, string> = {
  900: "npm.maintenance.duration.m15",
  3600: "npm.maintenance.duration.h1",
  14400: "npm.maintenance.duration.h4",
  86400: "npm.maintenance.duration.d1",
};

export function MaintenanceBadge() {
  const t = useT();
  return (
    <Badge tone="warn" title={t("npm.maintenance.badgeHint")}>
      {t("npm.maintenance.badge")}
    </Badge>
  );
}

export function MaintenanceDialog({
  base,
  npmId,
  label,
  onClose,
  onDone,
}: {
  // /api/v1/organizations/{org}/npm-connections/{conn}
  base: string;
  npmId: number;
  label: string;
  onClose: () => void;
  onDone?: () => void;
}) {
  const t = useT();
  const qc = useQueryClient();
  const url = `${base}/hosts/${String(npmId)}/maintenance`;
  const state = useQuery({
    queryKey: ["npm-maintenance", url],
    queryFn: () => api.get<MaintenanceState>(url),
    refetchOnWindowFocus: false,
  });
  const [form, setForm] = useState<Form | null>(null);
  // Wat het voorbeeld toont: aanzetten/bijwerken (true) of beëindigen (false).
  const [enabled, setEnabled] = useState(true);

  const s = state.data;
  const f: Form = form ?? {
    title: s?.title ?? t("npm.maintenance.defaultTitle"),
    text: s?.text ?? t("npm.maintenance.defaultText"),
    retry_after: s?.retry_after ?? 3600,
    lan: s?.lan ?? false,
  };
  const set = (patch: Partial<Form>) => {
    setForm({ ...f, ...patch });
    preview.reset();
    apply.reset();
  };
  const body = (on: boolean) => (on ? { enabled: true, ...f } : { enabled: false });

  const preview = useMutation({
    mutationFn: (on: boolean) => api.post<Plan>(`${url}/preview`, body(on)),
    onMutate: (on) => setEnabled(on),
  });
  const apply = useMutation({
    mutationFn: () => api.post<Change>(`${url}/apply`, body(enabled)),
    onSuccess: () => {
      preview.reset();
      void qc.invalidateQueries({ queryKey: ["npm-maintenance", url] });
      onDone?.();
    },
  });

  let content;
  if (state.isLoading) content = <Loading />;
  else if (!s) content = <ErrorBox error={state.error} />;
  else if (s.vaultx_self) content = <div className="error-box">{t("npm.maintenance.self")}</div>;
  else
    content = (
      <div className="form">
        <p className="muted">{t("npm.maintenance.intro")}</p>
        {s.active && (
          <div className="warn-box">
            <MaintenanceBadge /> {t("npm.maintenance.activeNow")}
          </div>
        )}
        <label className="field">
          <span>{t("npm.maintenance.title")}</span>
          <input value={f.title} maxLength={s.max_title} onChange={(e) => set({ title: e.target.value })} required />
        </label>
        <label className="field">
          <span>{t("npm.maintenance.text")}</span>
          <textarea
            rows={4}
            value={f.text}
            maxLength={s.max_text}
            onChange={(e) => set({ text: e.target.value })}
          />
        </label>
        <label className="field">
          <span>{t("npm.maintenance.duration.label")}</span>
          <select value={f.retry_after} onChange={(e) => set({ retry_after: Number(e.target.value) })}>
            {s.durations.map((d) => (
              <option key={d.seconds} value={d.seconds}>
                {DURATION_KEYS[d.seconds] ? t(DURATION_KEYS[d.seconds]) : d.label}
              </option>
            ))}
          </select>
          <small className="muted">{t("npm.maintenance.duration.hint")}</small>
        </label>
        <label className="check">
          <input
            type="checkbox"
            checked={f.lan}
            disabled={!s.lan_possible}
            onChange={(e) => set({ lan: e.target.checked })}
          />{" "}
          {t("npm.maintenance.lan")}
        </label>
        <small className="muted">
          {s.lan_possible
            ? t("npm.maintenance.lanHint", { networks: s.lan_networks.join(", ") })
            : t("npm.maintenance.lanImpossible")}
        </small>
        <div className="row wrap">
          <button
            className="btn"
            disabled={preview.isPending || !f.title.trim()}
            onClick={() => preview.mutate(true)}
          >
            {s.active ? t("npm.maintenance.previewUpdate") : t("npm.maintenance.preview")}
          </button>
          {s.active && (
            <button className="btn btn-ghost" disabled={preview.isPending} onClick={() => preview.mutate(false)}>
              {t("npm.maintenance.end")}
            </button>
          )}
        </div>
        <ErrorBox error={preview.error ?? apply.error} />
        {preview.data && !apply.data && (
          <div className="form" aria-live="polite">
            <ul>
              {preview.data.steps.map((st) => (
                <li key={st}>{st}</li>
              ))}
            </ul>
            {preview.data.checks
              .filter((c) => c.level !== "info")
              .map((c) => (
                <p key={c.code} className={c.level === "block" ? "error-box" : "warn-box"}>
                  {c.message}
                </p>
              ))}
            {preview.data.expect && (
              <p className="small muted">{t("npm.maintenance.expect", { expect: preview.data.expect })}</p>
            )}
            <div>
              <button
                className={enabled ? "btn btn-primary" : "btn btn-danger"}
                disabled={!preview.data.can_apply || apply.isPending}
                onClick={() => apply.mutate()}
              >
                {apply.isPending
                  ? t("common.busy")
                  : enabled
                    ? t("npm.maintenance.apply")
                    : t("npm.maintenance.applyEnd")}
              </button>
            </div>
          </div>
        )}
        {apply.data && (
          <div className={apply.data.status === "applied" ? "good-box" : "warn-box"} aria-live="polite">
            {apply.data.message ?? apply.data.status}
            {apply.data.probe_after && (
              <div className="small muted">
                {t("npm.maintenance.checked", { result: apply.data.probe_after.summary })}
              </div>
            )}
            {apply.data.nginx_error && <div className="mono small">{apply.data.nginx_error}</div>}
          </div>
        )}
      </div>
    );

  return (
    <Modal title={t("npm.maintenance.dialogTitle", { host: label })} open onClose={onClose}>
      {content}
    </Modal>
  );
}
