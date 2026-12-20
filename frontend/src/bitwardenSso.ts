import { t } from "./i18n";
/**
 * Bitwarden-apps via Authentik (plugin bitwarden-sso, backlog 178).
 *
 * De extensie, de desktop-app en de CLI van Bitwarden openen voor *Eenmalige aanmelding*
 * `{webkluis}/#/sso?clientId=…&redirectUri=…&state=…&codeChallenge=…`, zoals bij de webkluis van
 * Bitwarden. Dat is de startpagina van VaultX met een hash: vóór de webinterface laadt, vraagt deze
 * code `/identity/sso/prevalidate` en stuurt de browser door naar `/identity/connect/authorize`.
 * VaultX controleert daar de terugkeer naar de app en Authentik doet de rest. De gsm-apps gaan
 * meteen naar authorize, zonder deze pagina.
 */

export interface SsoStart {
  clientId: string;
  redirectUri: string;
  state: string;
  codeChallenge: string;
  /** De SSO-identificatie: maakt voor VaultX niet uit (één identity provider), gaat mee in de state. */
  identifier: string;
}

const PREFIX = "#/sso?";

export function isSsoHash(hash: string): boolean {
  return hash === "#/sso" || hash.startsWith(PREFIX);
}

function cleanIdentifier(value: string | null): string {
  const clean = (value ?? "").replace(/[^A-Za-z0-9._-]/g, "").slice(0, 64);
  return clean || "vaultx";
}

/** De vraag van de app uit `#/sso?…`, of null als er iets ontbreekt. */
export function parseSsoHash(hash: string): SsoStart | null {
  if (!hash.startsWith(PREFIX)) return null;
  const q = new URLSearchParams(hash.slice(PREFIX.length));
  const start = {
    clientId: q.get("clientId") ?? "",
    redirectUri: q.get("redirectUri") ?? "",
    state: q.get("state") ?? "",
    codeChallenge: q.get("codeChallenge") ?? "",
    identifier: cleanIdentifier(q.get("identifier")),
  };
  if (!start.clientId || !start.redirectUri || !start.state || !start.codeChallenge) return null;
  return start;
}

/** Zoals sso.component.ts van Bitwarden: de identificatie gaat achteraan in de state mee
 * (`_identifier=`), de app vergelijkt enkel het deel ervoor. */
export function authorizeUrl(start: SsoStart, token: string): string {
  const state = start.state.includes("_identifier=") ? start.state : `${start.state}_identifier=${start.identifier}`;
  const q = new URLSearchParams({
    client_id: start.clientId,
    redirect_uri: start.redirectUri,
    response_type: "code",
    scope: "api offline_access",
    state,
    code_challenge: start.codeChallenge,
    code_challenge_method: "S256",
    response_mode: "query",
    domain_hint: start.identifier,
    ssoToken: token,
  });
  return `/identity/connect/authorize?${q.toString()}`;
}

function show(root: HTMLElement, title: string, text: string, error = false): void {
  const main = document.createElement("main");
  main.className = "login";
  const card = document.createElement("div");
  card.className = "login-card";
  const h1 = document.createElement("h1");
  h1.textContent = title;
  const p = document.createElement("p");
  p.textContent = text;
  p.setAttribute("role", error ? "alert" : "status");
  card.append(h1, p);
  if (error) {
    const a = document.createElement("a");
    a.href = "/";
    a.textContent = t("ui.bitwardenSso.toVaultx");
    card.append(a);
  }
  main.append(card);
  root.replaceChildren(main);
}

/** Start de aanmelding van een Bitwarden-app; ``go`` navigeert (in tests een spion). */
export async function startBitwardenSso(
  hash: string,
  root: HTMLElement,
  go: (url: string) => void = (url) => window.location.replace(url),
): Promise<void> {
  document.title = t("ui.bitwardenSso.vaultxSignInThroughAuthentik");
  const title = t("ui.bitwardenSso.signInThroughAuthentik");
  const start = parseSsoHash(hash);
  if (!start) {
    show(root, title, t("ui.bitwardenSso.thisSignInRequestFrom"), true);
    return;
  }
  show(root, title, t("ui.bitwardenSso.yourBitwardenAppSignsIn"));
  let res: Response;
  try {
    res = await fetch(`/identity/sso/prevalidate?domainHint=${encodeURIComponent(start.identifier)}`, {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
    });
  } catch {
    show(root, title, t("ui.bitwardenSso.vaultxIsNotReachableTry"), true);
    return;
  }
  const body = (await res.json().catch(() => ({}))) as { token?: unknown; message?: unknown };
  if (!res.ok || typeof body.token !== "string") {
    const reason = typeof body.message === "string" ? body.message : t("ui.bitwardenSso.signingInThroughAuthentikDoesn");
    show(root, title, reason, true);
    return;
  }
  go(authorizeUrl(start, body.token));
}
