// Mijn kluis > Apps, apparaten en beveiliging (backlog 276): een kluis onder de standaard van Bitwarden
// (PBKDF2 onder 600.000 iteraties, Argon2id onder 64 MiB) krijgt bovenaan een waarschuwing, met een knop
// die meteen naar Argon2id overschakelt. Het master password blijft hetzelfde: de browser leidt met het
// huidige wachtwoord een nieuwe master key af en pakt de user key daarmee opnieuw in.
import { useMutation } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { VaultStatus } from "../api/types";
import { Card, ErrorBox } from "../components/ui";
import { useLocale, useT } from "../i18n";
import { ARGON2_DEFAULTS, changeMasterPassword, deriveLogin, type UnlockParams } from "./crypto";
import { weakKdf } from "./kdfStrength";

const BASE = "/api/v1/me/vault";

export function WeakKdfCard({
  s,
  params,
  onDone,
}: {
  s: VaultStatus;
  params: () => UnlockParams;
  onDone: () => void;
}) {
  const t = useT();
  const lang = useLocale();
  const [current, setCurrent] = useState("");
  const [done, setDone] = useState(false);
  const weak = weakKdf(s);
  const upgrade = useMutation({
    mutationFn: async () => {
      const p = params();
      const old = await deriveLogin(p, current);
      const { user_key } = await api.post<{ user_key: string }>(`${BASE}/unlock`, {
        master_password_hash: old.loginHash,
      });
      const payload = await changeMasterPassword(old, user_key, p.salt, current, { kdf: 1, ...ARGON2_DEFAULTS });
      await api.post<VaultStatus>(`${BASE}/password`, payload);
    },
    onSuccess: () => {
      setCurrent("");
      setDone(true);
      onDone();
    },
  });

  if (done)
    return (
      <Card title={t("vault.weakKdf.doneTitle")}>
        <div className="info-box" role="status">
          {t("vault.weakKdf.done")}
        </div>
      </Card>
    );
  if (!weak) return null;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (current) upgrade.mutate();
  };
  return (
    <Card title={t("vault.weakKdf.title")}>
      <div className="warn-box" role="status">
        {weak === "pbkdf2"
          ? t("vault.weakKdf.pbkdf2", { iterations: (s.kdf_iterations ?? 0).toLocaleString(lang) })
          : t("vault.weakKdf.argon2", { memory: s.kdf_memory ?? 0 })}
      </div>
      <form onSubmit={submit} className="form" style={{ maxWidth: 520 }}>
        <p>{t("vault.weakKdf.switch")}</p>
        <p className="muted small">{t("vault.weakKdf.after")}</p>
        <label className="field">
          <span>{t("vault.weakKdf.password")}</span>
          <input
            type="password"
            autoComplete="current-password"
            required
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
          />
        </label>
        <ErrorBox error={upgrade.error} />
        <div className="form-actions">
          <button className="btn btn-primary" disabled={upgrade.isPending || !current}>
            {upgrade.isPending ? t("vault.weakKdf.busy") : t("vault.weakKdf.button")}
          </button>
        </div>
      </form>
    </Card>
  );
}
