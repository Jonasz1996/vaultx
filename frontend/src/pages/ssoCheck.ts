// SSO > Overzicht: "werkt de SSO?" in stukken (webcheck 13/12). Eén aanroep voor alle apps (bij Jonas 95)
// liep tegen een fout of de time-out van een proxy, en dan bleef de kolom "Werkt" eeuwig op
// "controleren…" staan. Nu vraagt de pagina telkens een tiental apps (twee aanroepen tegelijk), vult ze
// de uitkomsten in zodra ze binnenkomen, en krijgt een app waarvan de controle niet lukte "controle
// mislukt" met de reden, in plaats van te blijven wachten.
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "../api/client";
import { t } from "../i18n";
import type { CheckResult } from "./ssoBeheerModel";

export const CHECK_BATCH = 10;
export const CHECK_PARALLEL = 2;
/** De server breekt elke app na 15 s af; dit vangt enkel een proxy op die blijft hangen. */
export const CHECK_TIMEOUT_MS = 60_000;

export interface CheckResponse {
  error: string | null;
  results: CheckResult[];
}

export interface CheckState {
  results: Map<string, CheckResult>;
  /** slug -> waarom de controle van die app niet lukte */
  failed: Map<string, string>;
  pending: Set<string>;
  /** Fout voor de hele controle (bv. Authentik niet te lezen). */
  error: string | null;
  /** Hoeveel controles nu lopen (alles, of één app opnieuw na een wijziging). */
  active: number;
}

export const EMPTY_CHECK: CheckState = {
  results: new Map(),
  failed: new Map(),
  pending: new Set(),
  error: null,
  active: 0,
};

export function chunk<T>(list: T[], size: number): T[][] {
  const out: T[][] = [];
  for (let i = 0; i < list.length; i += size) out.push(list.slice(i, i + size));
  return out;
}

/** De reden in mensentaal: "HTTP 500: Internal Server Error", "geen antwoord binnen 60 s", ... */
export function reason(err: unknown): string {
  if (err instanceof ApiError) return err.message ? `HTTP ${err.status}: ${err.message}` : `HTTP ${err.status}`;
  if (err instanceof TypeError) return t("sso.check.network");
  return err instanceof Error && err.message ? err.message : String(err);
}

function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(t("sso.check.timeout", { seconds: ms / 1000 }))), ms);
    promise.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (err: unknown) => {
        clearTimeout(timer);
        reject(err);
      },
    );
  });
}

export interface CheckEvents {
  results: (results: CheckResult[]) => void;
  failed: (slugs: string[], why: string) => void;
  error: (message: string) => void;
}

/**
 * Alle slugs controleren in stukken van `size`, `parallel` stukken tegelijk. Een stuk dat mislukt,
 * markeert enkel die apps; een fout voor de hele controle (Authentik niet te lezen) stopt de rest.
 */
export async function runChecks(
  slugs: string[],
  post: (batch: string[]) => Promise<CheckResponse>,
  on: CheckEvents,
  cancelled: () => boolean = () => false,
  { size = CHECK_BATCH, parallel = CHECK_PARALLEL, timeoutMs = CHECK_TIMEOUT_MS } = {},
): Promise<void> {
  const queue = chunk(slugs, size);
  let stopped = false;
  const worker = async () => {
    for (let batch = queue.shift(); batch && !stopped && !cancelled(); batch = queue.shift()) {
      try {
        const res = await withTimeout(post(batch), timeoutMs);
        if (cancelled()) return;
        if (res.error) {
          stopped = true;
          on.error(res.error);
          on.failed([...batch, ...queue.splice(0).flat()], res.error);
          return;
        }
        on.results(res.results);
        const got = new Set(res.results.map((r) => r.slug));
        const missing = batch.filter((s) => !got.has(s));
        if (missing.length) on.failed(missing, t("sso.check.missing"));
      } catch (err) {
        if (cancelled()) return;
        on.failed(batch, reason(err));
      }
    }
  };
  await Promise.all(Array.from({ length: Math.min(parallel, queue.length) }, worker));
}

/** Deze apps (opnieuw) laten controleren: hun vorige uitkomst gaat weg. */
export function withPending(state: CheckState, slugs: string[]): CheckState {
  const results = new Map(state.results);
  const failed = new Map(state.failed);
  const pending = new Set(state.pending);
  for (const slug of slugs) {
    results.delete(slug);
    failed.delete(slug);
    pending.add(slug);
  }
  return { ...state, results, failed, pending, error: null };
}

export function withResults(state: CheckState, results: CheckResult[]): CheckState {
  const done = new Map(state.results);
  const failed = new Map(state.failed);
  const pending = new Set(state.pending);
  for (const r of results) {
    done.set(r.slug, r);
    failed.delete(r.slug);
    pending.delete(r.slug);
  }
  return { ...state, results: done, failed, pending };
}

export function withFailed(state: CheckState, slugs: string[], why: string): CheckState {
  const failed = new Map(state.failed);
  const pending = new Set(state.pending);
  for (const slug of slugs) {
    if (!state.results.has(slug)) failed.set(slug, why);
    pending.delete(slug);
  }
  return { ...state, failed, pending };
}

/** Alle Authentik-apps van het overzicht, elk één keer. */
export function slugsOf(rows: { authentik_apps: { slug: string }[] }[]): string[] {
  return [...new Set(rows.flatMap((r) => r.authentik_apps.map((a) => a.slug)))];
}

const post = (batch: string[]) => api.post<CheckResponse>("/api/v1/sso-beheer/check", { slugs: batch });

export function useSsoCheck(slugs: string[], enabled: boolean) {
  const [run, setRun] = useState(0);
  const [state, setState] = useState<CheckState>(EMPTY_CHECK);
  // Een nieuwe ronde (of de pagina weg) maakt alle lopende controles van vroeger waardeloos.
  const generation = useRef(0);
  const key = enabled ? slugs.join("\n") : "";

  const start = useCallback((list: string[], gen: number) => {
    const stale = () => generation.current !== gen;
    const update = (f: (s: CheckState) => CheckState) => {
      if (!stale()) setState(f);
    };
    update((s) => ({ ...withPending(s, list), active: s.active + 1 }));
    void runChecks(
      list,
      post,
      {
        results: (results) => update((s) => withResults(s, results)),
        failed: (batch, why) => update((s) => withFailed(s, batch, why)),
        error: (message) => update((s) => ({ ...s, error: message })),
      },
      stale,
    ).finally(() => update((s) => ({ ...s, active: s.active - 1 })));
  }, []);

  useEffect(() => {
    const gen = ++generation.current;
    setState(EMPTY_CHECK);
    if (key) start(key.split("\n"), gen);
    return () => {
      generation.current += 1;
    };
  }, [key, run, start]);

  const total = key ? key.split("\n").length : 0;
  return {
    ...state,
    running: state.active > 0,
    total,
    done: Math.max(0, total - state.pending.size),
    /** Alles opnieuw (knop "Opnieuw controleren"). */
    restart: () => setRun((n) => n + 1),
    /** Enkel deze apps opnieuw, bv. na een wijziging in Authentik via VaultX. */
    recheck: (only: string[]) => {
      if (key) start(only, generation.current);
    },
  };
}

export type SsoCheck = ReturnType<typeof useSsoCheck>;
