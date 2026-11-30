// Authenticator-app (TOTP) als tweede stap na het VaultX-wachtwoord (eigen account).
// Werkt op elk adres, ook op het LAN-IP waar een beveiligingssleutel niet kan.

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import qrcode from "qrcode-generator";
import { useState } from "react";
import { api } from "../api/client";
import type { LoginKeyStatus } from "../api/types";
import { Badge, Card, ErrorBox } from "./ui";

const BASE = "/api/v1/me/login-totp";

function qrDataUrl(text: string): string {
  const qr = qrcode(0, "M");
  qr.addData(text);
  qr.make();
  return qr.createDataURL(5, 2);
}

export function LoginAuthenticatorApp() {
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
      title="Authenticator-app voor het wachtwoordlogin"
      actions={s.totp ? <Badge tone="good">aan</Badge> : <Badge>uit</Badge>}
    >
      {recovery && (
        <div className="info-box">
          <p>
            <b>Bewaar deze herstelcode.</b> Ben je je telefoon en je sleutels kwijt, dan log je daarmee toch in met je
            wachtwoord; de tweede stap voor je login gaat dan uit. Je ziet hem maar één keer.
          </p>
          <code className="mono recovery-code">{recovery}</code>
        </div>
      )}
      <p className="muted small">
        Na je VaultX-wachtwoord vraagt de loginpagina een code van 6 cijfers uit een app zoals Aegis, 2FAS of Google
        Authenticator. Dit werkt op elk adres, ook op het LAN-IP, waar een beveiligingssleutel niet kan. Heb je ook een
        sleutel, dan kies je bij het inloggen zelf.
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
          <img src={qrDataUrl(pending.uri)} alt="QR-code voor je authenticator-app" width={200} height={200} />
          <p className="small">
            Scan de QR-code, of typ de sleutel over: <code className="mono">{pending.secret}</code>
          </p>
          <label className="field">
            <span>Code uit de app</span>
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
              {confirm.isPending ? "Controleren…" : "Bevestigen en aanzetten"}
            </button>
            <button type="button" className="btn btn-ghost" onClick={reset}>
              Annuleren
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
            <span>Je VaultX-wachtwoord</span>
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
              <span>Code uit de app of je herstelcode</span>
              <input required autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />
            </label>
          )}
          <ErrorBox error={mode === "add" ? start.error : remove.error} />
          <div className="form-actions">
            <button
              className={mode === "add" ? "btn btn-primary" : "btn btn-danger"}
              disabled={start.isPending || remove.isPending || !password}
            >
              {mode === "add" ? "Verder" : "App weghalen"}
            </button>
            <button type="button" className="btn btn-ghost" onClick={reset}>
              Annuleren
            </button>
          </div>
        </form>
      ) : (
        <div className="form-actions">
          {s.totp ? (
            <button className="btn btn-ghost btn-danger-text" onClick={() => setMode("remove")}>
              Authenticator-app weghalen
            </button>
          ) : (
            <button className="btn" onClick={() => setMode("add")}>
              Authenticator-app koppelen
            </button>
          )}
        </div>
      )}
    </Card>
  );
}
