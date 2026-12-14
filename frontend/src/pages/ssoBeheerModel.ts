// Types en hulpfuncties van SSO-beheer (los van de pagina, zodat vitest ze kan testen).
import type { Vars } from "../i18n";
import { originKey } from "../vault/appCoverage";
import type { ItemView } from "../vault/items";

export interface LiveApp {
  slug: string;
  name: string;
  method: "oidc" | "saml" | "forward_auth" | "ldap" | null;
  method_label: string;
  provider_pk: number | null;
  provider_name: string | null;
  client_id: string | null;
  client_type: string | null;
  launch_url: string | null;
  redirect_uris: string[];
  external_host: string | null;
  groups: string[];
  groups_known: boolean;
  in_outpost: boolean | null;
  hosts: string[];
  admin_url: string | null;
  /** Backlog 268: heeft de app een pictogram in Authentik, en waar het te zien is (of null). */
  has_icon?: boolean;
  icon_url?: string | null;
}

/** Backlog 268: apps in Authentik zonder pictogram waarvoor VaultX er een kent. */
export interface IconPlan {
  apps: { slug: string; name: string; icon_url: string }[];
  without_icon: number;
  applied: boolean;
  errors: string[];
}

export interface DetectedPlugin {
  plugin_key: string;
  plugin_name: string;
  host: string;
  web_url: string;
  client_id: string;
  slug: string;
  registered: boolean;
}

export interface CheckResult {
  slug: string;
  status: "ok" | "let_op" | "fout";
  checks: {
    level: "ok" | "let_op" | "fout";
    message: string;
    code?: string;
    vars?: Record<string, string | number>;
  }[];
}

export interface SsoApp {
  application_id: string | null;
  organization_id: string | null;
  source: "catalogus" | "authentik";
  authentik_apps: LiveApp[];
  name: string;
  url: string | null;
  kind_label: string | null;
  hosts: string[];
  stale: boolean;
  cluster: string[];
  sso: boolean;
  method: {
    current: string;
    label: string;
    detail: string;
    target: string;
    status: string;
    double_login: string[];
    upgrade_pending: boolean;
  };
  authentik: {
    slug: string | null;
    source: "vaultx" | "handmatig" | null;
    vaultx_slug: string | null;
    url: string | null;
  };
  autofill: { cipher_id: string | null; present: boolean; set_at: string | null };
  breakglass: {
    username: string | null;
    cipher_id: string | null;
    present: boolean;
    tested_at: string | null;
  };
  sso_plugins: { id: string; name: string; plugin_key: string; status: string; version: string | null }[];
  notes: string | null;
}

export interface SsoBeheer {
  authentik_url: string | null;
  authentik_live: boolean;
  authentik_error: string | null;
  authentik_warnings: string[];
  authentik_counts: Record<string, number> | null;
  detected_plugins: DetectedPlugin[];
  counts: { sso: number; lokaal: number; autofill: number; zonder_autofill: number; zonder_noodlogin: number };
  items: SsoApp[];
}

/**
 * Welke kluisitems je als autofill-account of noodlogin kunt kiezen: persoonlijke login-items (niet
 * in de prullenbak), en welke daarvan al op een host van de app passen.
 */
export function autofillOptions(
  items: ItemView[],
  appOrigins: (string | null)[],
): { personal: ItemView[]; suggested: Set<string> } {
  const origins = new Set(appOrigins.filter((o): o is string => o !== null));
  const personal = items.filter((i) => i.type === 1 && !i.deletedDate && !i.organizationId && !i.broken);
  const suggested = new Set(
    personal
      .filter((i) =>
        i.login.uris.some((u) => {
          const k = originKey(u.uri);
          return k !== null && origins.has(k);
        }),
      )
      .map((i) => i.id),
  );
  return { personal, suggested };
}

/** Slechtste uitkomst van de controles van alle Authentik-apps van een rij (null = niet gecontroleerd). */
export function worstStatus(slugs: string[], results: Map<string, CheckResult>): CheckResult["status"] | null {
  const found = slugs.map((s) => results.get(s)).filter((r): r is CheckResult => r !== undefined);
  if (!found.length) return null;
  if (found.some((r) => r.status === "fout")) return "fout";
  if (found.some((r) => r.status === "let_op")) return "let_op";
  return "ok";
}

/** Tekstvak met één regel per waarde -> lijst (lege regels weg). */
export function lines(text: string): string[] {
  return text
    .split(/[\n,]/)
    .map((l) => l.trim())
    .filter(Boolean);
}

export type Translate = (key: string, vars?: Vars) => string;

/** De vertaling, of `fallback` als de sleutel niet bestaat (bv. een waarde die de webinterface niet kent). */
export function orElse(t: Translate, key: string, fallback: string, vars?: Vars): string {
  const text = t(key, vars);
  return text === key ? fallback : text;
}

/** De Nederlandse methodenamen van de server die een vertaling hebben (OIDC, SAML, LDAP en forward-auth niet). */
const METHOD_CODES: Record<string, string> = { lokaal: "local", "lokaal laten": "keep_local", "geen provider": "none" };

/** Een SSO-methode zoals de server ze toont (ook samengesteld, bv. "OIDC + forward-auth"), in de taal van de gebruiker. */
export function methodText(t: Translate, label: string): string {
  return label
    .split(" + ")
    .map((part) => (METHOD_CODES[part] ? t(`sso.methods.${METHOD_CODES[part]}`) : part))
    .join(" + ");
}

/** Een methode als code (bv. het doel "forward_auth") in de taal van de gebruiker. */
export function methodName(t: Translate, code: string): string {
  return orElse(t, `sso.methods.${code}`, code);
}

/** Een controle in de taal van de gebruiker (webcheck 13/12); zonder code de Nederlandse tekst. */
export function checkText(t: Translate, c: CheckResult["checks"][number]): string {
  if (!c.code) return c.message;
  const vars: Vars = { ...(c.vars ?? {}) };
  if (vars.why === "ongeldig adres") vars.why = t("sso.checks.invalidUrl");
  return orElse(t, `sso.checks.${c.code}`, c.message, vars);
}
