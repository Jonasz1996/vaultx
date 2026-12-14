/**
 * Jonas 14/12 (vóór de publicatie): een beheerder die met een VaultX-wachtwoord kan inloggen maar
 * nog geen tweede stap heeft (authenticator-app of beveiligingssleutel), krijgt bovenaan elke pagina
 * de vraag om er een in te stellen. "Later" verbergt de vraag tot je het tabblad sluit; op je eigen
 * accountpagina, waar je ze instelt, staat ze niet.
 */
import { useId, useState } from "react";
import { Link, useLocation } from "react-router";
import type { Me } from "../api/types";
import { useT } from "../i18n";

const LATER = "vaultx.mfaNudge.later";

/** Moet `me` de vraag krijgen? Enkel een beheerder met een wachtwoord en zonder tweede stap. */
export function needsMfaNudge(me: Pick<Me, "is_admin" | "has_password" | "login_second_factor"> | undefined): boolean {
  return Boolean(me && me.is_admin && me.has_password && me.login_second_factor === false);
}

function laterChosen(): boolean {
  try {
    return sessionStorage.getItem(LATER) === "1";
  } catch {
    return false;
  }
}

export function MfaNudge({ me }: { me: Me }) {
  const t = useT();
  const { pathname } = useLocation();
  const title = useId();
  const [later, setLater] = useState(laterChosen);
  const own = `/users/${me.id}`;
  if (!needsMfaNudge(me) || later || pathname === own) return null;
  return (
    <section className="warn-box mfa-nudge" aria-labelledby={title}>
      <strong id={title}>{t("shell.mfaNudge.title")}</strong>
      <p>{t("shell.mfaNudge.text")}</p>
      <div className="actions-inline">
        <Link className="btn btn-primary" to={`${own}#tweestap`}>
          {t("shell.mfaNudge.setUp")}
        </Link>
        <button
          type="button"
          className="btn btn-ghost"
          onClick={() => {
            try {
              sessionStorage.setItem(LATER, "1");
            } catch {
              /* geen opslag (privévenster): verborgen tot je de pagina herlaadt */
            }
            setLater(true);
          }}
        >
          {t("shell.mfaNudge.later")}
        </button>
      </div>
    </section>
  );
}
