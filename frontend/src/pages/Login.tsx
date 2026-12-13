import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { api, isLocal } from "../api/client";
import { ErrorBox } from "../components/ui";
import { getAssertion, webAuthnSupported } from "../webauthn";
import { locale, setDefaultLocale, useT } from "../i18n";

const ERRORS = new Set([
  "invalid_state",
  "idp_error",
  "idp_unreachable",
  "token_invalid",
  "account_disabled",
  "authentik_not_here",
  "link_no_session",
  "bitwarden_sso_off",
  "bitwarden_sso_request",
  "identity_in_use",
  "authentik_not_configured",
]);

interface Methods {
  authentik: boolean;
  password: boolean;
  /** FR-606: met je Authentik-account via de LDAP-outpost (naam, wachtwoord, eventueel code). */
  ldap?: boolean;
  /** Strenge modus, van buitenaf: wachtwoord en LDAP enkel op het thuisnetwerk. */
  lan_only?: boolean;
  /** Van buitenaf met je VaultX-wachtwoord: altijd een tweede stap. */
  mfa_outside?: boolean;
  /** Eerst stil bij Authentik proberen (prompt=none): wie daar aangemeld is, zit meteen binnen. */
  silent?: boolean;
  /** Zonder Authentik-sessie meteen naar het aanmelden bij Authentik, zonder knop. */
  auto_redirect?: boolean;
  /** Authentik kan niet op dit adres (bv. het LAN-IP): de loginpagina op de publieke naam. */
  authentik_url?: string | null;
  /** Standaardtaal van de installatie (Integraties > Taal), zolang niemand ingelogd is. */
  default_locale?: string;
}

// Hoogstens twee automatische pogingen per minuut, ook als er onderweg iets misloopt (bv. een
// sessiecookie die de browser niet bewaart): nooit een lus tussen VaultX en Authentik.
const AUTO_KEY = "vaultx.autoLogin";
const AUTO_WINDOW_MS = 60_000;
const AUTO_MAX = 2;

function autoAllowed(): boolean {
  try {
    const now = Date.now();
    const recent = (JSON.parse(sessionStorage.getItem(AUTO_KEY) ?? "[]") as number[]).filter(
      (t) => typeof t === "number" && now - t < AUTO_WINDOW_MS,
    );
    if (recent.length >= AUTO_MAX) return false;
    sessionStorage.setItem(AUTO_KEY, JSON.stringify([...recent, now]));
  } catch {
    // Geen sessionStorage: toch proberen, de server stuurt hoogstens één keer door.
  }
  return true;
}

/** Wachtwoord klopt, nu nog de beveiligingssleutel (of de herstelcode). */
interface SecondStep {
  second_step: "security_key";
  ticket: string;
  security_key_options: Record<string, unknown> | null;
  /** Een code uit de authenticator-app kan ook (werkt op elk adres, ook het LAN-IP). */
  totp?: boolean;
}

/** Tijdelijk wachtwoord (accountherstel): eerst een eigen wachtwoord kiezen. */
interface PasswordChange {
  password_change: "required";
  ticket: string;
  temporary_until: string;
}

/** Waarde veilig tussen enkele aanhalingstekens voor een shell (bash). */
function shellQuote(value: string): string {
  return `'${value.replace(/'/g, `'\\''`)}'`;
}

/** Wat de beheerder op de VaultX-server uitvoert (Debian-container, als root). */
export function resetCommand(code: string): string {
  return (
    "set -a; . /etc/vaultx/vaultx.env; set +a; cd /opt/vaultx/backend && " +
    `/opt/vaultx/venv/bin/python -m app.cli reset-account ${shellQuote(code)}`
  );
}

interface ResetCode {
  code: string;
  expires_at: string;
}

function CopyButton({ text, label }: { text: string; label: string }) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="btn btn-wide"
      onClick={() => void navigator.clipboard?.writeText(text).then(() => setCopied(true))}
    >
      {copied ? t("common.copied") : label}
    </button>
  );
}

/**
 * "Kan je niet inloggen?": de server geeft een herstelcode voor een openstaand verzoek. Hij zoekt
 * het account daarbij niet op, dus het antwoord is voor elke invoer hetzelfde.
 */
function CannotLogIn({ initial, onBack }: { initial: string; onBack: () => void }) {
  const t = useT();
  const [login, setLogin] = useState(initial);
  const [result, setResult] = useState<ResetCode | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setPending(true);
    setError(null);
    try {
      setResult(await api.post<ResetCode>("/auth/password/reset-request", { login }));
    } catch (err) {
      setError(err);
    } finally {
      setPending(false);
    }
  };
  if (!result) {
    return (
      <form className="form login-form" onSubmit={submit}>
        <p className="muted">{t("login.help.intro")}</p>
        <label className="field">
          <span>{t("login.help.login")}</span>
          <input
            required
            autoComplete="username"
            autoFocus
            maxLength={320}
            value={login}
            onChange={(e) => setLogin(e.target.value)}
          />
        </label>
        <ErrorBox error={error} />
        <button className="btn btn-primary btn-wide" disabled={pending}>
          {pending ? t("common.busy") : t("login.help.request")}
        </button>
        <button type="button" className="btn btn-ghost btn-wide" onClick={onBack}>
          {t("login.help.back")}
        </button>
      </form>
    );
  }
  const command = resetCommand(result.code);
  return (
    <div className="login-form recovery">
      <div className="info-box small">
        {t("login.help.noted")}
      </div>
      <p>{t("login.help.giveCode")}</p>
      <pre className="recovery-command recovery-code" data-testid="reset-code">
        {result.code}
      </pre>
      <CopyButton text={result.code} label={t("login.help.copyCode")} />
      <p className="small">
        {t("login.help.command", {
          until: new Date(result.expires_at).toLocaleString(locale(), { dateStyle: "short", timeStyle: "short" }),
        })}
      </p>
      <pre className="recovery-command" data-testid="reset-command">
        {command}
      </pre>
      <CopyButton text={command} label={t("login.help.copyCommand")} />
      <p>
        {t("login.help.temporary")}
      </p>
      <p className="muted small">
        {t("login.help.vault")}
      </p>
      <button type="button" className="btn btn-primary btn-wide" onClick={onBack}>
        {t("login.help.back")}
      </button>
    </div>
  );
}

export function LoginPage() {
  const t = useT();
  const [params] = useSearchParams();
  const error = params.get("error");
  const next = params.get("next") ?? "/";
  const [methods, setMethods] = useState<Methods | null>(null);
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  // Waarmee het formulier inlogt: het VaultX-wachtwoord of je Authentik-account via LDAP.
  const [viaLdap, setViaLdap] = useState<boolean | null>(null);
  const [pending, setPending] = useState(false);
  const [loginError, setLoginError] = useState<unknown>(null);
  const [step, setStep] = useState<SecondStep | null>(null);
  const [recovery, setRecovery] = useState<string | null>(null);
  const [otp, setOtp] = useState<string | null>(null);
  const [redirecting, setRedirecting] = useState(false);
  const [change, setChange] = useState<PasswordChange | null>(null);
  const [newPassword, setNewPassword] = useState("");
  const [newPassword2, setNewPassword2] = useState("");
  const [help, setHelp] = useState(params.has("herstel"));
  // ?lokaal=1: altijd de gewone loginpagina, nooit doorsturen (noodtoegang als Authentik plat ligt).
  const local = isLocal();
  // Authentik is de standaardknop; het formulier voor je VaultX-wachtwoord opent met een link.
  const [formOpen, setFormOpen] = useState(false);

  useEffect(() => {
    api
      .get<Methods>("/auth/methods")
      .then((m) => {
        setDefaultLocale(m.default_locale);
        const quiet = local || error || params.get("logged_out") || params.get("stil") || params.has("herstel");
        if (!quiet && (m.silent || m.auto_redirect) && autoAllowed()) {
          setRedirecting(true);
          const query = new URLSearchParams({ next });
          if (m.silent) query.set("silent", "1");
          window.location.replace(`/auth/login?${query}`);
          return;
        }
        setMethods(m);
      })
      .catch(() => setMethods({ authentik: true, password: false }));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- eenmalig bij het laden: doorsturen hoort bij de eerste weergave, niet bij elke URL-wijziging
  }, []);

  if (!methods) {
    return (
      <main className="login">
        <div className="login-card">
          <img src="/favicon.svg" alt="" width={48} height={48} />
          <h1>VaultX</h1>
          <p className="muted" role="status">
            {redirecting ? t("login.redirecting") : t("login.loading")}
          </p>
          {redirecting && (
            <a className="btn btn-ghost btn-wide" href={`/login?lokaal=1&next=${encodeURIComponent(next)}`}>
              {t("login.loginMyself")}
            </a>
          )}
        </div>
      </main>
    );
  }

  const ldapMode = viaLdap ?? (!!methods.ldap && !methods.password);
  const showForm = methods.password || !!methods.ldap;
  const authentikButton = methods.authentik;
  // Na een fout (bv. Authentik onbereikbaar) staat het formulier meteen open.
  const openForm = showForm && (formOpen || local || !authentikButton || !!error);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setPending(true);
    setLoginError(null);
    if (ldapMode) {
      try {
        const res = await api.post<{ redirect_url: string }>("/auth/ldap", {
          login,
          password,
          code: code || null,
          next,
        });
        window.location.assign(res.redirect_url);
      } catch (err) {
        setLoginError(err);
        setPassword("");
        setCode("");
        setPending(false);
      }
      return;
    }
    try {
      const res = await api.post<{ redirect_url: string } | SecondStep | PasswordChange>("/auth/password", {
        login,
        password,
        next,
      });
      if ("redirect_url" in res) {
        window.location.assign(res.redirect_url);
        return;
      }
      setPassword("");
      if ("password_change" in res) {
        setChange(res);
        setPending(false);
        return;
      }
      setStep(res);
      setPending(false);
      setOtp(null);
      setRecovery(null);
      if (res.security_key_options && webAuthnSupported()) void withKey(res);
      else if (res.totp) setOtp("");
      else setRecovery("");
    } catch (err) {
      setLoginError(err);
      setPassword("");
      setPending(false);
    }
  };

  const finish = async (s: SecondStep, answer: Record<string, unknown>) => {
    setPending(true);
    setLoginError(null);
    try {
      const res = await api.post<{ redirect_url: string }>("/auth/password/second-step", {
        ticket: s.ticket,
        next,
        ...answer,
      });
      window.location.assign(res.redirect_url);
    } catch (err) {
      setLoginError(err);
      setPending(false);
      // Ticket verlopen of te veel pogingen: terug naar het wachtwoord.
      if ((err as { status?: number })?.status === 429) setStep(null);
    }
  };

  const submitChange = async (e: FormEvent) => {
    e.preventDefault();
    if (!change) return;
    if (newPassword !== newPassword2) {
      setLoginError(new Error(t("login.change.mismatch")));
      return;
    }
    setPending(true);
    setLoginError(null);
    try {
      const res = await api.post<{ redirect_url: string }>("/auth/password/change-temporary", {
        ticket: change.ticket,
        new_password: newPassword,
      });
      window.location.assign(res.redirect_url);
    } catch (err) {
      setLoginError(err);
      setPending(false);
      // Verlopen: terug naar het tijdelijke wachtwoord.
      if ((err as { status?: number })?.status === 401) setChange(null);
    }
  };

  const withKey = async (s: SecondStep) => {
    if (!s.security_key_options) return;
    setLoginError(null);
    try {
      await finish(s, {
        security_key: await getAssertion(s.security_key_options),
      });
    } catch (err) {
      setLoginError(err);
    }
  };

  return (
    <main className="login">
      <div className="login-card">
        <img src="/favicon.svg" alt="" width={48} height={48} />
        <h1>VaultX</h1>
        <p className="muted">
          {methods.password && methods.authentik
            ? t("login.intro.both")
            : methods.password
              ? t("login.intro.password")
              : methods.ldap
                ? t("login.intro.ldap")
                : t("login.intro.authentik")}
        </p>
        {params.get("logged_out") && <div className="info-box">{t("login.loggedOut")}</div>}
        {local && methods.authentik && (methods.silent || methods.auto_redirect) && (
          <div className="info-box small">{t("login.emergency")}</div>
        )}
        {methods.lan_only && !methods.password && (
          <div className="info-box small">
            {t("login.lanOnly")}
          </div>
        )}
        {!showForm && !methods.authentik && (
          <div className="warn-box small">
            {t("login.notHere")}
          </div>
        )}
        {error && (
          <div className="error-box">
            {ERRORS.has(error) ? t(`login.error.${error}`) : t("login.error.other", { error })}
          </div>
        )}
        {help && <CannotLogIn initial={login} onBack={() => setHelp(false)} />}
        {change && !help && (
          <form className="form login-form" onSubmit={submitChange}>
            <div className="info-box small">
              {t("login.change.intro")}
            </div>
            <label className="field">
              <span>{t("login.change.new")}</span>
              <input
                required
                autoFocus
                type="password"
                autoComplete="new-password"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
              />
            </label>
            <label className="field">
              <span>{t("login.change.again")}</span>
              <input
                required
                type="password"
                autoComplete="new-password"
                value={newPassword2}
                onChange={(e) => setNewPassword2(e.target.value)}
              />
            </label>
            <ErrorBox error={loginError} />
            <button className="btn btn-primary btn-wide" disabled={pending}>
              {pending ? t("common.busy") : t("login.change.submit")}
            </button>
          </form>
        )}
        {step && !help && (
          <form
            className="form login-form"
            onSubmit={(e) => {
              e.preventDefault();
              if (otp !== null) void finish(step, { code: otp });
              else if (recovery !== null) void finish(step, { recovery_code: recovery });
              else void withKey(step);
            }}
          >
            {otp !== null ? (
              <label className="field">
                <span>{t("login.otp")}</span>
                <input
                  required
                  autoFocus
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  value={otp}
                  onChange={(e) => setOtp(e.target.value)}
                />
              </label>
            ) : recovery === null ? (
              <div className="info-box">
                {t("login.key.touch")}
              </div>
            ) : (
              <>
                {!step.security_key_options && !step.totp && (
                  <div className="info-box small">
                    {t("login.key.notHere")}
                  </div>
                )}
                <label className="field">
                  <span>{t("login.recovery")}</span>
                  <input
                    required
                    autoFocus
                    autoComplete="one-time-code"
                    value={recovery}
                    onChange={(e) => setRecovery(e.target.value)}
                  />
                </label>
              </>
            )}
            <ErrorBox error={loginError} />
            <button className="btn btn-primary btn-wide" disabled={pending || recovery === "" || otp === ""}>
              {pending
                ? t("common.busy")
                : otp !== null
                  ? t("login.submit")
                  : recovery === null
                    ? t("login.key.use")
                    : t("login.recoverySubmit")}
            </button>
            <div className="form-actions">
              {step.security_key_options && webAuthnSupported() && (otp !== null || recovery !== null) && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => (setOtp(null), setRecovery(null), setLoginError(null))}
                >
                  {t("login.key.mine")}
                </button>
              )}
              {step.totp && otp === null && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => (setOtp(""), setRecovery(null), setLoginError(null))}
                >
                  {t("login.otpFromApp")}
                </button>
              )}
              {recovery === null && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => (setRecovery(""), setOtp(null), setLoginError(null))}
                >
                  {t("login.recoveryUse")}
                </button>
              )}
              <button type="button" className="btn btn-ghost" onClick={() => (setStep(null), setLoginError(null))}>
                {t("login.back")}
              </button>
            </div>
          </form>
        )}
        {methods.authentik && !step && !change && !help && (
          <a className="btn btn-primary btn-wide" href={`/auth/login?next=${encodeURIComponent(next)}`}>
            {t("login.withAuthentik")}
          </a>
        )}
        {showForm && !openForm && !step && !change && !help && (
          <button type="button" className="btn btn-ghost btn-wide" onClick={() => setFormOpen(true)}>
            {t("login.withoutAuthentik")}
          </button>
        )}
        {openForm && authentikButton && !step && !change && !help && (
          <div className="login-divider">
            <span>{t("login.orWithout")}</span>
          </div>
        )}
        {openForm && !step && !change && !help && (
          <>
            {methods.mfa_outside && !ldapMode && (
              <div className="info-box small">
                {t("login.mfaOutside")}
              </div>
            )}
            <form className="form login-form" onSubmit={submit}>
              {methods.password && methods.ldap && (
                <div className="segmented" role="tablist" aria-label={t("login.how")}>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={!ldapMode}
                    className={ldapMode ? "btn btn-ghost small" : "btn small"}
                    onClick={() => (setViaLdap(false), setLoginError(null))}
                  >
                    {t("login.vaultxAccount")}
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={ldapMode}
                    className={ldapMode ? "btn small" : "btn btn-ghost small"}
                    onClick={() => (setViaLdap(true), setLoginError(null))}
                  >
                    Authentik (LDAP)
                  </button>
                </div>
              )}
              <label className="field">
                <span>{ldapMode ? t("login.usernameAuthentik") : t("login.username")}</span>
                <input
                  required
                  autoComplete="username"
                  autoFocus
                  value={login}
                  onChange={(e) => setLogin(e.target.value)}
                />
              </label>
              <label className="field">
                <span>{t("login.password")}</span>
                <input
                  required
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </label>
              {ldapMode && (
                <label className="field">
                  <span>{t("login.otp")}</span>
                  <input
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    placeholder={t("login.otpOptional")}
                    value={code}
                    onChange={(e) => setCode(e.target.value)}
                  />
                </label>
              )}
              <ErrorBox error={loginError} />
              <button className="btn btn-primary btn-wide" disabled={pending}>
                {pending ? t("common.busy") : t("login.submit")}
              </button>
              {!ldapMode && (
                <a
                  className="login-help-link small"
                  href="/login?herstel=1"
                  onClick={(e) => {
                    e.preventDefault();
                    setHelp(true);
                    setLoginError(null);
                  }}
                >
                  {t("login.forgot")}
                </a>
              )}
            </form>
          </>
        )}
        {!methods.authentik && methods.authentik_url && !step && !change && !help && (
          <>
            {openForm && (
              <div className="login-divider">
                <span>{t("login.or")}</span>
              </div>
            )}
            <a className="btn btn-wide" href={methods.authentik_url}>
              {t("login.viaAuthentikAt", { host: new URL(methods.authentik_url).host })}
            </a>
            <p className="muted small">
              {t("login.authentikElsewhere")}
            </p>
          </>
        )}
      </div>
    </main>
  );
}
