// Wachtwoord roteren via de API van de app (idee 3, 30/11). De volgorde beschermt tegen
// buitensluiten: eerst testen of aanmelden lukt, dan het nieuwe wachtwoord in de kluis bewaren (het
// oude gaat naar de geschiedenis), dan pas in de app zetten. Lukt dat niet, dan gaat het kluisitem
// terug naar het oude wachtwoord.

import type { ItemView } from "./items";

export type RotateKind = "npm" | "proxmox" | "opnsense";
export const ROTATE_KINDS: Record<RotateKind, string> = {
  npm: "Nginx Proxy Manager",
  proxmox: "Proxmox VE / PBS",
  opnsense: "OPNsense",
};

export function field(item: ItemView, name: string): string {
  return item.fields.find((f) => f.name === name)?.value.trim() ?? "";
}

export function guessKind(item: ItemView): RotateKind | null {
  const set = field(item, "vx:rotate") as RotateKind;
  if (set in ROTATE_KINDS) return set;
  const hay = `${item.name} ${item.login.uris.map((u) => u.uri).join(" ")}`.toLowerCase();
  if (/opnsense/.test(hay)) return "opnsense";
  if (/proxmox|pve|pbs|:8006|:8007/.test(hay)) return "proxmox";
  if (/nginx proxy manager|\bnpm\b|:81\b/.test(hay)) return "npm";
  return null;
}

export interface RotateOut {
  ok: boolean;
  changed: boolean;
  verified: boolean;
  steps: string[];
  message: string;
}

export function rotateBody(item: ItemView, kind: RotateKind, url: string, next?: string) {
  return {
    kind,
    url,
    username: item.login.username,
    current: item.login.password,
    new: next ?? null,
    api_key: field(item, "vx:opnsense-key") || null,
    api_secret: field(item, "vx:opnsense-secret") || null,
    verify_tls: field(item, "vx:tls").toLowerCase() !== "skip",
  };
}

/** Het item met het nieuwe wachtwoord en vx:rotate, zodat de volgende keer de soort al gekend is. */
export function withNewPassword(item: ItemView, next: string, kind: RotateKind): ItemView {
  const fields = item.fields.filter((f) => f.name !== "vx:rotate");
  fields.push({ name: "vx:rotate", value: kind, type: 0, linkedId: null });
  return { ...item, fields, login: { ...item.login, password: next, passwordRevisionDate: new Date().toISOString() } };
}
