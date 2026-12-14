import { described, labels, locale, t } from "./i18n";

// Datums en vaste labels in de taal van de gebruiker (webcheck 13/12): Nederlands zoals in België
// (13 dec. 2026), Engels zoals de browser het voor die taal doet.
const formatters = new Map<string, { dtf: Intl.DateTimeFormat; rtf: Intl.RelativeTimeFormat }>();

function formatter(): { dtf: Intl.DateTimeFormat; rtf: Intl.RelativeTimeFormat } {
  const code = locale();
  let f = formatters.get(code);
  if (!f) {
    f = {
      dtf: new Intl.DateTimeFormat(code === "nl" ? "nl-BE" : code, { dateStyle: "medium", timeStyle: "short" }),
      rtf: new Intl.RelativeTimeFormat(code, { numeric: "auto" }),
    };
    formatters.set(code, f);
  }
  return f;
}

export function formatDate(value: string | null | undefined): string {
  return value ? formatter().dtf.format(new Date(value)) : "—";
}

export function relative(value: string | null | undefined): string {
  if (!value) return t("format.never");
  const { rtf } = formatter();
  const diff = (new Date(value).getTime() - Date.now()) / 1000;
  const abs = Math.abs(diff);
  if (abs < 60) return rtf.format(Math.round(diff), "second");
  if (abs < 3600) return rtf.format(Math.round(diff / 60), "minute");
  if (abs < 86400) return rtf.format(Math.round(diff / 3600), "hour");
  return rtf.format(Math.round(diff / 86400), "day");
}

const numbers = new Map<string, Intl.NumberFormat>();

/** Een getal met scheidingstekens in de taal van de gebruiker (600.000 / 600,000). */
export function formatNumber(n: number): string {
  const code = locale();
  let f = numbers.get(code);
  if (!f) numbers.set(code, (f = new Intl.NumberFormat(code === "nl" ? "nl-BE" : code)));
  return f.format(n);
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} kB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

export function userLabel(u: { display_name: string | null; email: string | null; username: string | null }) {
  return u.display_name || u.email || u.username || t("format.unknownUser");
}

export const roleLabels: Record<string, string> = labels("format.roles", ["owner", "admin", "member", "maintainer"]);

export const authLabels: Record<string, string> = labels("format.auth", ["forward_auth", "oidc", "saml", "header", "access_list", "app", "none", "unknown"]);

type Tone = "neutral" | "good" | "warn" | "bad" | "info";

export const statusInfo: Record<string, { label: string; tone: Tone; hint: string }> = described(
  "format.status",
  { protected: "good", restricted: "info", unprotected: "bad", unknown: "warn", offline: "bad", removed: "neutral" },
);

export const changeStatusInfo: Record<string, { label: string; tone: Tone; hint: string }> = described(
  "format.changeStatus",
  { running: "info", applied: "good", rolled_back: "warn", rollback_failed: "bad", refused: "neutral", interrupted: "bad" },
);

export const actionLabels: Record<string, string> = labels("format.actions", ["protect", "unprotect", "publish", "unpublish", "create", "update", "delete", "enable", "disable", "renew", "upload"]);
