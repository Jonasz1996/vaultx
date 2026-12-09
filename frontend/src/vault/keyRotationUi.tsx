// Sleutelrotatie in de webkluis (backlog 203): het vinkje bij "Master password wijzigen", de voortgang,
// het resultaat en de kaart om ongedaan te maken of de back-up te wissen.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { VaultStatus } from "../api/types";
import { Card, ErrorBox } from "../components/ui";
import { formatDate, relative } from "../format";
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
  return (
    <div className="field">
      <label className="check">
        <input
          type="checkbox"
          checked={checked && !blockers.length}
          disabled={disabled || blockers.length > 0}
          onChange={(e) => onChange(e.target.checked)}
        />
        Ook de encryptiesleutel van mijn kluis vervangen
      </label>
      <span className="muted small">
        Voor als je vreest dat iemand een kopie van je kluis en je master password heeft (een oude back-up, een
        gestolen toestel).
        {checked && !blockers.length && (
          <>
            {" "}
            Je browser ontsleutelt alles, versleutelt het met een nieuwe sleutel en controleert het resultaat; pas dan
            vervangt VaultX alles in één keer. Gedeelde kluizen en noodtoegang blijven werken. Laat dit tabblad open
            tot het klaar is.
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

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function RotationProgressView({ p }: { p: RotationProgress }) {
  const text =
    p.step === "versleutelen" ? `${capital(p.label)} opnieuw versleutelen… ${p.done} van ${p.total}` : `${p.label}…`;
  return (
    <div className="info-box small" role="status">
      <div>{text}</div>
      <progress value={p.step === "starten" ? 0 : p.done} max={p.total || 1} aria-label="Voortgang" style={{ width: "100%" }} />
    </div>
  );
}

export function RotationDone({ r }: { r: RotationResult }) {
  const rows = Object.values(r.rotation.counts).reduce((a, b) => a + (b ?? 0), 0);
  const unreadable = Object.entries(r.unreadable) as [RotationKind, number][];
  return (
    <div className="info-box small" role="status">
      <p style={{ margin: 0 }}>
        <strong>Sleutel van je kluis vervangen</strong> ({rows.toLocaleString("nl-BE")} rijen opnieuw versleuteld). Al
        je apparaten zijn afgemeld: ontgrendel de webkluis opnieuw en meld opnieuw aan in de Bitwarden-apps, de
        Invuller en VaultX Sync voor Obsidian.
        {r.rotation.backup_until && <> Ongedaan maken kan tot {formatDate(r.rotation.backup_until)} (kaart hieronder).</>}
      </p>
      {unreadable.length > 0 && (
        <p style={{ margin: "6px 0 0" }}>
          Al onleesbaar vóór het vervangen en dus ongewijzigd gebleven:{" "}
          {unreadable.map(([k, n]) => `${n} ${KIND_LABELS[k]}`).join(", ")}.
        </p>
      )}
      {r.emergencyKept > 0 && (
        <p style={{ margin: "6px 0 0" }}>
          {r.emergencyKept} noodtoegang(en) kreeg de nieuwe sleutel niet, omdat de sleutel van die persoon intussen
          veranderde. Bevestig ze opnieuw bij Noodtoegang.
        </p>
      )}
    </div>
  );
}

/** Een onafgewerkte rotatie afbreken, of na vervangen: ongedaan maken of de back-up wissen. */
export function KeyRotationCard({ s, params }: { s: VaultStatus; params: () => UnlockParams }) {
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
      lockAll("De vorige sleutel van je kluis is teruggezet. Ontgrendel opnieuw met je vorige master password.");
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
      <Card title="Sleutelrotatie">
        <div className="info-box small" role="status">
          Teruggezet: je vorige sleutel en je vorige master password gelden weer. Al je apparaten zijn afgemeld.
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
    <Card title="Sleutelrotatie">
      {active && (
        <div className="form" style={{ maxWidth: 520, marginBottom: backup ? 16 : 0 }}>
          <p className="muted small" style={{ margin: 0 }}>
            Er staat een sleutelrotatie klaar die niet afgerond is (gestart {relative(active.created_at)}). Loopt ze nog
            in een ander tabblad, laat ze dan verder lopen. Anders kan je ze afbreken; na 2 uur verdwijnt ze vanzelf.
          </p>
          <div className="form-actions">
            <button className="btn" type="button" disabled={discard.isPending} onClick={() => discard.mutate(active.id)}>
              Afbreken
            </button>
          </div>
        </div>
      )}
      {backup && (
        <form onSubmit={submit} className="form" style={{ maxWidth: 520 }}>
          <p className="muted small" style={{ margin: 0 }}>
            De sleutel van je kluis ({s.email}) werd {relative(backup.committed_at)} vervangen. Tot{" "}
            {formatDate(backup.backup_until)} bewaart VaultX de vorige versie. Ongedaan maken kan zolang er sindsdien
            niets wijzigde, en zet ook je vorige master password terug. Daarna wordt elk apparaat afgemeld.
          </p>
          <label className="field">
            <span>Huidig master password</span>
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
              {undo.isPending ? "Terugzetten…" : "Ongedaan maken"}
            </button>
            {confirmWipe ? (
              <>
                <span className="small">Daarna kan je dit niet meer ongedaan maken.</span>
                <button
                  type="button"
                  className="btn btn-danger"
                  disabled={discard.isPending}
                  onClick={() => discard.mutate(backup.id)}
                >
                  Ja, back-up wissen
                </button>
              </>
            ) : (
              <button type="button" className="btn" onClick={() => setConfirmWipe(true)}>
                Back-up nu wissen
              </button>
            )}
          </div>
        </form>
      )}
      {!backup && <ErrorBox error={discard.error} />}
    </Card>
  );
}
