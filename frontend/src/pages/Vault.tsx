import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Suspense, lazy, useEffect, useState, type FormEvent } from "react";
import { NavLink } from "react-router";
import { api } from "../api/client";
import type { VaultStatus, WebAuthnOptions } from "../api/types";
import { Badge, Card, Empty, ErrorBox, Loading, PageHeader, Stat } from "../components/ui";
import { DeviceUnlockCard } from "../components/deviceUnlock";
import { DomainRulesCard } from "../vault/domainRules";
import { usePluginOn } from "../api/hooks";
import { FillInsightCard } from "../components/fillInsights";
import { LogoutEverywhereCard } from "../components/logoutEverywhere";
import { VaultNotices } from "../components/vaultNotices";
import { QrCode } from "../components/QrCode";
import { GettingStarted } from "../components/gettingStarted";
import { SshAgentCard } from "../vault/sshAgentCard";
import { LockTimeoutCard } from "../vault/lockTimeoutCard";
import { WeakKdfCard } from "../vault/weakKdfCard";
import { RecoveryKeyCard } from "../vault/recoveryKeyCard";
import { formatDate, formatNumber, relative } from "../format";
import { WebVault } from "./VaultItems";
import {
  ARGON2_DEFAULTS,
  changeMasterPassword,
  createVaultKeys,
  deriveLogin,
  PBKDF2_ITERATIONS,
} from "../vault/crypto";
import { createCredential, getAssertion, webAuthnSupported } from "../webauthn";
import { rotateVaultKey, type RotationProgress, type RotationResult } from "../vault/keyRotation";
import {
  KeyRotationCard,
  RotateKeyOption,
  RotationDone,
  RotationProgressView,
  useKeyRotation,
  useLockAfterRotation,
} from "../vault/keyRotationUi";
import { t, useT } from "../i18n";

const BASE = "/api/v1/me/vault";
// Backlog 264: de plugin kluis-passkey staat standaard uit; de kaart laadt enkel als ze aan staat.
const PasskeyUnlockCard = lazy(() => import("../vault/passkeyUnlockCard").then((m) => ({ default: m.PasskeyUnlockCard })));

export function VaultPage({ tab = "items" }: { tab?: "items" | "settings" }) {
  const t = useT();
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["vault"], queryFn: () => api.get<VaultStatus>(BASE) });
  const refresh = () => void qc.invalidateQueries({ queryKey: ["vault"] });
  // Tellers en apparaten opnieuw ophalen bij het wisselen van tabblad (de webkluis wijzigt ze).
  useEffect(() => void qc.invalidateQueries({ queryKey: ["vault"] }), [tab, qc]);

  if (status.isLoading) return <Loading />;
  if (!status.data) return <ErrorBox error={status.error} />;
  const s = status.data;
  return (
    <>
      <PageHeader
        title={t("myvault.vaultPage.title")}
        subtitle={t("myvault.vaultPage.subtitle")}
      />
      {!s.enrolled ? (
        <Enroll s={s} onDone={refresh} />
      ) : (
        <>
          <nav className="page-tabs" aria-label={t("myvault.vaultPage.sections")}>
            <NavLink to="/vault" end>
              {t("myvault.vaultPage.items")}
            </NavLink>
            <NavLink to="/vault/settings">{t("myvault.vaultPage.settingsTab")}</NavLink>
          </nav>
          <VaultNotices />
          <GettingStarted status={s} />
          {tab === "items" ? <WebVault status={s} /> : <Enrolled s={s} onChange={refresh} />}
        </>
      )}
    </>
  );
}

function Enroll({ s, onDone }: { s: VaultStatus; onDone: () => void }) {
  const t = useT();
  const [password, setPassword] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [understood, setUnderstood] = useState(false);
  const email = s.email ?? "";
  const mismatch = confirmPw.length > 0 && confirmPw !== password;

  const enroll = useMutation({
    mutationFn: async () => api.post<VaultStatus>(BASE, await createVaultKeys(email, password)),
    onSuccess: () => {
      setPassword("");
      setConfirmPw("");
      onDone();
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (mismatch || !understood) return;
    enroll.mutate();
  };

  if (s.blocked_reason)
    return (
      <Card title={t("myvault.enroll.activate")}>
        <div className="error-box">{s.blocked_reason}</div>
      </Card>
    );

  return (
    <Card title={t("myvault.enroll.activate")}>
      <form onSubmit={submit} className="form" style={{ maxWidth: 520 }}>
        <div className="info-box small">
          {t("myvault.enroll.intro")}
        </div>
        <label className="field">
          <span>{t("myvault.enroll.email")}</span>
          <input value={email} disabled />
        </label>
        <label className="field">
          <span>{t("myvault.enroll.masterPassword")}</span>
          <input
            type="password"
            autoComplete="new-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <label className="field">
          <span>{t("myvault.enroll.repeat")}</span>
          <input
            type="password"
            autoComplete="new-password"
            required
            value={confirmPw}
            onChange={(e) => setConfirmPw(e.target.value)}
          />
          {mismatch && <span className="small" style={{ color: "var(--bad-fg)" }}>{t("myvault.enroll.mismatch")}</span>}
        </label>
        <label className="check">
          <input type="checkbox" checked={understood} onChange={(e) => setUnderstood(e.target.checked)} />
          {t("myvault.enroll.understood")}
        </label>
        <ErrorBox error={enroll.error} />
        <div className="form-actions">
          <button
            className="btn btn-primary"
            disabled={enroll.isPending || !password || mismatch || !confirmPw || !understood}
          >
            {enroll.isPending ? t("myvault.enroll.deriving") : t("myvault.enroll.activate")}
          </button>
        </div>
      </form>
    </Card>
  );
}

function Enrolled({ s, onChange }: { s: VaultStatus; onChange: () => void }) {
  const t = useT();
  const invullerOn = usePluginOn("invuller");
  const sshOn = usePluginOn("ssh-kluis");
  const domainsOn = usePluginOn("domeinen");
  const rotationOn = usePluginOn("sleutelrotatie");
  const passkeyUnlockOn = usePluginOn("kluis-passkey");
  const proof = useProof(s);
  const [showRevoked, setShowRevoked] = useState(false);
  const revoke = useMutation({
    mutationFn: (id: string) => api.post(`${BASE}/devices/${id}/revoke`),
    onSuccess: onChange,
  });
  const devices = showRevoked ? s.devices : s.devices.filter((d) => !d.revoked_at);
  const revokedCount = s.devices.length - s.devices.filter((d) => !d.revoked_at).length;
  const kdf =
    s.kdf === 1
      ? t("myvault.enrolled.kdfArgon", { kdf_iterations: s.kdf_iterations ?? "?", kdf_memory: s.kdf_memory ?? "?", kdf_parallelism: s.kdf_parallelism ?? "?" })
      : t("myvault.enrolled.kdfPbkdf2", { number: formatNumber(s.kdf_iterations ?? 0) });

  return (
    <>
      <div className="stats">
        <Stat label={t("myvault.enrolled.items")} value={s.item_count} hint={s.trash_count ? t("myvault.enrolled.inTrash", { trash_count: s.trash_count }) : undefined} />
        <Stat label={t("myvault.enrolled.folders")} value={s.folder_count} />
        <Stat label={t("myvault.enrolled.devices")} value={s.devices.filter((d) => !d.revoked_at).length} />
        <Stat label={t("myvault.enrolled.lastChange")} value={relative(s.revision_date)} />
      </div>
      <WeakKdfCard s={s} params={() => unlockParams(s)} onDone={onChange} />
      <Card title={t("myvault.enrolled.connectTitle")}>
        {s.server_url.startsWith("http://") && (
          <div className="error-box small">
            {t("myvault.enrolled.noHttps")}
          </div>
        )}
        <ol className="steps">
          <li>
            {t("myvault.enrolled.step1Before")}{" "}<b>Self-hosted</b>{" "}{t("myvault.enrolled.step1After")}{" "}<code className="mono">{s.server_url}</code>
          </li>
          <li>
            {t("myvault.enrolled.step2Before")}{" "}<b>{s.email}</b>{" "}{t("myvault.enrolled.step2After")}
          </li>
          <li>
            {t("myvault.enrolled.cli")}{" "}<code className="mono">bw config server {s.server_url}</code>{" "}{t("myvault.enrolled.cliThen")}{" "}
            <code className="mono">bw login {s.email}</code>
          </li>
        </ol>
        <p className="muted small">
          {t("myvault.enrolled.activeOnly")}
        </p>
      </Card>
      <Card
        title={t("myvault.enrolled.devices")}
        actions={
          revokedCount > 0 && (
            <label className="check">
              <input type="checkbox" checked={showRevoked} onChange={(e) => setShowRevoked(e.target.checked)} />
              {t("myvault.enrolled.showRevoked", { count: revokedCount })}
            </label>
          )
        }
      >
        <ErrorBox error={revoke.error} />
        {!devices.length ? (
          <Empty>{t("myvault.enrolled.noDevices")}</Empty>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>{t("myvault.enrolled.device")}</th>
                  <th>{t("myvault.enrolled.type")}</th>
                  <th>{t("myvault.enrolled.version")}</th>
                  <th>{t("myvault.enrolled.firstLogin")}</th>
                  <th>{t("myvault.enrolled.lastSeen")}</th>
                  <th><span className="sr-only">{t("myvault.enrolled.actions")}</span></th>
                </tr>
              </thead>
              <tbody>
                {devices.map((d) => (
                  <tr key={d.id} className={d.revoked_at ? "dim" : undefined}>
                    <td>{d.name}</td>
                    <td>
                      {d.type_name}
                      {d.login_via === "authentik" && (
                        <>
                          {" "}
                          <Badge title={t("myvault.enrolled.viaAuthentikHint")}>
                            {t("myvault.enrolled.viaAuthentik")}
                          </Badge>
                        </>
                      )}
                      {d.login_via === "toestel" && (
                        <>
                          {" "}
                          <Badge title={t("myvault.enrolled.viaDeviceHint")}>
                            {t("myvault.enrolled.viaDevice")}
                          </Badge>
                        </>
                      )}
                      {d.login_via === "passkey" && (
                        <>
                          {" "}
                          <Badge title={t("myvault.enrolled.viaPasskeyHint")}>
                            {t("myvault.enrolled.viaPasskey")}
                          </Badge>
                        </>
                      )}
                      {d.push && !d.revoked_at && (
                        <>
                          {" "}
                          <Badge
                            tone="good"
                            title={t("myvault.enrolled.pushHint")}
                          >
                            {t("myvault.enrolled.push")}
                          </Badge>
                        </>
                      )}
                    </td>
                    <td>
                      {d.client_version ? <code>{d.client_version}</code> : <span className="muted">-</span>}
                      {d.outdated && !d.revoked_at && (
                        <>
                          {" "}
                          <Badge
                            tone="warn"
                            title={t("myvault.enrolled.olderHint", { tested_version: d.tested_version ?? "" })}
                          >
                            {t("myvault.enrolled.older")}
                          </Badge>
                        </>
                      )}
                    </td>
                    <td>{formatDate(d.created_at)}</td>
                    <td>{relative(d.last_seen_at)}</td>
                    <td className="right">
                      {d.revoked_at ? (
                        <Badge>{t("myvault.enrolled.signedOut")}</Badge>
                      ) : (
                        <button
                          className="btn btn-ghost btn-danger-text"
                          onClick={() => revoke.mutate(d.id)}
                          disabled={revoke.isPending}
                        >
                          {t("myvault.enrolled.signOut")}
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <LockTimeoutCard />
      <DeviceUnlockCard />
      {passkeyUnlockOn && (
        <Suspense fallback={null}>
          <PasskeyUnlockCard s={s} params={() => unlockParams(s)} proof={proof} onChange={onChange} />
        </Suspense>
      )}
      <LogoutEverywhereCard />
      <ApiKeyCard s={s} />
      {sshOn && <SshAgentCard s={s} />}
      {domainsOn && <DomainRulesCard />}
      {invullerOn && <FillInsightCard />}
      <Card title={t("myvault.enrolled.details")}>
        <dl className="kv">
          <dt>{t("myvault.enrolled.login")}</dt>
          <dd>{s.email}</dd>
          <dt>{t("myvault.enrolled.kdf")}</dt>
          <dd>{kdf}</dd>
          <dt>{t("myvault.enrolled.activated")}</dt>
          <dd>{formatDate(s.enrolled_at)}</dd>
        </dl>
      </Card>
      <TwoFactor s={s} onChange={onChange} />
      <ChangePassword s={s} onDone={onChange} />
      <RecoveryKeyCard s={s} params={() => unlockParams(s)} onChange={onChange} />
      {rotationOn && <KeyRotationCard s={s} params={() => unlockParams(s)} />}
      <ResetVault s={s} onDone={onChange} />
    </>
  );
}

function ResetVault({ s, onDone }: { s: VaultStatus; onDone: () => void }) {
  const t = useT();
  const [password, setPassword] = useState("");
  const reset = useMutation({
    mutationFn: async () => {
      // Met master password, of leeg als je het kwijt bent: dan moet je net opnieuw ingelogd zijn.
      const body = password ? { master_password_hash: (await deriveLogin(unlockParams(s), password)).loginHash } : {};
      return api.post(`${BASE}/reset`, body);
    },
    onSuccess: () => {
      setPassword("");
      onDone();
    },
  });
  return (
    <Card title={t("myvault.resetVault.title")}>
      <p className="muted small">
        {t("myvault.resetVault.intro")}
      </p>
      <p className="muted small">
        {t("myvault.resetVault.confirm")}
      </p>
      <ErrorBox error={reset.error} />
      <form
        className="row"
        onSubmit={(e) => {
          e.preventDefault();
          const word = t("myvault.resetVault.word");
          const answer = prompt(t("myvault.resetVault.typeWord", { word, count: s.item_count + s.trash_count }));
          if (answer?.trim().toUpperCase() === word) reset.mutate();
        }}
      >
        <label className="field">
          <span>{t("myvault.resetVault.passwordOrEmpty")}</span>
          <input
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <button className="btn btn-danger" type="submit" disabled={reset.isPending}>
          {t("myvault.resetVault.delete")}
        </button>
      </form>
    </Card>
  );
}

/** API-sleutel voor `bw login --apikey`: voor scripts op een server, zonder master password in de
 * shellgeschiedenis. Het master password is nodig om de sleutel te tonen of te vernieuwen. */
function ApiKeyCard({ s }: { s: VaultStatus }) {
  const t = useT();
  const [password, setPassword] = useState("");
  const [key, setKey] = useState<{ client_id: string; client_secret: string; created_at: string } | null>(null);
  const show = useMutation({
    mutationFn: async (rotate: boolean) => {
      const { loginHash } = await deriveLogin(unlockParams(s), password);
      return api.post<{ client_id: string; client_secret: string; created_at: string }>(`${BASE}/api-key`, {
        master_password_hash: loginHash,
        rotate,
      });
    },
    onSuccess: (data) => {
      setPassword("");
      setKey(data);
    },
  });
  return (
    <Card title={t("myvault.apiKeyCard.title")}>
      <p className="small muted">
        {t("myvault.apiKeyCard.introBefore")}{" "}<code className="mono">bw login --apikey</code>{" "}{t("myvault.apiKeyCard.with")}{" "}
        <code className="mono">BW_CLIENTID</code>{" "}{t("myvault.apiKeyCard.and")}{" "}<code className="mono">BW_CLIENTSECRET</code>{t("myvault.apiKeyCard.then")}{" "}
        <code className="mono">bw unlock</code>{t("myvault.apiKeyCard.introAfter")}
      </p>
      {key ? (
        <>
          <dl className="kv">
            <dt>client_id</dt>
            <dd>
              <code className="mono">{key.client_id}</code>
            </dd>
            <dt>client_secret</dt>
            <dd>
              <code className="mono">{key.client_secret}</code>
            </dd>
            <dt>{t("myvault.apiKeyCard.created")}</dt>
            <dd>{formatDate(key.created_at)}</dd>
          </dl>
          <div className="row wrap">
            <button className="btn" onClick={() => setKey(null)}>
              {t("myvault.apiKeyCard.hide")}
            </button>
          </div>
        </>
      ) : (
        <form
          className="row wrap"
          onSubmit={(e) => {
            e.preventDefault();
            show.mutate(false);
          }}
        >
          <input
            type="password"
            aria-label={t("myvault.apiKeyCard.passwordLabel")}
            placeholder={t("myvault.apiKeyCard.masterPassword")}
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
          <button className="btn btn-primary" disabled={!password || show.isPending}>
            {t("myvault.apiKeyCard.show")}
          </button>
          <button
            type="button"
            className="btn"
            disabled={!password || show.isPending}
            onClick={() => {
              if (confirm(t("myvault.apiKeyCard.confirmRotate"))) show.mutate(true);
            }}
          >
            {t("myvault.apiKeyCard.rotate")}
          </button>
        </form>
      )}
      <ErrorBox error={show.error} />
    </Card>
  );
}

function unlockParams(s: VaultStatus) {
  if (!s.kdf_salt || s.kdf === null || !s.kdf_iterations) throw new Error(t("myvault.unlockParams.notActive"));
  return {
    salt: s.kdf_salt,
    kdf: s.kdf,
    iterations: s.kdf_iterations,
    memory: s.kdf_memory,
    parallelism: s.kdf_parallelism,
  };
}

/** Bewijs dat je je tweede stap hebt, voor je er iets aan weghaalt: een gekoppelde sleutel,
 * een code uit de app of de herstelcode. */
type Proof = { code?: string; security_key?: Record<string, unknown> };

function useProof(s: VaultStatus) {
  return async (code: string): Promise<Proof> => {
    if (code.trim()) return { code: code.trim() };
    if (!s.security_keys.length || !webAuthnSupported())
      throw new Error(t("myvault.useProof.needCode"));
    const { options } = await api.post<{ options: WebAuthnOptions | null }>(`${BASE}/2fa/challenge`);
    if (!options)
      throw new Error(t("myvault.useProof.keyNoDomain"));
    return { security_key: await getAssertion(options) };
  };
}

function TwoFactor({ s, onChange }: { s: VaultStatus; onChange: () => void }) {
  const t = useT();
  const [recovery, setRecovery] = useState<string | null>(null);
  const showRecovery = (code: string | null | undefined) => code && setRecovery(code);

  return (
    <Card
      title={t("myvault.twoFactor.title")}
      actions={s.two_factor_enabled ? <Badge tone="good">{t("myvault.twoFactor.on")}</Badge> : <Badge>{t("myvault.twoFactor.off")}</Badge>}
    >
      {recovery && (
        <div className="info-box">
          <p>
            <b>{t("myvault.twoFactor.saveRecovery")}</b>{" "}{t("myvault.twoFactor.saveRecoveryAfter")}
          </p>
          <code className="mono recovery-code">{recovery}</code>
        </div>
      )}
      <p className="muted small">
        {s.two_factor_enabled
          ? t("myvault.twoFactor.onSince", { date: formatDate(s.two_factor_enabled_at) })
          : t("myvault.twoFactor.why")}
        {t("myvault.twoFactor.appliesTo")}
      </p>
      <SecurityKeys s={s} onChange={onChange} onRecovery={showRecovery} />
      <Authenticator s={s} onChange={onChange} onRecovery={showRecovery} />
      {s.two_factor_enabled && <DisableAll s={s} onChange={() => (setRecovery(null), onChange())} />}
    </Card>
  );
}

function SecurityKeys({
  s,
  onChange,
  onRecovery,
}: {
  s: VaultStatus;
  onChange: () => void;
  onRecovery: (code: string | null | undefined) => void;
}) {
  const t = useT();
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("YubiKey");
  const [password, setPassword] = useState("");
  const [removing, setRemoving] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const proof = useProof(s);
  const supported = webAuthnSupported();

  const add = useMutation({
    mutationFn: async () => {
      const { loginHash } = await deriveLogin(unlockParams(s), password);
      const { options } = await api.post<{ options: WebAuthnOptions }>(`${BASE}/2fa/security-keys/options`, {
        master_password_hash: loginHash,
      });
      const credential = await createCredential(options);
      return api.post<{ recovery_code: string | null }>(`${BASE}/2fa/security-keys`, { name, credential });
    },
    onSuccess: (data) => {
      setPassword("");
      setAdding(false);
      onRecovery(data.recovery_code);
      onChange();
    },
  });
  const remove = useMutation({
    mutationFn: async (id: string) => {
      const { loginHash } = await deriveLogin(unlockParams(s), password);
      return api.post(`${BASE}/2fa/security-keys/${id}/remove`, {
        master_password_hash: loginHash,
        ...(await proof(code)),
      });
    },
    onSuccess: () => {
      setPassword("");
      setCode("");
      setRemoving(null);
      onChange();
    },
  });

  return (
    <div className="twofactor-section">
      <h3>{t("myvault.securityKeys.title")}</h3>
      <p className="muted small">
        {t("myvault.securityKeys.introBefore")}{" "}
        <b>{s.security_keys_rp_id ?? t("myvault.securityKeys.aDomain")}</b>{t("myvault.securityKeys.introAfter")}
      </p>
      {!s.security_keys_available && (
        <div className="error-box small">
          {t("myvault.securityKeys.noDomain")}
        </div>
      )}
      {s.security_keys.length > 0 && (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>{t("myvault.securityKeys.name")}</th>
                <th>{t("myvault.securityKeys.linked")}</th>
                <th>{t("myvault.securityKeys.lastUsed")}</th>
                <th><span className="sr-only">{t("myvault.securityKeys.actions")}</span></th>
              </tr>
            </thead>
            <tbody>
              {s.security_keys.map((k) => (
                <tr key={k.id}>
                  <td>
                    {k.name} {k.backed_up && <Badge>{t("myvault.securityKeys.passkey")}</Badge>}
                  </td>
                  <td>{formatDate(k.created_at)}</td>
                  <td>{k.last_used_at ? relative(k.last_used_at) : t("myvault.securityKeys.notYet")}</td>
                  <td className="right">
                    <button
                      className="btn btn-ghost btn-danger-text"
                      onClick={() => (setRemoving(removing === k.id ? null : k.id), setAdding(false))}
                    >
                      {t("myvault.securityKeys.remove")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {removing && (
        <form
          className="form"
          style={{ maxWidth: 520 }}
          onSubmit={(e) => {
            e.preventDefault();
            remove.mutate(removing);
          }}
        >
          <p className="muted small">
            {t("myvault.securityKeys.confirmRemove")}
          </p>
          <MasterField value={password} onChange={setPassword} />
          <label className="field">
            <span>{t("myvault.securityKeys.orCode")}</span>
            <input autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />
          </label>
          <ErrorBox error={remove.error} />
          <div className="form-actions">
            <button className="btn btn-danger" disabled={remove.isPending || !password}>
              {remove.isPending ? t("myvault.securityKeys.checking") : t("myvault.securityKeys.removeKey")}
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setRemoving(null)}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      )}
      {adding ? (
        <form
          className="form"
          style={{ maxWidth: 520 }}
          onSubmit={(e) => {
            e.preventDefault();
            add.mutate();
          }}
        >
          <label className="field">
            <span>{t("myvault.securityKeys.nameLabel")}</span>
            <input required maxLength={100} value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <MasterField value={password} onChange={setPassword} />
          <p className="muted small">{t("myvault.securityKeys.linkHint")}</p>
          <ErrorBox error={add.error} />
          <div className="form-actions">
            <button className="btn btn-primary" disabled={add.isPending || !password || !name.trim()}>
              {add.isPending ? t("myvault.securityKeys.waiting") : t("myvault.securityKeys.link")}
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setAdding(false)}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      ) : (
        !removing && (
          <div className="form-actions">
            <button
              className="btn"
              disabled={!s.security_keys_available || !supported}
              title={supported ? undefined : t("myvault.securityKeys.unsupported")}
              onClick={() => setAdding(true)}
            >
              {t("myvault.securityKeys.add")}
            </button>
          </div>
        )
      )}
    </div>
  );
}

function MasterField({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const t = useT();
  return (
    <label className="field">
      <span>{t("myvault.masterField.masterPassword")}</span>
      <input
        type="password"
        autoComplete="current-password"
        required
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </label>
  );
}

function Authenticator({
  s,
  onChange,
  onRecovery,
}: {
  s: VaultStatus;
  onChange: () => void;
  onRecovery: (code: string | null | undefined) => void;
}) {
  const t = useT();
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [setup, setSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [removing, setRemoving] = useState(false);
  const proof = useProof(s);

  const start = useMutation({
    mutationFn: async () => {
      const { loginHash } = await deriveLogin(unlockParams(s), password);
      return api.post<{ secret: string; otpauth_uri: string }>(`${BASE}/2fa/setup`, { master_password_hash: loginHash });
    },
    onSuccess: (data) => {
      setPassword("");
      setSetup(data);
    },
  });
  const enable = useMutation({
    mutationFn: () => api.post<{ recovery_code: string | null }>(`${BASE}/2fa/enable`, { code }),
    onSuccess: (data) => {
      setCode("");
      setSetup(null);
      onRecovery(data.recovery_code);
      onChange();
    },
  });
  const remove = useMutation({
    mutationFn: async () => {
      const { loginHash } = await deriveLogin(unlockParams(s), password);
      return api.post(`${BASE}/2fa/authenticator/remove`, { master_password_hash: loginHash, ...(await proof(code)) });
    },
    onSuccess: () => {
      setPassword("");
      setCode("");
      setRemoving(false);
      onChange();
    },
  });

  return (
    <div className="twofactor-section">
      <h3>
        {t("myvault.authenticator.authenticatorApp")}{" "}{s.authenticator_enabled ? <Badge tone="good">{t("myvault.authenticator.linked")}</Badge> : null}
      </h3>
      {s.authenticator_enabled ? (
        removing ? (
          <form
            className="form"
            style={{ maxWidth: 520 }}
            onSubmit={(e) => {
              e.preventDefault();
              remove.mutate();
            }}
          >
            <MasterField value={password} onChange={setPassword} />
            <label className="field">
              <span>
                {t("myvault.authenticator.codeOrRecovery")}{s.security_keys.length ? t("myvault.authenticator.orKey") : ""}
              </span>
              <input autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />
            </label>
            <ErrorBox error={remove.error} />
            <div className="form-actions">
              <button
                className="btn btn-danger"
                disabled={remove.isPending || !password || (!code && !s.security_keys.length)}
              >
                {remove.isPending ? t("myvault.authenticator.checking") : t("myvault.authenticator.removeApp")}
              </button>
              <button type="button" className="btn btn-ghost" onClick={() => setRemoving(false)}>
                {t("common.cancel")}
              </button>
            </div>
          </form>
        ) : (
          <div className="form-actions">
            <p className="muted small" style={{ margin: 0 }}>
              {t("myvault.authenticator.appsAsk")}
            </p>
            <button className="btn btn-ghost btn-danger-text" onClick={() => setRemoving(true)}>
              {t("myvault.authenticator.remove")}
            </button>
          </div>
        )
      ) : setup ? (
        <form
          className="form"
          style={{ maxWidth: 520 }}
          onSubmit={(e) => {
            e.preventDefault();
            enable.mutate();
          }}
        >
          <p className="muted small">
            {t("myvault.authenticator.scan")}
          </p>
          <QrCode className="qr" text={setup.otpauth_uri} alt={t("myvault.authenticator.qr")} />
          <p className="small">
            {t("myvault.authenticator.cannotScan")}{" "}<code className="mono">{setup.secret}</code>
          </p>
          <label className="field">
            <span>{t("myvault.authenticator.code")}</span>
            <input
              autoComplete="one-time-code"
              inputMode="numeric"
              required
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
          </label>
          <ErrorBox error={enable.error} />
          <div className="form-actions">
            <button className="btn btn-primary" disabled={enable.isPending || code.length < 6}>
              {t("myvault.authenticator.enable")}
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setSetup(null)}>
              {t("common.cancel")}
            </button>
          </div>
        </form>
      ) : (
        <form
          className="form"
          style={{ maxWidth: 520 }}
          onSubmit={(e) => {
            e.preventDefault();
            start.mutate();
          }}
        >
          <MasterField value={password} onChange={setPassword} />
          <ErrorBox error={start.error} />
          <div className="form-actions">
            <button className="btn" disabled={start.isPending || !password}>
              {start.isPending ? t("myvault.authenticator.checking") : t("myvault.authenticator.setUp")}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

function DisableAll({ s, onChange }: { s: VaultStatus; onChange: () => void }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const proof = useProof(s);
  const disable = useMutation({
    mutationFn: async () => {
      const { loginHash } = await deriveLogin(unlockParams(s), password);
      return api.post(`${BASE}/2fa/disable`, { master_password_hash: loginHash, ...(await proof(code)) });
    },
    onSuccess: () => {
      setPassword("");
      setCode("");
      setOpen(false);
      onChange();
    },
  });
  if (!open)
    return (
      <div className="form-actions">
        <button className="btn btn-ghost btn-danger-text" onClick={() => setOpen(true)}>
          {t("myvault.disableAll.title")}
        </button>
      </div>
    );
  return (
    <form
      className="form twofactor-section"
      style={{ maxWidth: 520 }}
      onSubmit={(e) => {
        e.preventDefault();
        disable.mutate();
      }}
    >
      <p className="muted small">{t("myvault.disableAll.hint")}</p>
      <MasterField value={password} onChange={setPassword} />
      <label className="field">
        <span>{t("myvault.disableAll.codeOrRecovery")}{s.security_keys.length ? t("myvault.disableAll.orKey") : ""}</span>
        <input autoComplete="one-time-code" value={code} onChange={(e) => setCode(e.target.value)} />
      </label>
      <ErrorBox error={disable.error} />
      <div className="form-actions">
        <button
          className="btn btn-danger"
          disabled={disable.isPending || !password || (!code && !s.security_keys.length)}
        >
          {disable.isPending ? t("myvault.disableAll.checking") : t("myvault.disableAll.submit")}
        </button>
        <button type="button" className="btn btn-ghost" onClick={() => setOpen(false)}>
          {t("common.cancel")}
        </button>
      </div>
    </form>
  );
}

function ChangePassword({ s, onDone }: { s: VaultStatus; onDone: () => void }) {
  const t = useT();
  const [current, setCurrent] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPw, setConfirmPw] = useState("");
  const [kdf, setKdf] = useState<number>(s.kdf ?? 0);
  const [done, setDone] = useState(false);
  // Backlog 203: ook de encryptiesleutel vervangen (plugin sleutelrotatie).
  const rotationOn = usePluginOn("sleutelrotatie");
  const rotation = useKeyRotation(rotationOn);
  const blockers = rotation.data?.blockers ?? [];
  const [rotate, setRotate] = useState(false);
  const rotating = rotate && rotationOn && blockers.length === 0;
  const [progress, setProgress] = useState<RotationProgress | null>(null);
  const [rotated, setRotated] = useState<RotationResult | null>(null);
  const lockAll = useLockAfterRotation();
  const mismatch = confirmPw.length > 0 && confirmPw !== password;
  // Bij een sleutelrotatie mag het master password blijven: dan blijven de nieuwe velden leeg.
  const needsNew = !rotating || password.length > 0 || confirmPw.length > 0;

  const change = useMutation({
    mutationFn: async (): Promise<RotationResult | null> => {
      const params = unlockParams(s);
      // Zelfde KDF als nu blijft ongewijzigd; anders de standaard van Bitwarden.
      const next =
        kdf === s.kdf
          ? { kdf, iterations: params.iterations, memory: params.memory, parallelism: params.parallelism }
          : kdf === 1
            ? { kdf: 1, ...ARGON2_DEFAULTS }
            : { kdf: 0, iterations: PBKDF2_ITERATIONS };
      if (rotating)
        return rotateVaultKey({
          params,
          currentPassword: current,
          newPassword: password || current,
          next,
          onProgress: setProgress,
        });
      const old = await deriveLogin(params, current);
      const { user_key } = await api.post<{ user_key: string }>(`${BASE}/unlock`, {
        master_password_hash: old.loginHash,
      });
      const payload = await changeMasterPassword(old, user_key, params.salt, password, next);
      await api.post<VaultStatus>(`${BASE}/password`, payload);
      return null;
    },
    onSuccess: (result) => {
      setCurrent("");
      setPassword("");
      setConfirmPw("");
      setDone(result === null);
      setRotated(result);
      setRotate(false);
      if (result) lockAll(t("myvault.changePassword.rotated"));
      onDone();
    },
    onSettled: () => setProgress(null),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (mismatch || !current || (needsNew && (!password || confirmPw !== password))) return;
    setDone(false);
    setRotated(null);
    change.mutate();
  };

  return (
    <Card title={t("myvault.changePassword.title")}>
      <form onSubmit={submit} className="form" style={{ maxWidth: 520 }}>
        <p className="muted small">
          {t("myvault.changePassword.intro")}
        </p>
        {done && <div className="info-box small">{t("myvault.changePassword.changed")}</div>}
        {rotated && <RotationDone r={rotated} />}
        <label className="field">
          <span>{t("myvault.changePassword.current")}</span>
          <input
            type="password"
            autoComplete="current-password"
            required
            value={current}
            onChange={(e) => setCurrent(e.target.value)}
          />
        </label>
        <label className="field">
          <span>{rotating ? t("myvault.changePassword.newOrKeep") : t("myvault.changePassword.new")}</span>
          <input
            type="password"
            autoComplete="new-password"
            required={needsNew}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <label className="field">
          <span>{t("myvault.changePassword.repeatNew")}</span>
          <input
            type="password"
            autoComplete="new-password"
            required={needsNew}
            value={confirmPw}
            onChange={(e) => setConfirmPw(e.target.value)}
          />
          {mismatch && <span className="small" style={{ color: "var(--bad-fg)" }}>{t("myvault.changePassword.mismatch")}</span>}
        </label>
        <label className="field">
          <span>{t("myvault.changePassword.kdf")}</span>
          <select value={kdf} onChange={(e) => setKdf(Number(e.target.value))}>
            <option value={0}>{t("myvault.changePassword.pbkdf2", { number: formatNumber(PBKDF2_ITERATIONS) })}</option>
            <option value={1}>
              {t("myvault.changePassword.argon2", { iterations: ARGON2_DEFAULTS.iterations, memory: ARGON2_DEFAULTS.memory, parallelism: ARGON2_DEFAULTS.parallelism })}
            </option>
          </select>
        </label>
        {rotationOn && (
          <RotateKeyOption checked={rotate} onChange={setRotate} blockers={blockers} disabled={change.isPending} />
        )}
        {progress && <RotationProgressView p={progress} />}
        <ErrorBox error={change.error} />
        <div className="form-actions">
          <button
            className="btn btn-primary"
            disabled={change.isPending || !current || mismatch || (needsNew && (!password || !confirmPw))}
          >
            {change.isPending
              ? rotating
                ? t("myvault.changePassword.replacing")
                : t("myvault.changePassword.deriving")
              : rotating
                ? t("myvault.changePassword.submitRotate")
                : t("myvault.changePassword.submit")}
          </button>
        </div>
      </form>
    </Card>
  );
}
