/**
 * Een kluisitem delen via een (eenmalige) link (backlog 119): de gekozen velden worden één tekst
 * voor een Send. Eerst "Label: waarde"-regels (de publieke pagina geeft elk een kopieerknop, zie
 * parseSharedText), daarna wat over meerdere regels gaat (notities, sleutels) als eigen blok.
 */
import { t } from "../i18n";
import { IDENTITY_KEYS, IDENTITY_LABELS, type ItemView } from "./items";

export interface SharePart {
  id: string;
  label: string;
  value: string;
  /** Wachtwoord, code, sleutel: in de webkluis gemaskeerd tonen. */
  secret: boolean;
  /** Standaard aangevinkt. */
  preselect: boolean;
}

/** Zo veel tekens past ruim in een Send (de server neemt tot 20 000 tekens versleuteld). */
export const SHARE_MAX_CHARS = 10_000;

// Gevoelige identiteitsnummers: enkel als je ze zelf aanvinkt.
const ID_NUMBERS = new Set(["ssn", "passportNumber", "licenseNumber"]);

/** Een label zonder ":" (dat scheidt label en waarde op de publieke pagina). */
function cleanLabel(label: string): string {
  return label.replace(/:/g, " ").replace(/\s+/g, " ").trim().slice(0, 60) || t("sharing.shareParts.field");
}

/** Alle velden van het item die je kan delen, in de volgorde van de webkluis. */
export function shareParts(item: ItemView): SharePart[] {
  const out: SharePart[] = [];
  const add = (id: string, label: string, value: string, secret = false, preselect = true) => {
    if (value.trim()) out.push({ id, label: cleanLabel(label), value, secret, preselect });
  };
  if (item.type === 1) {
    add("username", t("sharing.shareParts.username"), item.login.username);
    if (item.viewPassword) add("password", t("sharing.shareParts.password"), item.login.password, true);
    item.login.uris.forEach((u, n) => add(`uri-${n}`, n === 0 ? t("sharing.shareParts.website") : t("sharing.shareParts.websiteN", { n: n + 1 }), u.uri));
    // Het TOTP-geheim geeft blijvend de tweede stap: enkel als je het bewust aanvinkt.
    if (item.viewPassword) add("totp", t("sharing.shareParts.totp"), item.login.totp, true, false);
  }
  if (item.type === 3) {
    add("cardholder", t("sharing.shareParts.cardholder"), item.card.cardholderName);
    add("brand", t("sharing.shareParts.brand"), item.card.brand);
    add("number", t("sharing.shareParts.number"), item.card.number, true);
    const month = item.card.expMonth ? item.card.expMonth.padStart(2, "0") : "";
    add("exp", t("sharing.shareParts.expiry"), [month, item.card.expYear].filter(Boolean).join(" / "));
    add("code", t("sharing.shareParts.code"), item.card.code, true);
  }
  if (item.type === 4) {
    for (const key of IDENTITY_KEYS) add(key, IDENTITY_LABELS[key], item.identity[key], false, !ID_NUMBERS.has(key));
  }
  if (item.type === 5) {
    add("fingerprint", t("sharing.shareParts.fingerprint"), item.sshKey.keyFingerprint);
    add("publicKey", t("sharing.shareParts.publicKey"), item.sshKey.publicKey);
    add("privateKey", t("sharing.shareParts.privateKey"), item.sshKey.privateKey, true, false);
  }
  item.fields.forEach((f, n) => {
    // Gekoppelde velden hebben geen eigen waarde; vx:-velden zijn instellingen van VaultX zelf.
    if (f.type === 3 || f.name.toLowerCase().startsWith("vx:")) return;
    if (f.type === 1 && !item.viewPassword) return;
    const value = f.type === 2 ? (f.value === "true" ? t("sharing.shareParts.yes") : t("sharing.shareParts.no")) : f.value;
    add(`field-${n}`, f.name || t("sharing.shareParts.fieldN", { n: n + 1 }), value, f.type === 1, false);
  });
  add("notes", t("sharing.shareParts.notes"), item.notes, false, item.type === 2);
  return out;
}

/** De tekst voor de Send: eerst de velden op één regel, daarna elk blok over meerdere regels. */
export function shareText(parts: SharePart[], picked: ReadonlySet<string>): string {
  const chosen = parts.filter((p) => picked.has(p.id));
  const lines = chosen.filter((p) => !p.value.includes("\n")).map((p) => `${p.label}: ${p.value.trim()}`);
  const blocks = chosen.filter((p) => p.value.includes("\n")).map((p) => `${p.label}:\n${p.value.trim()}`);
  if (lines.length === 0) return blocks.join("\n\n");
  return [lines.join("\n"), ...blocks].join("\n\n");
}

/** Hoe het in de webkluis getoond wordt vóór het delen: geheimen gemaskeerd. */
export function sharePreview(part: SharePart): string {
  if (part.secret) return "•".repeat(Math.min(12, Math.max(6, part.value.length)));
  const first = part.value.split("\n")[0];
  return part.value.includes("\n") ? `${first.slice(0, 60)} …` : part.value.slice(0, 80);
}
