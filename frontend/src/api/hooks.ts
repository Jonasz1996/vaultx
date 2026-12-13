import { useQuery } from "@tanstack/react-query";
import { api } from "./client";
import type { Me } from "./types";

export function useMe() {
  return useQuery({ queryKey: ["me"], queryFn: () => api.get<Me>("/api/v1/me"), retry: false });
}

/** Rol van de ingelogde gebruiker in een organisatie (instantiebeheerders mogen alles). */
export function canManageOrg(me: Me | undefined, orgId: string): boolean {
  if (!me) return false;
  if (me.is_admin) return true;
  return me.memberships.some(
    (m) => m.organization_id === orgId && m.team_id === null && (m.role === "owner" || m.role === "admin"),
  );
}

export function isOrgOwner(me: Me | undefined, orgId: string): boolean {
  if (!me) return false;
  if (me.is_admin) return true;
  return me.memberships.some((m) => m.organization_id === orgId && m.team_id === null && m.role === "owner");
}

export function canManageTeam(me: Me | undefined, orgId: string, teamId: string): boolean {
  return (
    canManageOrg(me, orgId) ||
    !!me?.memberships.some((m) => m.team_id === teamId && m.role === "maintainer")
  );
}

/** Welke plugins aan staan (Instellingen > Plugins). Zolang het antwoord er niet is: alles aan. */
export function usePlugins() {
  return useQuery({
    queryKey: ["plugins"],
    queryFn: () => api.get<{ enabled: string[] }>("/api/v1/plugins"),
    retry: false,
    staleTime: 60_000,
  });
}

/** Menu-pad naar plugin; een pad zonder plugin hoort bij de kern. */
export const PAGE_PLUGIN: Record<string, string | string[]> = {
  "/notes": "notities",
  "/configs": "configs-kluis",
  "/links": "links",
  "/catalog": "npm",
  "/npm": "npm",
  // Menu SSO: zichtbaar zolang één van zijn tabs aan staat.
  "/sso": ["sso-beheer", "sso-migratie", "sso-plugins"],
  "/toegang": "authentik",
  "/mijn-apps": "authentik",
  "/config-exports": "config-backup",
  "/browserextensies": "invuller",
  "/verloop": "verloopoverzicht",
  "/systeem": "systeemstatus",
  "/over": "over-updates",
};

export function pluginOn(enabled: string[] | undefined, key: string | string[] | undefined): boolean {
  if (Array.isArray(key)) return key.some((k) => pluginOn(enabled, k));
  return !key || !enabled || enabled.includes(key);
}

/**
 * Staat deze plugin aan? Pas "ja" als de lijst geladen is, zodat een uitgezette plugin geen
 * aanvraag naar zijn API doet (die antwoordt dan 404). Kan de lijst niet laden (oudere server),
 * dan geldt alles als aan.
 */
export function usePluginOn(key: string): boolean {
  const { data, isError } = usePlugins();
  if (isError) return true;
  return data !== undefined && pluginOn(data.enabled, key);
}
