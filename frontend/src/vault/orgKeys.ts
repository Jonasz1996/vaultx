// --- Gedeelde kluizen ------------------------------------------------------------------------
// De organisatiesleutels van dit tabblad (geopend in loadWebVault, weg bij vergrendelen). Items
// van een organisatie worden met die sleutel ont- en versleuteld in plaats van met de user key.
// Apart van items.ts (backlog 281): vergrendelen kan op elke pagina, en zo trekt dat de crypto van de
// kluis niet mee in de eerste download.
import type { UserKey } from "./crypto";

export const ORG_KEYS = new Map<string, UserKey>();

export function setOrgKeys(keys: Map<string, UserKey>): void {
  ORG_KEYS.clear();
  for (const [id, k] of keys) ORG_KEYS.set(id, k);
}

export function forgetOrgKeys(): void {
  ORG_KEYS.clear();
}
