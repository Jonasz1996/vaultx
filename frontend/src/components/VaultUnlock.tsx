// Ontgrendelen van de kluis in de browser, voor pagina's met end-to-end versleutelde inhoud
// (Notities, Configs-kluis). De sleutel blijft enkel in het geheugen van dit tabblad (notes/session).

import { useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router";
import type { VaultStatus } from "../api/types";
import { AUTO_LOCK_MINUTES, useVaultKey } from "../notes/session";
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
  const { unlock } = useVaultKey();
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await unlock(status, password);
      setPassword("");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <PageHeader title={title} subtitle={subtitle} />
      <Card title="Kluis ontgrendelen">
        <form className="form" style={{ maxWidth: 460 }} onSubmit={submit}>
          <p className="muted small" style={{ margin: 0 }}>
            {intro} Na {AUTO_LOCK_MINUTES} minuten zonder activiteit vergrendelt de kluis vanzelf.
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
          </div>
        </form>
      </Card>
    </>
  );
}
