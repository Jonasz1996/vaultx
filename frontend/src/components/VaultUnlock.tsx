// Ontgrendelen van de kluis in de browser, voor pagina's met end-to-end versleutelde inhoud
// (Notities, Configs-kluis). De sleutel blijft enkel in het geheugen van dit tabblad (notes/session).

import { useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router";
import type { VaultStatus } from "../api/types";
import { useVaultKey } from "../notes/session";
import { lockDurationNl, useLockMinutes } from "../vault/lockTimeout";
import { webAuthnSupported } from "../webauthn";
import { Card, ErrorBox, PageHeader } from "./ui";

/** Uitleg als de kluis nog niet actief is. */
export function VaultNotEnrolled({ title, subtitle, what }: { title: string; subtitle: string; what: string }) {
  return (
    <>
      <PageHeader title={title} subtitle={subtitle} />
      <Card>
        <p>
          {what} worden versleuteld met de sleutels van je kluis. Activeer eerst je kluis op <Link to="/vault">Mijn kluis</Link>.
        </p>
      </Card>
    </>
  );
}

export function VaultUnlock({ status, title, subtitle, intro }: { status: VaultStatus; title: string; subtitle: string; intro: ReactNode }) {
  const { unlock, unlockWithPasskey } = useVaultKey();
  const minutes = useLockMinutes();
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  // Backlog 264 (plugin kluis-passkey): de lijst is leeg als de plugin uit staat.
  const passkeys = webAuthnSupported() ? (status.unlock_passkeys ?? []) : [];
  const run = async (open: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await open();
      setPassword("");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    await run(() => unlock(status, password));
  };
  return (
    <>
      <PageHeader title={title} subtitle={subtitle} />
      <Card title="Kluis ontgrendelen">
        <form className="form" style={{ maxWidth: 460 }} onSubmit={submit}>
          <p className="muted small" style={{ margin: 0 }}>
            {intro} Na {lockDurationNl(minutes)} zonder activiteit vergrendelt de kluis vanzelf (
            <Link to="/vault/settings">wijzigen</Link>).
          </p>
          <label className="field">
            <span>Master password voor {status.email}</span>
            <input
              type="password"
              autoComplete="current-password"
              autoFocus
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          <ErrorBox error={error} />
          <div className="form-actions">
            <button className="btn btn-primary" disabled={busy || !password}>
              {busy ? "Sleutel afleiden…" : "Ontgrendelen"}
            </button>
            {passkeys.length > 0 && (
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => void run(unlockWithPasskey)}
                title={`Gekoppeld: ${passkeys.map((k) => k.name).join(", ")}`}
              >
                Ontgrendelen met een passkey
              </button>
            )}
          </div>
        </form>
      </Card>
    </>
  );
}
