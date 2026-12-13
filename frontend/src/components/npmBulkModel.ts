// Meerdere hosts tegelijk beschermen met Authentik (backlog 251). De browser doet de hosts een voor een,
// met hetzelfde voorbeeld en dezelfde wijziging als bij één host (GET en POST .../protection): elke host
// krijgt zijn eigen controle, zijn eigen terugzetten en zijn eigen regel in het journaal. Mislukt er een,
// dan zette de server enkel die host terug en gaat de rij verder met de volgende.
import type { DiscoveredHost, NpmChange, ProtectionPlan } from "../api/types";

/** Dezelfde voorwaarde als de knop "Beschermen met Authentik" bij één host. */
export function canProtect(h: DiscoveredHost): boolean {
  return !h.removed_at && !h.vaultx_managed && h.detected_auth !== "forward_auth";
}

/** Waar een host staat in de rij: voorbeeld, wijziging, uitkomst. */
export type HostRun = {
  busy?: boolean;
  plan?: ProtectionPlan;
  result?: NpmChange;
  error?: string;
  skipped?: boolean;
};

export const errorText = (e: unknown): string => (e instanceof Error ? e.message : String(e));

/** Klaar om te beschermen: een voorbeeld zonder blokkerend punt, en nog niets gedaan. */
export function isReady(run: HostRun | undefined): run is HostRun & { plan: ProtectionPlan } {
  return !!run?.plan?.can_apply && !run.busy && !run.result && !run.error && !run.skipped;
}

type Put = (id: string, run: HostRun) => void;

/**
 * Een voorbeeld per host, een voor een (NPM en Authentik krijgen geen tien aanvragen tegelijk). `alive`
 * wordt false als de keuze veranderde (andere toegang) of het venster dicht ging: dan stopt deze ronde
 * en schrijft ze niets meer weg.
 */
export async function previewEach(
  ids: readonly string[],
  preview: (id: string) => Promise<ProtectionPlan>,
  put: Put,
  alive: () => boolean,
): Promise<void> {
  for (const id of ids) {
    if (!alive()) return;
    put(id, { busy: true });
    let run: HostRun;
    try {
      run = { plan: await preview(id) };
    } catch (e) {
      run = { error: errorText(e) };
    }
    if (!alive()) return;
    put(id, run);
  }
}

/**
 * De hosts beschermen, een voor een, in de volgorde van de lijst. Een fout bij een host (ook een HTTP-fout)
 * stopt de rij niet. Vraagt `stopped()` om te stoppen, dan maakt de rij de host waarmee ze bezig is af en
 * slaat ze de rest over.
 */
export async function applyEach(
  items: readonly { id: string; plan: ProtectionPlan }[],
  apply: (id: string, plan: ProtectionPlan) => Promise<NpmChange>,
  put: Put,
  stopped: () => boolean,
): Promise<void> {
  for (const [i, { id, plan }] of items.entries()) {
    if (stopped()) {
      for (const rest of items.slice(i)) put(rest.id, { plan: rest.plan, skipped: true });
      return;
    }
    put(id, { plan, busy: true });
    try {
      put(id, { plan, result: await apply(id, plan) });
    } catch (e) {
      put(id, { plan, error: errorText(e) });
    }
  }
}

export type Tally = { applied: number; rolledBack: number; manual: number; refused: number; failed: number; skipped: number };

/**
 * De uitkomst van de rij, per soort: beschermd, teruggezet (controle faalde, vorige config terug), handwerk
 * nodig (terugzetten lukte niet of onderbroken), geweigerd (niets gewijzigd), een fout zonder antwoord van
 * de wijziging (kijk het journaal na) en overgeslagen.
 */
export function tally(runs: readonly (HostRun | undefined)[]): Tally {
  const t: Tally = { applied: 0, rolledBack: 0, manual: 0, refused: 0, failed: 0, skipped: 0 };
  for (const run of runs) {
    if (!run) continue;
    if (run.skipped) t.skipped++;
    else if (run.result?.status === "applied") t.applied++;
    else if (run.result?.status === "rolled_back") t.rolledBack++;
    else if (run.result?.status === "refused") t.refused++;
    else if (run.result) t.manual++;
    else if (run.error && run.plan) t.failed++;
  }
  return t;
}
