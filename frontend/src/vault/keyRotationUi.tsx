// Sleutelrotatie in de webkluis (backlog 203): het vinkje bij "Master password wijzigen", de voortgang,
// het resultaat en de kaart om ongedaan te maken of de back-up te wissen.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { VaultStatus } from "../api/types";
import { Card, ErrorBox } from "../components/ui";
import { formatDate, formatNumber, relative } from "../format";
import { useVaultKey } from "../notes/session";
import type { UnlockParams } from "./crypto";
import {
  discardRotation,
  KIND_LABELS,
  ROTATION_BASE,
  undoRotation,
  type RotationKind,
  type RotationProgress,
  type RotationResult,
  type RotationStatus,
} from "./keyRotation";
import { useWebVault } from "./webSession";
import { useT } from "../i18n";

export const ROTATION_QUERY = ["vault", "key-rotation"] as const;

export function useKeyRotation(enabled: boolean) {
  return useQuery({
    queryKey: ROTATION_QUERY,
    queryFn: () => api.get<RotationStatus>(ROTATION_BASE),
    enabled,
  });
}

/** Na vervangen of terugzetten: de sleutel in dit tabblad is niet meer de juiste. */
export function useLockAfterRotation() {
  const webVault = useWebVault();
  const notes = useVaultKey();
  const qc = useQueryClient();
  return (reason: string) => {
    webVault.lock(reason);
    notes.lock();
    void qc.invalidateQueries({ queryKey: ["vault"] });
  };
}

export function RotateKeyOption({
  checked,
  onChange,
  blockers,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  blockers: string[];
  disabled: boolean;
}) {
  const t = useT();
  return (
    <div className="field">
      <label className="check">
        <input
          type="checkbox"
          checked={checked && !blockers.length}
          disabled={disabled || blockers.length > 0}
          onChange={(e) => onChange(e.target.checked)}
        />
        {t("myvault.rotateKeyOption.label")}
      </label>
      <span className="muted small">
        {t("myvault.rotateKeyOption.when")}
        {checked && !blockers.length && (
          <>
            {" "}{t("myvault.rotateKeyOption.how")}
          </>
        )}
      </span>
      {blockers.length > 0 && (
        <ul className="small" style={{ color: "var(--warn-fg)", margin: "4px 0 0" }}>
          {blockers.map((b) => (
            <li key={b}>{b}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function RotationProgressView({ p }: { p: RotationProgress }) {
  const t = useT();
  const text =
    p.step === "versleutelen" && p.kind
      ? t("myvault.rotation.reencrypting", { label: KIND_LABELS[p.kind], done: p.done, total: p.total })
      : t(p.step === "vervangen" ? "myvault.rotation.replacing" : "myvault.rotation.deriving");
  return (
    <div className="info-box small" role="status">
      <div>{text}</div>
      <progress value={p.step === "starten" ? 0 : p.done} max={p.total || 1} aria-label={t("myvault.rotationProgressView.progress")} style={{ width: "100%" }} />
    </div>
  );
}

export function RotationDone({ r }: { r: RotationResult }) {
  const t = useT();
  const rows = Object.values(r.rotation.counts).reduce((a, b) => a + (b ?? 0), 0);
  const unreadable = Object.entries(r.unreadable) as [RotationKind, number][];
  return (
    <div className="info-box small" role="status">
      <p style={{ margin: 0 }}>
        <strong>{t("myvault.rotationDone.title")}</strong>{" "}{t("myvault.rotationDone.rows", { count: rows, number: formatNumber(rows) })}
        {r.rotation.backup_until && <>{" "}{t("myvault.rotationDone.undoUntil", { date: formatDate(r.rotation.backup_until) })}</>}
      </p>
      {unreadable.length > 0 && (
        <p style={{ margin: "6px 0 0" }}>
          {t("myvault.rotationDone.unreadable", { join: unreadable.map(([k, n]) => `${n} ${KIND_LABELS[k]}`).join(", ") })}
        </p>
      )}
      {r.emergencyKept > 0 && (
        <p style={{ margin: "6px 0 0" }}>
          {t("myvault.rotation.emergencyKept", { count: r.emergencyKept })}
        </p>
      )}
    </div>
  );
}

/** Een onafgewerkte rotatie afbreken, of na vervangen: ongedaan maken of de back-up wissen. */
export function KeyRotationCard({ s, params }: { s: VaultStatus; params: () => UnlockParams }) {
  const t = useT();
  const q = useKeyRotation(true);
  const lockAll = useLockAfterRotation();
  const qc = useQueryClient();
  const [password, setPassword] = useState("");
  const [confirmWipe, setConfirmWipe] = useState(false);
  const [undone, setUndone] = useState(false);
  const refresh = () => void qc.invalidateQueries({ queryKey: ["vault"] });

  const undo = useMutation({
    mutationFn: (id: string) => undoRotation(params(), password, id),
    onSuccess: () => {
      setPassword("");
      setUndone(true);
      lockAll(t("myvault.keyRotationCard.undone"));
    },
  });
  const discard = useMutation({
    mutationFn: (id: string) => discardRotation(id),
    onSuccess: () => {
      setConfirmWipe(false);
      refresh();
    },
  });

  if (undone)
    return (
      <Card title={t("myvault.keyRotationCard.title")}>
        <div className="info-box small" role="status">
          {t("myvault.keyRotationCard.restored")}
        </div>
      </Card>
    );
  const data = q.data;
  if (!data) return null;
  const last = data.last;
  const backup =
    last?.status === "done" && last.backup_until && new Date(last.backup_until).getTime() > Date.now() ? last : null;
  const active = data.active;
  if (!backup && !active) return null;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (backup && password) undo.mutate(backup.id);
  };

  return (
    <Card title={t("myvault.keyRotationCard.title")}>
      {active && (
        <div className="form" style={{ maxWidth: 520, marginBottom: backup ? 16 : 0 }}>
          <p className="muted small" style={{ margin: 0 }}>
            {t("myvault.keyRotationCard.pending", { date: relative(active.created_at) })}
          </p>
          <div className="form-actions">
            <button className="btn" type="button" disabled={discard.isPending} onClick={() => discard.mutate(active.id)}>
              {t("myvault.keyRotationCard.abort")}
            </button>
          </div>
        </div>
      )}
      {backup && (
        <form onSubmit={submit} className="form" style={{ maxWidth: 520 }}>
          <p className="muted small" style={{ margin: 0 }}>
            {t("myvault.keyRotationCard.backup", { email: s.email ?? "", date: relative(backup.committed_at), date2: formatDate(backup.backup_until) })}
          </p>
          <label className="field">
            <span>{t("myvault.keyRotationCard.current")}</span>
            <input
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <ErrorBox error={undo.error ?? discard.error} />
          <div className="form-actions">
            <button className="btn" disabled={undo.isPending || !password}>
              {undo.isPending ? t("myvault.keyRotationCard.restoring") : t("myvault.keyRotationCard.undo")}
            </button>
            {confirmWipe ? (
              <>
                <span className="small">{t("myvault.keyRotationCard.noUndo")}</span>
                <button
                  type="button"
                  className="btn btn-danger"
                  disabled={discard.isPending}
                  onClick={() => discard.mutate(backup.id)}
                >
                  {t("myvault.keyRotationCard.confirmWipe")}
                </button>
              </>
            ) : (
              <button type="button" className="btn" onClick={() => setConfirmWipe(true)}>
                {t("myvault.keyRotationCard.wipe")}
              </button>
            )}
          </div>
        </form>
      )}
      {!backup && <ErrorBox error={discard.error} />}
    </Card>
  );
}
