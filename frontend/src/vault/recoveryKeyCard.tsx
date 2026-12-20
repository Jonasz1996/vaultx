// Mijn kluis > Apps, apparaten en beveiliging: de herstelsleutel (vault/recoveryKey.ts). Maken vraagt het
// master password; de sleutel wordt één keer getoond om af te drukken. Met "Master password vergeten?"
// stel je met de herstelsleutel een nieuw master password in.
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { VaultStatus } from "../api/types";
import { useHashScroll } from "../components/pageToc";
import { Badge, Card, ErrorBox } from "../components/ui";
import { formatDate } from "../format";
import { useT } from "../i18n";
import type { UnlockParams } from "./crypto";
import { createRecoveryKey, RECOVERY_BASE, recoverWithKey, type RecoveryKeyStatus } from "./recoveryKey";

/** Een eenvoudig blad om af te drukken, in een nieuw venster (geen HTML uit tekst: enkel textContent). */
function printKey(key: string, email: string, t: ReturnType<typeof useT>) {
  const w = window.open("", "_blank", "width=720,height=640");
  if (!w) return false;
  const d = w.document;
  d.title = t("vault.recoveryKey.printTitle");
  const style = d.createElement("style");
  style.textContent =
    "body{font-family:system-ui,sans-serif;margin:40px;color:#111}code{font-size:22px;letter-spacing:1px;" +
    "display:block;padding:16px;border:2px solid #111;border-radius:8px;margin:16px 0;word-break:break-all}" +
    "p{max-width:560px;line-height:1.5}";
  d.head.append(style);
  const add = (tag: string, text: string) => {
    const el = d.createElement(tag);
    el.textContent = text;
    d.body.append(el);
  };
  add("h1", t("vault.recoveryKey.printTitle"));
  add("p", t("vault.recoveryKey.printFor", { email, server: location.origin, date: formatDate(new Date().toISOString()) }));
  add("code", key);
  add("p", t("vault.recoveryKey.printHow"));
  add("p", t("vault.recoveryKey.printKeep"));
  w.focus();
  w.print();
  return true;
}

export function RecoveryKeyCard({ s, params, onChange }: { s: VaultStatus; params: () => UnlockParams; onChange: () => void }) {
  const t = useT();
  const status = useQuery({
    queryKey: ["vault", "recovery-key"],
    queryFn: () => api.get<RecoveryKeyStatus>(RECOVERY_BASE),
  });
  const [password, setPassword] = useState("");
  const [shown, setShown] = useState<string | null>(null);
  // Vanaf "Master password vergeten?" op het ontgrendelscherm (/vault/settings#herstelsleutel): meteen open.
  useHashScroll();
  const [forgot, setForgot] = useState(() => window.location.hash === "#herstelsleutel");
  const [keyText, setKeyText] = useState("");
  const [newPw, setNewPw] = useState("");
  const [repeat, setRepeat] = useState("");
  const [recovered, setRecovered] = useState(false);

  const create = useMutation({
    mutationFn: () => createRecoveryKey(params(), password),
    onSuccess: (key) => {
      setPassword("");
      setShown(key);
      void status.refetch();
    },
  });
  const remove = useMutation({
    mutationFn: () => api.delete(RECOVERY_BASE),
    onSuccess: () => void status.refetch(),
  });
  const recover = useMutation({
    mutationFn: () => recoverWithKey(params().salt, keyText, newPw),
    onSuccess: () => {
      setKeyText("");
      setNewPw("");
      setRepeat("");
      setForgot(false);
      setRecovered(true);
      onChange();
    },
  });

  const st = status.data;
  const mismatch = repeat.length > 0 && repeat !== newPw;
  const submitCreate = (e: FormEvent) => {
    e.preventDefault();
    if (st?.exists && !confirm(t("vault.recoveryKey.confirmReplace"))) return;
    create.mutate();
  };
  const submitRecover = (e: FormEvent) => {
    e.preventDefault();
    if (!keyText.trim() || !newPw || newPw !== repeat) return;
    setRecovered(false);
    recover.mutate();
  };

  return (
    <Card
      id="herstelsleutel"
      title={t("vault.recoveryKey.title")}
      actions={
        st?.exists ? (
          st.valid ? <Badge tone="good">{t("vault.recoveryKey.active")}</Badge> : <Badge tone="warn">{t("vault.recoveryKey.invalid")}</Badge>
        ) : undefined
      }
    >
      <p className="muted small">{t("vault.recoveryKey.intro")}</p>
      {recovered && <div className="info-box small">{t("vault.recoveryKey.recovered")}</div>}
      <ErrorBox error={status.error ?? remove.error} />
      {shown ? (
        <div className="form" style={{ maxWidth: 560 }}>
          <div className="info-box small">{t("vault.recoveryKey.onlyOnce")}</div>
          <code className="mono" data-testid="herstelsleutel" style={{ fontSize: 18, padding: 12, wordBreak: "break-all" }}>
            {shown}
          </code>
          <div className="form-actions">
            <button type="button" className="btn btn-primary" onClick={() => printKey(shown, s.email ?? "", t)}>
              {t("vault.recoveryKey.print")}
            </button>
            <button type="button" className="btn" onClick={() => void navigator.clipboard?.writeText(shown)}>
              {t("vault.recoveryKey.copy")}
            </button>
            <button type="button" className="btn" onClick={() => setShown(null)}>
              {t("vault.recoveryKey.stored")}
            </button>
          </div>
        </div>
      ) : (
        <>
          {st?.exists && (
            <p className="small">
              {t("vault.recoveryKey.createdAt", { date: formatDate(st.created_at ?? "") })}
              {st.used_at ? ` ${t("vault.recoveryKey.usedAt", { date: formatDate(st.used_at) })}` : ""}
              {!st.valid && ` ${t("vault.recoveryKey.invalidHint")}`}
            </p>
          )}
          <form className="row wrap" onSubmit={submitCreate}>
            <input
              type="password"
              aria-label={t("vault.recoveryKey.masterPassword")}
              placeholder={t("vault.recoveryKey.masterPassword")}
              autoComplete="current-password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            <button className="btn btn-primary" disabled={!password || create.isPending}>
              {create.isPending ? t("vault.recoveryKey.making") : st?.exists ? t("vault.recoveryKey.replace") : t("vault.recoveryKey.create")}
            </button>
            {st?.exists && (
              <button
                type="button"
                className="btn btn-ghost btn-danger-text"
                disabled={remove.isPending}
                onClick={() => {
                  if (confirm(t("vault.recoveryKey.confirmDelete"))) remove.mutate();
                }}
              >
                {t("vault.recoveryKey.delete")}
              </button>
            )}
          </form>
          <ErrorBox error={create.error} />
        </>
      )}
      {st?.exists && st.valid && !shown && (
        <>
          <button type="button" className="btn btn-ghost" aria-expanded={forgot} onClick={() => setForgot(!forgot)}>
            {t("vault.recoveryKey.forgot")}
          </button>
          {forgot && (
            <form className="form" style={{ maxWidth: 520 }} onSubmit={submitRecover}>
              <p className="muted small">{t("vault.recoveryKey.forgotIntro")}</p>
              <label className="field">
                <span>{t("vault.recoveryKey.keyLabel")}</span>
                <input
                  className="mono"
                  autoComplete="off"
                  spellCheck={false}
                  required
                  value={keyText}
                  onChange={(e) => setKeyText(e.target.value)}
                />
              </label>
              <label className="field">
                <span>{t("vault.recoveryKey.newPassword")}</span>
                <input type="password" autoComplete="new-password" required value={newPw} onChange={(e) => setNewPw(e.target.value)} />
              </label>
              <label className="field">
                <span>{t("vault.recoveryKey.repeat")}</span>
                <input type="password" autoComplete="new-password" required value={repeat} onChange={(e) => setRepeat(e.target.value)} />
                {mismatch && <span className="small" style={{ color: "var(--bad-fg)" }}>{t("vault.recoveryKey.mismatch")}</span>}
              </label>
              <ErrorBox error={recover.error} />
              <div className="form-actions">
                <button className="btn btn-primary" disabled={recover.isPending || !keyText.trim() || !newPw || newPw !== repeat}>
                  {recover.isPending ? t("vault.recoveryKey.making") : t("vault.recoveryKey.setNew")}
                </button>
              </div>
            </form>
          )}
        </>
      )}
    </Card>
  );
}
