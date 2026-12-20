// Ontgrendelen van de kluis in de browser, voor pagina's met end-to-end versleutelde inhoud
// (Notities, Configs-kluis). De sleutel blijft enkel in het geheugen van dit tabblad (notes/session).

import { useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router";
import type { VaultStatus } from "../api/types";
import { useVaultKey } from "../notes/session";
import { useT } from "../i18n";
import { lockLabel, useLockMinutes } from "../vault/lockTimeout";
import { webAuthnSupported } from "../webauthn";
import { Card, ErrorBox, PageHeader } from "./ui";

/** Uitleg als de kluis nog niet actief is. */
export function VaultNotEnrolled({ title, subtitle, what }: { title: string; subtitle: string; what: string }) {
  const t = useT();
  return (
    <>
      <PageHeader title={title} subtitle={subtitle} />
      <Card>
        <p>
          {t("vault.unlock.notEnrolled.before", { what })}
          <Link to="/vault">{t("nav.vault")}</Link>
          {t("vault.unlock.notEnrolled.after")}
        </p>
      </Card>
    </>
  );
}

export function VaultUnlock({ status, title, subtitle, intro }: { status: VaultStatus; title: string; subtitle: string; intro: ReactNode }) {
  const t = useT();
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
      <Card title={t("vault.unlock.title")}>
        <form className="form" style={{ maxWidth: 460 }} onSubmit={submit}>
          <p className="muted small" style={{ margin: 0 }}>
            {intro} {t("vault.unlock.autoLock.before", { time: lockLabel(t, minutes) })}
            <Link to="/vault/settings">{t("vault.unlock.autoLock.link")}</Link>
            {t("vault.unlock.autoLock.after")}
          </p>
          <label className="field">
            <span>{t("vault.unlock.masterFor", { email: status.email ?? "" })}</span>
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
              {busy ? t("vault.unlock.deriving") : t("vault.unlock.submit")}
            </button>
            {passkeys.length > 0 && (
              <button
                type="button"
                className="btn"
                disabled={busy}
                onClick={() => void run(unlockWithPasskey)}
                title={t("vault.unlock.linked", { names: passkeys.map((k) => k.name).join(", ") })}
              >
                {t("vault.unlock.withPasskey")}
              </button>
            )}
            <Link className="small" to="/vault/settings#herstelsleutel">
              {t("vault.unlock.forgot")}
            </Link>
          </div>
        </form>
      </Card>
    </>
  );
}
