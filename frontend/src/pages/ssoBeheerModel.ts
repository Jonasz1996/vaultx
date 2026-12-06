// Types en hulpfuncties van SSO-beheer (los van de pagina, zodat vitest ze kan testen).
import { originKey } from "../vault/appCoverage";
import type { ItemView } from "../vault/items";

export interface SsoApp {
  application_id: string;
  organization_id: string;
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
