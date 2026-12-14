// Beveiligingssleutels en passkeys als tweede stap na het VaultX-wachtwoord (eigen account).
// Inloggen via Authentik vraagt deze stap niet: daar stel je je sleutel in Authentik zelf in.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { LoginKeyStatus, WebAuthnOptions } from "../api/types";
import { formatDate, relative } from "../format";
import { t as translate, useT } from "../i18n";
import { createCredential, getAssertion, webAuthnSupported } from "../webauthn";
import { Badge, Card, ErrorBox } from "./ui";

const BASE = "/api/v1/me/security-keys";

export function LoginSecurityKeys() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["me", "security-keys"], queryFn: () => api.get<LoginKeyStatus>(BASE) });
  const [mode, setMode] = useState<{ kind: "add" } | { kind: "remove"; id: string } | null>(null);
  const [name, setName] = useState("YubiKey");
  const [password, setPassword] = useState("");
  const [recoveryInput, setRecoveryInput] = useState("");
  const [recovery, setRecovery] = useState<string | null>(null);
  const supported = webAuthnSupported();

  const done = () => {
    setPassword("");
    setRecoveryInput("");
    setMode(null);
    void qc.invalidateQueries({ queryKey: ["me", "security-keys"] });
    // /me zegt of er een tweede stap is (de vraag bovenaan voor beheerders).
    void qc.invalidateQueries({ queryKey: ["me"], exact: true });
  };
  const add = useMutation({
    mutationFn: async () => {
      const { options } = await api.post<{ options: WebAuthnOptions }>(`${BASE}/options`, { password });
      const credential = await createCredential(options);
      return api.post<{ recovery_code: string | null }>(BASE, { name, credential });
    },
    onSuccess: (data) => {
      if (data.recovery_code) setRecovery(data.recovery_code);
      done();
    },
  });
  const remove = useMutation({
    mutationFn: async (id: string) => {
      const given = recoveryInput.trim();
      let proof: Record<string, unknown> = /^\d{6}$/.test(given) ? { code: given } : { recovery_code: given };
      if (!given) {
        const { options } = await api.post<{ options: WebAuthnOptions | null }>(`${BASE}/challenge`);
        if (!options || !supported)
          throw new Error(translate("users.keys.notHere"));
        proof = { security_key: await getAssertion(options) };
      }
      return api.post(`${BASE}/${id}/remove`, { password, ...proof });
    },
    onSuccess: done,
  });

  const s = q.data;
  if (!s?.has_password) return null;
  return (
    <Card
      title={t("users.keys.title")}
      actions={s.keys.length ? <Badge tone="good">{t("users.keys.on")}</Badge> : <Badge>{t("users.keys.off")}</Badge>}
    >
      {recovery && (
        <div className="info-box">
          <p>
            <b>{t("users.keys.keepCode")}</b> {t("users.keys.keepCodeText")}
          </p>
          <code className="mono recovery-code">{recovery}</code>
        </div>
      )}
      <p className="muted small">
        {t("users.keys.intro.before")} <b>{s.rp_id ?? t("users.keys.intro.aDomain")}</b>
        {t("users.keys.intro.after")}
      </p>
      {!s.available && (
        <div className="error-box small">
          {t("users.keys.noDomain")}
        </div>
      )}
      {s.keys.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("users.keys.columns.name")}</th>
                <th>{t("users.keys.columns.added")}</th>
                <th>{t("users.keys.columns.lastUsed")}</th>
                <th><span className="sr-only">{t("users.keys.columns.actions")}</span></th>
              </tr>
            </thead>
            <tbody>
              {s.keys.map((k) => (
                <tr key={k.id}>
                  <td>
                    {k.name} {k.backed_up && <Badge>{t("users.keys.passkey")}</Badge>}
                  </td>
                  <td>{formatDate(k.created_at)}</td>
                  <td>{k.last_used_at ? relative(k.last_used_at) : t("users.keys.notYet")}</td>
                  <td className="right">
                    <button className="btn btn-ghost btn-danger-text" onClick={() => setMode({ kind: "remove", id: k.id })}>
                      {t("users.keys.remove")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {mode ? (
        <form
          className="form"
          style={{ maxWidth: 520 }}
          onSubmit={(e) => {
            e.preventDefault();
            if (mode.kind === "add") add.mutate();
            else remove.mutate(mode.id);
          }}
        >
          {mode.kind === "add" && (
            <label className="field">
              <span>{t("users.keys.name")}</span>
              <input required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
            </label>
          )}
          <label className="field">
            <span>{t("users.keys.password")}</span>
            <input
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {mode.kind === "remove" && (
            <label className="field">
              <span>{t("users.keys.proof")}</span>
              <input autoComplete="one-time-code" value={recoveryInput} onChange={(e) => setRecoveryInput(e.target.value)} />
            </label>
          )}
          <ErrorBox error={mode.kind === "add" ? add.error : remove.error} />
          <div className="form-actions">
            <button
              className={mode.kind === "add" ? "btn btn-primary" : "btn btn-danger"}
              disabled={add.isPending || remove.isPending || !password}
            >
              {add.isPending
                ? t("users.keys.waiting")
                : remove.isPending
                  ? t("users.keys.checking")
                  : mode.kind === "add"
                    ? t("users.keys.link")
                    : t("users.keys.removeKey")}
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setMode(null)}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      ) : (
        <div className="form-actions">
          <button
            className="btn"
            disabled={!s.available || !supported}
            title={supported ? undefined : t("users.keys.unsupported")}
            onClick={() => setMode({ kind: "add" })}
          >
            {t("users.keys.add")}
          </button>
        </div>
      )}
    </Card>
  );
}
