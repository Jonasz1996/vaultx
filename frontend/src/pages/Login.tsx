import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { api, isLocal } from "../api/client";
import { ErrorBox } from "../components/ui";
import { getAssertion, webAuthnSupported } from "../webauthn";
import { setDefaultLocale } from "../i18n";

const errors: Record<string, string> = {
  invalid_state: "De login is verlopen of ongeldig. Probeer opnieuw.",
  idp_error: "Authentik heeft de login geweigerd.",
  idp_unreachable: "Authentik is momenteel niet bereikbaar.",
  token_invalid: "Het antwoord van Authentik kon niet geverifieerd worden.",
  account_disabled: "Je account is gedeactiveerd in VaultX. Contacteer een beheerder.",
  authentik_not_here: "Inloggen met Authentik kan niet op dit adres. Log in met je VaultX-wachtwoord.",
  authentik_not_configured: "Inloggen met Authentik is niet ingesteld. Log in met je VaultX-wachtwoord.",
  link_no_session: "Koppelen lukt enkel als je eerst met je VaultX-account aangemeld bent.",
  bitwarden_sso_off:
    "Inloggen in de Bitwarden-apps via Authentik staat uit. Een beheerder zet het aan bij Instellingen > Plugins (Bitwarden-apps via Authentik). Inloggen met e-mail en master password werkt altijd.",
  bitwarden_sso_request:
    "Deze aanmeldvraag van een Bitwarden-app klopt niet (onbekende app of terugkeeradres). Start de aanmelding opnieuw vanuit de app.",
  identity_in_use:
    "Dat Authentik-account hoort al bij een ander VaultX-account met inhoud. Een beheerder kan het daar loskoppelen.",
};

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
  const [copied, setCopied] = useState(false);
  return (
    <button
      type="button"
      className="btn btn-wide"
      onClick={() => void navigator.clipboard?.writeText(text).then(() => setCopied(true))}
    >
      {copied ? "Gekopieerd" : label}
    </button>
  );
}

/**
 * "Kan je niet inloggen?": de server geeft een herstelcode voor een openstaand verzoek. Hij zoekt
 * het account daarbij niet op, dus het antwoord is voor elke invoer hetzelfde.
 */
function CannotLogIn({ initial, onBack }: { initial: string; onBack: () => void }) {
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
        <p className="muted">Wachtwoord vergeten, of je beveiligingssleutel kwijt?</p>
        <label className="field">
          <span>Je gebruikersnaam of e-mailadres</span>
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
          {pending ? "Bezig…" : "Herstelcode aanvragen"}
        </button>
        <button type="button" className="btn btn-ghost btn-wide" onClick={onBack}>
          Terug naar inloggen
        </button>
      </form>
    );
  }
  const command = resetCommand(result.code);
  return (
    <div className="login-form recovery">
      <div className="info-box small">
        Je aanvraag is genoteerd. Als er een account bij deze gegevens hoort, kan je systeembeheerder het met
        onderstaande code herstellen.
      </div>
      <p>Geef deze herstelcode aan je systeembeheerder:</p>
      <pre className="recovery-command recovery-code" data-testid="reset-code">
        {result.code}
      </pre>
      <CopyButton text={result.code} label="Code kopiëren" />
      <p className="small">
        De beheerder voert hiermee op de VaultX-server (als root) dit commando uit. De code werkt één keer en is geldig
        tot{" "}
        {new Date(result.expires_at).toLocaleString("nl-BE", {
          dateStyle: "short",
          timeStyle: "short",
        })}
        .
      </p>
      <pre className="recovery-command" data-testid="reset-command">
        {command}
      </pre>
      <CopyButton text={command} label="Commando kopiëren" />
      <p>
        Je krijgt dan een <strong>tijdelijk wachtwoord</strong> waarmee je de toegang tot je account kan herstellen. Het
        werkt één uur. Bij de eerste aanmelding kies je meteen een nieuw wachtwoord; daarna stel je je
        tweestapsverificatie (beveiligingssleutel, authenticator-app) opnieuw in.
      </p>
      <p className="muted small">
        Je kluis blijft versleuteld met je master password; dat kan niemand voor je resetten. Log je in via Authentik?
        Dan regelt Authentik je wachtwoord en MFA.
      </p>
      <button type="button" className="btn btn-primary btn-wide" onClick={onBack}>
        Terug naar inloggen
      </button>
    </div>
  );
}

export function LoginPage() {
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
            {redirecting ? "Aanmelden via Authentik…" : "Laden…"}
          </p>
          {redirecting && (
            <a className="btn btn-ghost btn-wide" href={`/login?lokaal=1&next=${encodeURIComponent(next)}`}>
              Toch zelf inloggen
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
      setLoginError(new Error("De wachtwoorden zijn niet gelijk"));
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
            ? "Log in met je VaultX-account of met Authentik."
            : methods.password
              ? "Log in met je VaultX-account."
              : methods.ldap
                ? "Log in met je Authentik-account."
                : "Beheeromgeving. Je logt in met je Authentik-account."}
        </p>
        {params.get("logged_out") && <div className="info-box">Je bent uitgelogd.</div>}
        {local && methods.authentik && (methods.silent || methods.auto_redirect) && (
          <div className="info-box small">Noodtoegang: VaultX stuurt je hier niet automatisch naar Authentik.</div>
        )}
        {methods.lan_only && !methods.password && (
          <div className="info-box small">
            Van buitenaf log je in via Authentik. Met je VaultX-wachtwoord inloggen kan enkel op je thuisnetwerk.
          </div>
        )}
        {!showForm && !methods.authentik && (
          <div className="warn-box small">
            Op dit adres kan je niet inloggen. Gebruik het gewone adres van VaultX, of thuis het LAN-adres.
          </div>
        )}
        {error && <div className="error-box">{errors[error] ?? `Login mislukt (${error}).`}</div>}
        {help && <CannotLogIn initial={login} onBack={() => setHelp(false)} />}
        {change && !help && (
          <form className="form login-form" onSubmit={submitChange}>
            <div className="info-box small">
              Je logt in met een tijdelijk wachtwoord. Kies nu je eigen, nieuwe wachtwoord.
            </div>
            <label className="field">
              <span>Nieuw wachtwoord</span>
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
              <span>Nogmaals</span>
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
              {pending ? "Bezig…" : "Wachtwoord instellen en inloggen"}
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
                <span>Code uit je authenticator-app</span>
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
                Steek je beveiligingssleutel in en raak hem aan, of gebruik je passkey. Je browser vraagt erom.
              </div>
            ) : (
              <>
                {!step.security_key_options && !step.totp && (
                  <div className="info-box small">
                    Je beveiligingssleutel werkt enkel op de domeinnaam van VaultX, niet op dit adres. Log daar in, of
                    gebruik je herstelcode (die zet de tweede stap voor je login uit). Koppel ook een authenticator-app
                    op je accountpagina: die werkt op elk adres.
                  </div>
                )}
                <label className="field">
                  <span>Herstelcode</span>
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
                ? "Bezig…"
                : otp !== null
                  ? "Inloggen"
                  : recovery === null
                    ? "Beveiligingssleutel gebruiken"
                    : "Inloggen met herstelcode"}
            </button>
            <div className="form-actions">
              {step.security_key_options && webAuthnSupported() && (otp !== null || recovery !== null) && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => (setOtp(null), setRecovery(null), setLoginError(null))}
                >
                  Met mijn sleutel
                </button>
              )}
              {step.totp && otp === null && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => (setOtp(""), setRecovery(null), setLoginError(null))}
                >
                  Code uit de app
                </button>
              )}
              {recovery === null && (
                <button
                  type="button"
                  className="btn btn-ghost"
                  onClick={() => (setRecovery(""), setOtp(null), setLoginError(null))}
                >
                  Herstelcode gebruiken
                </button>
              )}
              <button type="button" className="btn btn-ghost" onClick={() => (setStep(null), setLoginError(null))}>
                Terug
              </button>
            </div>
          </form>
        )}
        {methods.authentik && !step && !change && !help && (
          <a className="btn btn-primary btn-wide" href={`/auth/login?next=${encodeURIComponent(next)}`}>
            Inloggen met Authentik
          </a>
        )}
        {showForm && !openForm && !step && !change && !help && (
          <button type="button" className="btn btn-ghost btn-wide" onClick={() => setFormOpen(true)}>
            Inloggen zonder Authentik
          </button>
        )}
        {openForm && authentikButton && !step && !change && !help && (
          <div className="login-divider">
            <span>of zonder Authentik</span>
          </div>
        )}
        {openForm && !step && !change && !help && (
          <>
            {methods.mfa_outside && !ldapMode && (
              <div className="info-box small">
                Van buitenaf vraagt VaultX na je wachtwoord altijd een tweede stap (authenticator-app of
                beveiligingssleutel).
              </div>
            )}
            <form className="form login-form" onSubmit={submit}>
              {methods.password && methods.ldap && (
                <div className="segmented" role="tablist" aria-label="Waarmee inloggen">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={!ldapMode}
                    className={ldapMode ? "btn btn-ghost small" : "btn small"}
                    onClick={() => (setViaLdap(false), setLoginError(null))}
                  >
                    VaultX-account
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
                <span>{ldapMode ? "Gebruikersnaam in Authentik" : "Gebruikersnaam of e-mail"}</span>
                <input
                  required
                  autoComplete="username"
                  autoFocus
                  value={login}
                  onChange={(e) => setLogin(e.target.value)}
                />
              </label>
              <label className="field">
                <span>Wachtwoord</span>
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
                  <span>Code uit je authenticator-app</span>
                  <input
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    placeholder="enkel als je MFA gebruikt in Authentik"
                    value={code}
                    onChange={(e) => setCode(e.target.value)}
                  />
                </label>
              )}
              <ErrorBox error={loginError} />
              <button className="btn btn-primary btn-wide" disabled={pending}>
                {pending ? "Bezig…" : "Inloggen"}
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
                  Wachtwoord vergeten of kan je niet inloggen?
                </a>
              )}
            </form>
          </>
        )}
        {!methods.authentik && methods.authentik_url && !step && !change && !help && (
          <>
            {openForm && (
              <div className="login-divider">
                <span>of</span>
              </div>
            )}
            <a className="btn btn-wide" href={methods.authentik_url}>
              Inloggen via Authentik (op {new URL(methods.authentik_url).host})
            </a>
            <p className="muted small">
              Authentik kan niet op dit adres. De knop opent de loginpagina op de publieke naam van VaultX.
            </p>
          </>
        )}
      </div>
    </main>
  );
}
