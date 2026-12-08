// Verificatiecodes in de lijst van de webkluis (backlog 188, plugin `verificatiecodes`), zoals het
// tabblad *Verificatiecodes* in de Bitwarden-app op gsm. Eén timer voor alle rijen; een code wordt
// enkel opnieuw berekend als het tijdvak van dat item verandert.
import { useEffect, useMemo, useRef, useState } from "react";
import { parseTotp, totpCode, type TotpParams } from "./generate";

export interface CodeSource {
  id: string;
  secret: string;
}

export interface LiveCode {
  /** null zolang de eerste berekening loopt. */
  code: string | null;
  /** Seconden tot de volgende code. */
  left: number;
}

/** Het tijdvak van een code op `now`: de teller en de seconden die nog resten. */
export function codeWindow(p: Pick<TotpParams, "period">, now: number): { counter: number; left: number } {
  const seconds = Math.floor(now / 1000);
  return { counter: Math.floor(seconds / p.period), left: p.period - (seconds % p.period) };
}

/** Leesbaar in twee helften: "123 456", "1234 5678"; andere lengtes (Steam) blijven zoals ze zijn. */
export function prettyCode(code: string): string {
  if (code.length === 6 || code.length === 8) return `${code.slice(0, code.length / 2)} ${code.slice(code.length / 2)}`;
  return code;
}

/** Lopende codes voor `sources`, per id. Niet `active`: geen timer en een lege map. */
export function useLiveCodes(sources: CodeSource[], active: boolean): Map<string, LiveCode> {
  const parsed = useMemo(
    () => sources.flatMap((s) => {
      const p = parseTotp(s.secret);
      return p ? [{ id: s.id, key: s.secret, p }] : [];
    }),
    [sources],
  );
  const [now, setNow] = useState(() => Date.now());
  const cache = useRef(new Map<string, string>());
  const [, setVersion] = useState(0);

  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [active]);

  useEffect(() => {
    if (!active) return;
    let alive = true;
    void (async () => {
      const next = new Map<string, string>();
      let changed = false;
      for (const { id, key, p } of parsed) {
        const slot = `${id}:${codeWindow(p, now).counter}:${key}`;
        let code = cache.current.get(slot);
        if (code === undefined) {
          code = await totpCode(p, now);
          if (!alive) return;
          changed = true;
        }
        next.set(slot, code);
      }
      // Enkel de codes van nu houden: oude tijdvakken en verdwenen items vallen weg.
      if (changed || next.size !== cache.current.size) {
        cache.current = next;
        setVersion((v) => v + 1);
      }
    })();
    return () => {
      alive = false;
    };
  }, [parsed, now, active]);

  const out = new Map<string, LiveCode>();
  if (!active) return out;
  for (const { id, key, p } of parsed) {
    const { counter, left } = codeWindow(p, now);
    out.set(id, { code: cache.current.get(`${id}:${counter}:${key}`) ?? null, left });
  }
  return out;
}
