// Het veld Gebruikersnaam in de editor van de webkluis. Met de plugin `gebruikersnamen` (backlog 277)
// staan er Genereren en ⚙ naast, zoals bij het wachtwoord: een willekeurig woord, een e-mail met plus-adres
// of een catch-all-adres (usernameGenerator.ts). Zonder de plugin is het een gewoon veld.
import { useRef, useState } from "react";
import { usePluginOn } from "../api/hooks";
import { ErrorBox } from "../components/ui";
import { useT } from "../i18n";
import {
  generateUsername,
  loadUsernameOptions,
  saveUsernameOptions,
  UsernameError,
  type UsernameKind,
  type UsernameOptions,
  type UsernameTag,
} from "./usernameGenerator";
import { useWebVault } from "./webSession";

export function UsernameInput({
  value,
  onChange,
  website,
}: {
  value: string;
  onChange: (v: string) => void;
  /** De eerste website van het item, voor een adres met de website erin. */
  website: string | null;
}) {
  const t = useT();
  const on = usePluginOn("gebruikersnamen");
  const { email } = useWebVault();
  const [o, setO] = useState<UsernameOptions>(loadUsernameOptions);
  const [showOpts, setShowOpts] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Een e-mailadres of domein typen maakt pas een nieuwe naam bij het verlaten van het veld.
  const typed = useRef(false);

  if (!on) {
    return (
      <label className="field">
        <span>{t("vault.username.label")}</span>
        <input autoComplete="off" value={value} onChange={(e) => onChange(e.target.value)} />
      </label>
    );
  }

  /** quiet: na een wijziging van de instellingen; ontbreekt er nog iets, dan blijft het veld zoals het was. */
  const generate = async (next = o, quiet = false) => {
    try {
      const out = generateUsername(next, { email, website });
      onChange(typeof out === "string" ? out : await out);
      setError(null);
    } catch (e) {
      if (quiet && e instanceof UsernameError) setError(null);
      else setError(t(`vault.username.error.${e instanceof UsernameError ? e.reason : "words"}`));
    }
  };
  const update = (patch: Partial<UsernameOptions>, regenerate = true) => {
    const next = { ...o, ...patch };
    setO(next);
    saveUsernameOptions(next);
    if (regenerate) void generate(next, true);
  };
  const typedField = (patch: Partial<UsernameOptions>) => {
    typed.current = true;
    update(patch, false);
  };
  const leaveField = () => {
    if (typed.current) void generate(o, true);
    typed.current = false;
  };
  const tagSelect = (
    <label className="row">
      {t("vault.username.tag")}
      <select value={o.tag} onChange={(e) => update({ tag: e.target.value as UsernameTag })}>
        <option value="random">{t("vault.username.tagRandom")}</option>
        <option value="website">{t("vault.username.tagWebsite")}</option>
      </select>
    </label>
  );

  return (
    <div className="field">
      <span>{t("vault.username.label")}</span>
      <div className="row">
        <input
          aria-label={t("vault.username.label")}
          autoComplete="off"
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
        <button type="button" className="btn" aria-label={t("vault.username.generate")} onClick={() => void generate()}>
          {t("vault.username.generateShort")}
        </button>
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() => setShowOpts(!showOpts)}
          aria-expanded={showOpts}
          aria-label={t("vault.username.settings")}
        >
          ⚙
        </button>
      </div>
      {showOpts && (
        <div className="row wrap wv-gen small">
          <label className="row">
            {t("vault.username.kindShort")}
            <select
              aria-label={t("vault.username.kind")}
              value={o.kind}
              onChange={(e) => update({ kind: e.target.value as UsernameKind })}
            >
              <option value="word">{t("vault.username.word")}</option>
              <option value="plus">{t("vault.username.plus")}</option>
              <option value="catchall">{t("vault.username.catchall")}</option>
            </select>
          </label>
          {o.kind === "word" && (
            <>
              <label className="check">
                <input type="checkbox" checked={o.capitalize} onChange={(e) => update({ capitalize: e.target.checked })} />
                {t("vault.username.capitalize")}
              </label>
              <label className="check">
                <input type="checkbox" checked={o.number} onChange={(e) => update({ number: e.target.checked })} />
                {t("vault.username.number")}
              </label>
            </>
          )}
          {o.kind === "plus" && (
            <>
              <label className="row">
                {t("vault.username.email")}
                <input
                  type="email"
                  autoComplete="off"
                  value={o.email}
                  placeholder={email ?? ""}
                  maxLength={254}
                  onChange={(e) => typedField({ email: e.target.value })}
                  onBlur={leaveField}
                  style={{ width: 220 }}
                />
              </label>
              {tagSelect}
              <span className="muted">{t("vault.username.plusHint")}</span>
            </>
          )}
          {o.kind === "catchall" && (
            <>
              <label className="row">
                {t("vault.username.domain")}
                <input
                  autoComplete="off"
                  value={o.domain}
                  placeholder="example.com"
                  maxLength={253}
                  onChange={(e) => typedField({ domain: e.target.value })}
                  onBlur={leaveField}
                  style={{ width: 180 }}
                />
              </label>
              {tagSelect}
              <span className="muted">{t("vault.username.catchallHint")}</span>
            </>
          )}
        </div>
      )}
      <ErrorBox error={error} />
    </div>
  );
}
