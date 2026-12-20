// Dunne fetch-wrapper. Cookies zijn first-party (zelfde origin via nginx/Vite-proxy);
// elke wijzigende request stuurt de CSRF-header mee die de backend verplicht. Een foutmelding van de server
// (Nederlands) komt in de taal van de gebruiker als er een sjabloon voor is (i18n/server.ts).

import { locale, t } from "../i18n/core";
import { serverText } from "../i18n/server";

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
  ) {
    super(message);
  }
}

const TEST_TIMEOUT_MS = 15_000;

// Sleutelgeneratie van de kluis die dit tabblad ontgrendelde (backlog 203). Na een sleutelrotatie
// weigeren notities en configs een opslag met een oudere generatie (409 key_rotated), zodat een
// tabblad dat nog de vorige sleutel heeft niets onleesbaars wegschrijft. null = niet meesturen.
let keyGeneration: number | null = null;

export function setKeyGeneration(generation: number | null): void {
  keyGeneration = generation;
}

export function currentKeyGeneration(): number | null {
  return keyGeneration;
}

/** Headers voor een wijzigende request: de CSRF-header en, na ontgrendelen, de sleutelgeneratie. */
export function mutationHeaders(): Record<string, string> {
  const headers: Record<string, string> = { "X-VaultX-CSRF": "1", "X-VaultX-Locale": locale() };
  if (keyGeneration !== null) headers["X-VaultX-Key-Generation"] = String(keyGeneration);
  return headers;
}

type Query = Record<string, string | number | boolean | null | undefined>;

function withQuery(path: string, query?: Query): string {
  if (!query) return path;
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query)) {
    if (v !== undefined && v !== null && v !== "") params.set(k, String(v));
  }
  const qs = params.toString();
  return qs ? `${path}?${qs}` : path;
}

async function request<T>(method: string, path: string, body?: unknown, query?: Query): Promise<T> {
  // The server answers (errors, generated texts) in the language shown here.
  const headers: Record<string, string> = {
    Accept: "application/json",
    "X-VaultX-Locale": locale(),
    ...(method !== "GET" ? mutationHeaders() : {}),
  };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  // Testknoppen ("Verbinding testen") laden nooit eindeloos: de server geeft na 10 s op, de
  // browser na 15 s (bv. als een proxy ertussen blijft hangen).
  const testCall = method === "POST" && /\/test$/.test(path);
  const controller = testCall ? new AbortController() : null;
  const timer = controller ? setTimeout(() => controller.abort(), TEST_TIMEOUT_MS) : null;
  let res: Response;
  try {
    res = await fetch(withQuery(path, query), {
      method,
      headers,
      credentials: "same-origin",
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: controller?.signal,
    });
  } catch (err) {
    if (controller?.signal.aborted)
      throw new ApiError(0, "timeout", t("common.timeout", { seconds: TEST_TIMEOUT_MS / 1000 }));
    throw err;
  } finally {
    if (timer) clearTimeout(timer);
  }
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail =
      typeof data.detail === "string"
        ? data.detail
        : Array.isArray(data.detail) && data.detail[0]?.msg
          ? t("common.invalidInput", { field: data.detail[0].loc?.slice(-1)[0] ?? t("common.field"), message: data.detail[0].msg })
          : res.statusText;
    throw new ApiError(res.status, data.error ?? "error", serverText(detail));
  }
  return data as T;
}

export const api = {
  get: <T>(path: string, query?: Query) => request<T>("GET", path, undefined, query),
  post: <T>(path: string, body?: unknown) => request<T>("POST", path, body ?? {}),
  patch: <T>(path: string, body: unknown) => request<T>("PATCH", path, body),
  put: <T>(path: string, body: unknown) => request<T>("PUT", path, body),
  delete: (path: string) => request<void>("DELETE", path),
};

const LOCAL_KEY = "vaultx.lokaal";

/** ?lokaal=1 in de adresbalk: onthouden voor dit tabblad, zodat ook een latere loginpagina
 *  (sessie verlopen, uitgelogd) nooit naar Authentik doorstuurt. */
export function rememberLocal(): void {
  try {
    if (new URLSearchParams(window.location.search).has("lokaal")) sessionStorage.setItem(LOCAL_KEY, "1");
  } catch {
    /* geen sessionStorage: dan enkel de parameter zelf */
  }
}

/** Een IP-adres in de adresbalk (bv. https://192.168.1.160), behalve loopback. De browser weet
 *  dit zeker, ook als een proxy ervoor de Host-header naar de domeinnaam herschrijft. */
export function onIpAddress(host = window.location.hostname): boolean {
  if (host.startsWith("[")) return host !== "[::1]";
  return /^\d{1,3}(\.\d{1,3}){3}$/.test(host) && !host.startsWith("127.");
}

/** Lokaal inloggen, nooit doorsturen: ?lokaal=1 nu of eerder in dit tabblad, of een IP-adres. */
export function isLocal(): boolean {
  if (new URLSearchParams(window.location.search).has("lokaal") || onIpAddress()) return true;
  try {
    return sessionStorage.getItem(LOCAL_KEY) === "1";
  } catch {
    return false;
  }
}

/** Loginpagina (wachtwoord of Authentik), daarna terug naar `next`. Lokaal blijft lokaal. */
export function loginUrl(next = window.location.pathname + window.location.search + window.location.hash): string {
  return `/login?${isLocal() ? "lokaal=1&" : ""}next=${encodeURIComponent(next)}`;
}

export async function logout(): Promise<void> {
  const res = await api.post<{ redirect_url: string }>("/auth/logout");
  window.location.assign(res.redirect_url);
}
