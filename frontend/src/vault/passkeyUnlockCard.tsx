// Mijn kluis > Apps, apparaten en beveiliging: passkeys die de kluis ontgrendelen (backlog 264, plugin
// kluis-passkey). Koppelen vraagt het master password (de browser heeft de user key nodig om hem opnieuw in
// te pakken) en, als die aan staat, de tweede stap. Weghalen kan altijd: dat sluit enkel een weg naar binnen.
import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { VaultStatus } from "../api/types";
import { Badge, Card, Empty, ErrorBox } from "../components/ui";
import { formatDate, relative } from "../format";
import { useT } from "../i18n";
import { webAuthnSupported } from "../webauthn";
import type { UnlockParams } from "./crypto";
import { addUnlockPasskey, NoPrfError, PASSKEY_UNLOCK_BASE } from "./passkeyUnlock";

export function PasskeyUnlockCard({
  s,
  params,
  proof,
  onChange,
}: {
  s: VaultStatus;
  params: () => UnlockParams;
  /** De tweede stap als bewijs: een code, of (leeg) een gekoppelde beveiligingssleutel. */
  proof: (code: string) => Promise<Record<string, unknown>>;
  onChange: () => void;
}) {
  const t = useT();
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const supported = webAuthnSupported();
  const passkeys = s.unlock_passkeys ?? [];

  const add = useMutation({
    mutationFn: () =>
      addUnlockPasskey({
        params: params(),
        masterPassword: password,
        name: name.trim() || t("vault.passkeyUnlock.defaultName"),
        proof: async () => (s.two_factor_enabled ? proof(code) : {}),
      }),
    onSuccess: () => {
      setPassword("");
      setCode("");
      setName("");
      setAdding(false);
      onChange();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete(`${PASSKEY_UNLOCK_BASE}/${id}`),
    onSuccess: onChange,
  });
  const addError = add.error instanceof NoPrfError ? new Error(t("vault.passkeyUnlock.noPrf")) : add.error;
  const submit = (e: FormEvent) => {
    e.preventDefault();
    add.mutate();
  };

  return (
    <Card
      id="passkey-ontgrendelen"
      title={t("vault.passkeyUnlock.title")}
      actions={passkeys.length > 0 ? <Badge tone="good">{t("vault.passkeyUnlock.count", { count: passkeys.length })}</Badge> : undefined}
    >
      <p className="muted small">{t("vault.passkeyUnlock.intro")}</p>
      <p className="muted small">
        {s.security_keys_rp_id
          ? t("vault.passkeyUnlock.onlyDomain", { domain: s.security_keys_rp_id })
          : t("vault.passkeyUnlock.noDomain")}{" "}
        {t("vault.passkeyUnlock.removedWhen")}
      </p>
      <ErrorBox error={remove.error} />
      {passkeys.length === 0 ? (
        <Empty>{t("vault.passkeyUnlock.empty")}</Empty>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("vault.passkeyUnlock.colName")}</th>
                <th>{t("vault.passkeyUnlock.colAdded")}</th>
                <th>{t("vault.passkeyUnlock.colUsed")}</th>
                <th>
                  <span className="sr-only">{t("vault.passkeyUnlock.colActions")}</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {passkeys.map((k) => (
                <tr key={k.id}>
                  <td>
                    {k.name} {k.backed_up && <Badge title={t("vault.passkeyUnlock.syncedHint")}>{t("vault.passkeyUnlock.synced")}</Badge>}
                  </td>
                  <td>{formatDate(k.created_at)}</td>
                  <td>{k.last_used_at ? relative(k.last_used_at) : t("vault.passkeyUnlock.notYet")}</td>
                  <td className="right">
                    <button
                      className="btn btn-ghost btn-danger-text"
                      disabled={remove.isPending}
                      onClick={() => remove.mutate(k.id)}
                    >
                      {t("vault.passkeyUnlock.remove")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {adding ? (
        <form className="form" style={{ maxWidth: 520 }} onSubmit={submit}>
          <label className="field">
            <span>{t("vault.passkeyUnlock.name")}</span>
            <input
              maxLength={100}
              value={name}
              placeholder={t("vault.passkeyUnlock.defaultName")}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label className="field">
            <span>{t("vault.passkeyUnlock.masterPassword")}</span>
            <input
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {s.two_factor_enabled && (
            <label className="field">
              <span>{t("vault.passkeyUnlock.code")}</span>
              <input autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />
              <span className="muted small">
                {s.security_keys.length > 0 ? t("vault.passkeyUnlock.codeOrKey") : t("vault.passkeyUnlock.codeNeeded")}
              </span>
            </label>
          )}
          <p className="muted small">{t("vault.passkeyUnlock.touches")}</p>
          <ErrorBox error={addError} />
          <div className="form-actions">
            <button
              className="btn btn-primary"
              disabled={add.isPending || !password || (s.two_factor_enabled && !s.security_keys.length && !code.trim())}
            >
              {add.isPending ? t("vault.passkeyUnlock.waiting") : t("vault.passkeyUnlock.submit")}
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setAdding(false)}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      ) : (
        <div className="form-actions">
          <button
            className="btn"
            disabled={!s.security_keys_available || !supported}
            title={supported ? undefined : t("vault.passkeyUnlock.unsupported")}
            onClick={() => setAdding(true)}
          >
            {t("vault.passkeyUnlock.add")}
          </button>
        </div>
      )}
    </Card>
  );
}
