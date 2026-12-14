// Authenticator-app (TOTP) als tweede stap na het VaultX-wachtwoord (eigen account).
// Werkt op elk adres, ook op het LAN-IP waar een beveiligingssleutel niet kan.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { LoginKeyStatus } from "../api/types";
import { useT } from "../i18n";
import { QrCode } from "./QrCode";
import { Badge, Card, ErrorBox } from "./ui";

const BASE = "/api/v1/me/login-totp";

export function LoginAuthenticatorApp() {
  const t = useT();
  const qc = useQueryClient();
  const q = useQuery({
    queryKey: ["me", "security-keys"],
    queryFn: () => api.get<LoginKeyStatus>("/api/v1/me/security-keys"),
  });
  const [mode, setMode] = useState<"add" | "remove" | null>(null);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [pending, setPending] = useState<{ secret: string; uri: string } | null>(null);
  const [recovery, setRecovery] = useState<string | null>(null);

  const reset = () => {
    setPassword("");
    setCode("");
    setPending(null);
    setMode(null);
    void qc.invalidateQueries({ queryKey: ["me", "security-keys"] });
    // /me zegt of er een tweede stap is (de vraag bovenaan voor beheerders).
    void qc.invalidateQueries({ queryKey: ["me"], exact: true });
  };
  const start = useMutation({
    mutationFn: () => api.post<{ secret: string; uri: string }>(`${BASE}/start`, { password }),
    onSuccess: (data) => {
      setPassword("");
      setPending(data);
    },
  });
  const confirm = useMutation({
    mutationFn: () => api.post<{ recovery_code: string | null }>(`${BASE}/confirm`, { code }),
    onSuccess: (data) => {
      if (data.recovery_code) setRecovery(data.recovery_code);
      reset();
    },
  });
  const remove = useMutation({
    mutationFn: () => {
      const given = code.trim();
      const proof = /^\d{6}$/.test(given) ? { code: given } : { recovery_code: given };
      return api.post(`${BASE}/remove`, { password, ...proof });
    },
    onSuccess: reset,
  });

  const s = q.data;
  if (!s?.has_password) return null;
  return (
    <Card
      title={t("users.totp.title")}
      actions={s.totp ? <Badge tone="good">{t("users.totp.on")}</Badge> : <Badge>{t("users.totp.off")}</Badge>}
    >
      {recovery && (
        <div className="info-box">
          <p>
            <b>{t("users.totp.keepCode")}</b> {t("users.totp.keepCodeText")}
          </p>
          <code className="mono recovery-code">{recovery}</code>
        </div>
      )}
      <p className="muted small">
        {t("users.totp.intro")}
      </p>
      {pending ? (
        <form
          className="form"
          style={{ maxWidth: 520 }}
          onSubmit={(e) => {
            e.preventDefault();
            confirm.mutate();
          }}
        >
          <QrCode text={pending.uri} alt={t("users.totp.qrAlt")} size={200} />
          <p className="small">
            {t("users.totp.scan")} <code className="mono">{pending.secret}</code>
          </p>
          <label className="field">
            <span>{t("users.totp.code")}</span>
            <input
              required
              autoFocus
              inputMode="numeric"
              autoComplete="one-time-code"
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
          </label>
          <ErrorBox error={confirm.error} />
          <div className="form-actions">
            <button className="btn btn-primary" disabled={confirm.isPending || !code}>
              {confirm.isPending ? t("users.totp.checking") : t("users.totp.confirm")}
            </button>
            <button type="button" className="btn btn-ghost" onClick={reset}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      ) : mode ? (
        <form
          className="form"
          style={{ maxWidth: 520 }}
          onSubmit={(e) => {
            e.preventDefault();
            if (mode === "add") start.mutate();
            else remove.mutate();
          }}
        >
          <label className="field">
            <span>{t("users.totp.password")}</span>
            <input
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          </label>
          {mode === "remove" && (
            <label className="field">
              <span>{t("users.totp.codeOrRecovery")}</span>
              <input required autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />
            </label>
          )}
          <ErrorBox error={mode === "add" ? start.error : remove.error} />
          <div className="form-actions">
            <button
              className={mode === "add" ? "btn btn-primary" : "btn btn-danger"}
              disabled={start.isPending || remove.isPending || !password}
            >
              {mode === "add" ? t("users.totp.next") : t("users.totp.removeApp")}
            </button>
            <button type="button" className="btn btn-ghost" onClick={reset}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      ) : (
        <div className="form-actions">
          {s.totp ? (
            <button className="btn btn-ghost btn-danger-text" onClick={() => setMode("remove")}>
              {t("users.totp.remove")}
            </button>
          ) : (
            <button className="btn" onClick={() => setMode("add")}>
              {t("users.totp.add")}
            </button>
          )}
        </div>
      )}
    </Card>
  );
}
