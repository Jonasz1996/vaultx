// Waar kan tweestapsverificatie aan? (backlog 225, plugin tweestap-mogelijk). Zoals Inactive two-step
// login van Bitwarden: logins zonder TOTP-sleutel bij een site die tweestapsverificatie met een
// authenticator-app aanbiedt. De lijst van 2FA Directory komt van VaultX; de vergelijking gebeurt hier, in
// de browser: VaultX ziet niet welke sites in je kluis staan.

import type { ItemView } from "./items";
import { uriHost } from "./quickOpen";

export interface TwofaDirectory {
  source: string;
  fetched_at: string | null;
  attempted_at: string | null;
  error: string | null;
  count: number;
  /** Domein -> handleiding van die site (https) of "". */
  sites: Record<string, string>;
  attribution: string;
  /** Enkel na Nu ophalen: opgehaald of mislukt. */
  outcome?: string | null;
}

export const TWOFA_KEY = ["webvault", "tweestap"];

export interface TwofaMatch {
  /** Het domein uit de lijst (bv. example.com voor login.example.com). */
  domain: string;
  /** Handleiding van die site, of "". */
  docs: string;
}

/** Het domein uit de lijst voor deze host: de host zelf of een hoger domein (login.example.com -> example.com). */
export function siteFor(host: string, sites: Record<string, string>): string | null {
  let h = host.toLowerCase().replace(/\.$/, "");
  // IP-adressen en namen zonder punt (thuisnetwerk) staan nooit in de lijst.
  if (!h.includes(".") || h.includes(":") || /^[\d.]+$/.test(h)) return null;
  while (h.includes(".")) {
    if (Object.hasOwn(sites, h)) return h;
    h = h.slice(h.indexOf(".") + 1);
  }
  return null;
}

/** Enkel een https-link (de server laat ook niets anders door). */
export function safeDocs(url: string | undefined): string {
  if (!url) return "";
  try {
    const u = new URL(url);
    return u.protocol === "https:" ? u.href : "";
  } catch {
    return "";
  }
}

/** Logins zonder TOTP-sleutel waarvan een adres bij een site uit de lijst hoort (item-id -> site). */
export function twofaCandidates(items: ItemView[], sites: Record<string, string>): Map<string, TwofaMatch> {
  const out = new Map<string, TwofaMatch>();
  for (const i of items) {
    if (i.deletedDate || i.type !== 1 || i.login.totp?.trim()) continue;
    for (const u of i.login.uris) {
      const domain = siteFor(uriHost(u.uri), sites);
      if (domain) {
        out.set(i.id, { domain, docs: safeDocs(sites[domain]) });
        break;
      }
    }
  }
  return out;
}
