// Crashrapporten uit de browser (plugin crashrapporten, docs/crashrapporten.md): een fout die de
// webinterface niet opving (window error, unhandledrejection, of een fout bij het tekenen van React)
// gaat naar POST /api/v1/crash-reports/client. Enkel als de plugin aan staat en je aangemeld bent,
// hoogstens MAX_PER_PAGE per geladen pagina en elke fout één keer. Zonder querystring of fragment;
// de server haalt daarna nog weg wat op een e-mailadres, token of sleutel lijkt.

export const MAX_PER_PAGE = 10;

export interface ClientCrash {
  kind: string;
  message: string;
  stack: string;
  path: string;
}

let enabled = false;
let installed = false;
let sent = 0;
const seen = new Set<string>();

/** Aan of uit (Layout zet dit volgens de plugin, enkel als iemand aangemeld is). */
export function setCrashReporting(on: boolean): void {
  enabled = on;
}

/** Een fout omzetten naar wat naar de server gaat. */
export function describe(err: unknown, kind = "error"): ClientCrash {
  const path = typeof location !== "undefined" ? location.pathname : "";
  if (err instanceof Error) {
    return { kind: err.name && err.name !== "Error" ? err.name : kind, message: err.message, stack: err.stack ?? "", path };
  }
  let message: string;
  try {
    message = typeof err === "string" ? err : JSON.stringify(err) ?? String(err);
  } catch {
    message = String(err);
  }
  return { kind, message: message.slice(0, 4000), stack: "", path };
}

/** Of deze fout nog niet gemeld werd (bron, bericht en eerste regel van de stack). */
export function firstTime(c: ClientCrash): boolean {
  const key = `${c.kind}\n${c.message}\n${c.stack.split("\n").slice(0, 2).join("\n")}`;
  if (seen.has(key)) return false;
  seen.add(key);
  return true;
}

/** Fouten van een browserextensie of van een ander domein (zonder details) zijn niet van VaultX. */
export function foreign(c: ClientCrash): boolean {
  if (/\b(chrome|moz|safari(-web)?)-extension:\/\//.test(c.stack)) return true;
  return c.message === "Script error." && !c.stack;
}

export function reportCrash(err: unknown, kind = "error"): void {
  if (!enabled || sent >= MAX_PER_PAGE) return;
  const c = describe(err, kind);
  if (foreign(c) || !firstTime(c)) return;
  sent++;
  try {
    void fetch("/api/v1/crash-reports/client", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", "X-VaultX-CSRF": "1" },
      body: JSON.stringify({ ...c, message: c.message.slice(0, 4000), stack: c.stack.slice(0, 20000) }),
      keepalive: true,
    }).catch(() => {});
  } catch {
    /* melden mag nooit zelf een fout geven */
  }
}

/** Eén keer bij het starten: luistert naar fouten die niemand opving. */
export function installCrashReporter(): void {
  if (installed || typeof window === "undefined") return;
  installed = true;
  window.addEventListener("error", (e) => reportCrash(e.error ?? e.message, "error"));
  window.addEventListener("unhandledrejection", (e) => reportCrash(e.reason, "unhandledrejection"));
}

/** Enkel voor tests. */
export function resetCrashReporter(): void {
  sent = 0;
  seen.clear();
  enabled = false;
}
