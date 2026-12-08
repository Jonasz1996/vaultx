// NPM beheren > Beveiliging (backlog 199): welke beveiligingsinstellingen van NPM een proxy host mist
// en wat VaultX dan aanzet. De backend zegt per host wat ontbreekt (npm_detect.hardening).

export type Setting = "ssl_forced" | "http2_support" | "hsts_enabled" | "block_exploits";

export interface HardeningInfo {
  missing: Setting[];
  skip: boolean;
  no_cert: boolean;
  /** Authentik forward auth op de host: zonder afgedwongen TLS breekt Block Common Exploits de aanmelding. */
  forward_auth?: boolean;
}

export const SETTINGS: { key: Setting; label: string; why: string; byDefault: boolean }[] = [
  {
    key: "ssl_forced",
    label: "TLS afdwingen",
    why: "NPM stuurt http door naar https, zodat niets onversleuteld over het net gaat.",
    byDefault: true,
  },
  {
    key: "http2_support",
    label: "HTTP/2",
    why: "Sneller over https. Aan de app verandert niets.",
    byDefault: true,
  },
  {
    key: "hsts_enabled",
    label: "HSTS",
    why:
      "De browser gebruikt daarna lange tijd enkel nog https voor deze naam, ook als je HSTS later weer uitzet. " +
      "Open je de app thuis ook via http met dezelfde naam, laat het dan uit. Daarom staat het niet vooraf aangevinkt.",
    byDefault: false,
  },
  {
    key: "block_exploits",
    label: "Block Common Exploits",
    why: "NPM weigert bekende aanvalspatronen in de URL (SQL-injectie, bestandspaden).",
    byDefault: true,
  },
];

export interface HostRow {
  id: number;
  label: string;
  enabled?: boolean;
  hardening?: HardeningInfo;
}

export interface Candidate {
  id: number;
  label: string;
  missing: Setting[];
  noCert: boolean;
  /** Authentik forward auth over http: Block Common Exploits zou de aanmelding breken. */
  loginRisk: boolean;
}

/** De actieve hosts die iets missen, de hosts die bewust zo staan, en hoeveel er uit staan. */
export function candidates(rows: HostRow[]): { open: Candidate[]; skipped: string[]; disabled: number } {
  const open: Candidate[] = [];
  const skipped: string[] = [];
  let disabled = 0;
  for (const r of rows) {
    const h = r.hardening;
    if (!h || h.missing.length === 0) continue;
    if (r.enabled === false) {
      disabled += 1;
    } else if (h.skip) {
      skipped.push(r.label);
    } else {
      open.push({
        id: r.id,
        label: r.label,
        missing: [...h.missing],
        noCert: h.no_cert,
        loginRisk: Boolean(h.forward_auth) && h.no_cert,
      });
    }
  }
  return { open, skipped, disabled };
}

/** Vooraf aangevinkt: alles wat ontbreekt, behalve HSTS, en behalve Block Common Exploits op een host met
 * Authentik forward auth die enkel over http kan (NPM weigert dan de aanmeldredirect ?rd=http://…). */
export function initialChoice(c: Candidate): Setting[] {
  return SETTINGS.filter(
    (s) => s.byDefault && c.missing.includes(s.key) && !(s.key === "block_exploits" && c.loginRisk),
  ).map((s) => s.key);
}

export function toggle(choice: Setting[], key: Setting): Setting[] {
  return choice.includes(key) ? choice.filter((k) => k !== key) : SETTINGS.map((s) => s.key).filter((k) => k === key || choice.includes(k));
}

/** De data voor een gewone update van de host: enkel de gekozen vlaggen, allemaal aan. */
export function updateBody(npmId: number, choice: Setting[]) {
  return {
    action: "update" as const,
    npm_id: npmId,
    data: Object.fromEntries(choice.map((k) => [k, true])) as Partial<Record<Setting, true>>,
    confirm_removals: false,
  };
}

export const settingLabel = (key: string) => SETTINGS.find((s) => s.key === key)?.label ?? key;
