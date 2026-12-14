// Kluisitems in het draadformaat van Bitwarden, ontsleuteld tot iets wat de webkluis kan tonen
// en bewerken, en weer versleuteld. Elk tekstveld is een EncString met de user key, of met de
// eigen sleutel van het item als de client die gezet heeft ("key", versleuteld met de user key).
// Velden die de webkluis niet kent (passkeys, autofill-instellingen …) blijven bij het opslaan
// ongewijzigd staan, zodat de Bitwarden-apps niets verliezen.

import { labels, t } from "../i18n/core";
import {
  decryptBytes,
  decryptText,
  decryptToBytes,
  encryptBytes,
  encryptFromBytes,
  encryptText,
  importSymmetricKey,
  sha256B64,
  type UserKey,
} from "./crypto";

export type CipherType = 1 | 2 | 3 | 4 | 5;
/** De soorten items ("Login", "Notitie", ...): vertaald bij het lezen (vault.types in het hoofdbestand,
 *  want ook SSO en de Configs-kluis gebruiken deze module). `type in CIPHER_TYPES` werkt zoals voorheen. */
export const CIPHER_TYPES = labels("vault.types", ["1", "2", "3", "4", "5"]) as Record<CipherType, string>;

/** Soorten eigen velden ("Tekst", "Verborgen", "Ja/nee"), vertaald bij het lezen. */
export const FIELD_TYPES = labels("vault.fieldTypes", ["0", "1", "2"]) as Record<0 | 1 | 2, string>;

/** Een item zoals /api/sync het teruggeeft (enkel de velden die de webkluis gebruikt). */
export type RawCipher = Record<string, unknown> & {
  id: string;
  type: number;
  folderId: string | null;
  favorite: boolean;
  key?: string | null;
  revisionDate: string;
  creationDate: string;
  deletedDate: string | null;
  /** Gearchiveerd in een Bitwarden-app (backlog 165). */
  archivedDate?: string | null;
  attachments?: RawAttachment[] | null;
};

export interface RawAttachment {
  id: string;
  url: string;
  fileName: string;
  key: string | null;
  size: string;
  sizeName: string;
}

export interface RawFolder {
  id: string;
  name: string;
  revisionDate: string;
}

export interface SyncResponse {
  folders: RawFolder[];
  ciphers: RawCipher[];
  profile?: { privateKey: string; organizations: RawOrganization[] };
  collections?: RawCollection[];
}

export interface RawOrganization {
  id: string;
  name: string;
  key: string;
  /** 0 eigenaar, 1 beheerder, 2 lid. */
  type: number;
}

export interface RawCollection {
  id: string;
  organizationId: string;
  name: string;
  readOnly: boolean;
  hidePasswords: boolean;
  manage: boolean;
}

/** Een gedeelde kluis zoals de webkluis ze toont. */
export interface OrgView {
  id: string;
  name: string;
  manager: boolean;
  collections: { id: string; name: string; readOnly: boolean }[];
}

export interface UriView {
  uri: string;
  match: number | null;
}

export interface FieldView {
  name: string;
  value: string;
  type: number;
  linkedId: number | null;
}

export interface HistoryView {
  password: string;
  lastUsedDate: string;
}

export interface LoginView {
  username: string;
  password: string;
  totp: string;
  uris: UriView[];
  passwordRevisionDate: string | null;
  /** Passkeys (FIDO2) die een Bitwarden-app of VaultX Invuller bij deze login bewaarde. */
  passkeys: PasskeyView[];
}

/**
 * Eén passkey zoals de Bitwarden-apps hem bewaren (login.fido2Credentials). Elk veld is een
 * EncString met de sleutel van het item, behalve creationDate. Bij opslaan wordt alles opnieuw
 * versleuteld met de sleutel waarmee het item dan bewaard wordt (ook na delen met een gedeelde
 * kluis, waar de sleutel verandert).
 *
 *   credentialId   UUID (Bitwarden) of "b64." + base64url (geïmporteerd)
 *   keyValue       private key (PKCS#8, base64url; P-256 ECDSA)
 *   userHandle     base64url
 *   counter        "0" = geen teller
 *   discoverable   "true" of "false"
 */
export interface PasskeyView {
  credentialId: string;
  keyType: string;
  keyAlgorithm: string;
  keyCurve: string;
  keyValue: string;
  rpId: string;
  rpName: string;
  userHandle: string;
  userName: string;
  userDisplayName: string;
  counter: string;
  discoverable: string;
  creationDate: string | null;
  /** Niet te ontsleutelen: bij opslaan blijft het origineel ongewijzigd staan. */
  raw?: Record<string, unknown>;
}

export const PASSKEY_FIELDS = [
  "credentialId",
  "keyType",
  "keyAlgorithm",
  "keyCurve",
  "keyValue",
  "rpId",
  "rpName",
  "userHandle",
  "userName",
  "userDisplayName",
  "counter",
  "discoverable",
] as const satisfies readonly (keyof PasskeyView)[];

export interface CardView {
  cardholderName: string;
  brand: string;
  number: string;
  expMonth: string;
  expYear: string;
  code: string;
}

/** De velden van een identiteit, in de volgorde van de Bitwarden-apps. */
export const IDENTITY_KEYS = [
  "title",
  "firstName",
  "middleName",
  "lastName",
  "username",
  "company",
  "email",
  "phone",
  "ssn",
  "passportNumber",
  "licenseNumber",
  "address1",
  "address2",
  "address3",
  "postalCode",
  "city",
  "state",
  "country",
] as const;
export type IdentityKey = (typeof IDENTITY_KEYS)[number];
/** "Voornaam" / "First name": vertaald bij het lezen (vault.identity). */
export const IDENTITY_LABELS = labels("vault.identity", IDENTITY_KEYS) as Record<IdentityKey, string>;
export type IdentityView = Record<IdentityKey, string>;

export interface SshKeyView {
  privateKey: string;
  publicKey: string;
  keyFingerprint: string;
}

export interface AttachmentView {
  id: string;
  fileName: string;
  sizeName: string;
  url: string;
  key: string | null;
}

export interface ItemView {
  id: string;
  type: CipherType;
  folderId: string | null;
  favorite: boolean;
  reprompt: boolean;
  name: string;
  notes: string;
  login: LoginView;
  card: CardView;
  identity: IdentityView;
  sshKey: SshKeyView;
  fields: FieldView[];
  passwordHistory: HistoryView[];
  attachments: AttachmentView[];
  revisionDate: string;
  creationDate: string;
  deletedDate: string | null;
  /** Gearchiveerd (backlog 165): niet in de gewone lijst, wel in het archief. */
  archivedDate: string | null;
  /** Het item zoals de server het gaf; basis bij opslaan. */
  raw: RawCipher | null;
  /** Kon (een deel van) het item niet ontsleuteld worden? */
  broken: boolean;
  /** Gedeelde kluis: de organisatie (null = persoonlijk), collecties en jouw rechten. */
  organizationId: string | null;
  collectionIds: string[];
  edit: boolean;
  viewPassword: boolean;
}

// --- Gedeelde kluizen ------------------------------------------------------------------------
// De organisatiesleutels van dit tabblad (geopend in loadWebVault, weg bij vergrendelen). Items
// van een organisatie worden met die sleutel ont- en versleuteld in plaats van met de user key.
const ORG_KEYS = new Map<string, UserKey>();

export function setOrgKeys(keys: Map<string, UserKey>): void {
  ORG_KEYS.clear();
  for (const [id, k] of keys) ORG_KEYS.set(id, k);
}

export function forgetOrgKeys(): void {
  ORG_KEYS.clear();
}

/** De sleutel voor een item: die van zijn organisatie, of de user key. */
export function baseKey(organizationId: string | null | undefined, userKey: UserKey): UserKey {
  if (!organizationId) return userKey;
  const k = ORG_KEYS.get(organizationId);
  if (!k) throw new Error(t("vault.item.orgKeyClosed"));
  return k;
}

export interface FolderView {
  id: string;
  name: string;
}

const str = (v: unknown): string | null => (typeof v === "string" && v ? v : null);
const obj = (v: unknown): Record<string, unknown> =>
  v && typeof v === "object" && !Array.isArray(v) ? (v as Record<string, unknown>) : {};
const arr = (v: unknown): Record<string, unknown>[] => (Array.isArray(v) ? (v as Record<string, unknown>[]) : []);

export function emptyItem(type: CipherType, folderId: string | null = null): ItemView {
  return {
    id: "",
    type,
    folderId,
    favorite: false,
    reprompt: false,
    name: "",
    notes: "",
    login: { username: "", password: "", totp: "", uris: [{ uri: "", match: null }], passwordRevisionDate: null, passkeys: [] },
    card: { cardholderName: "", brand: "", number: "", expMonth: "", expYear: "", code: "" },
    identity: Object.fromEntries(IDENTITY_KEYS.map((k) => [k, ""])) as IdentityView,
    sshKey: { privateKey: "", publicKey: "", keyFingerprint: "" },
    fields: [],
    passwordHistory: [],
    attachments: [],
    revisionDate: "",
    creationDate: "",
    deletedDate: null,
    archivedDate: null,
    raw: null,
    broken: false,
    organizationId: null,
    collectionIds: [],
    edit: true,
    viewPassword: true,
  };
}

/** De sleutel waarmee de velden van dit item versleuteld zijn. */
export async function itemKey(raw: RawCipher | null, userKey: UserKey): Promise<UserKey> {
  const k = raw ? str(raw.key) : null;
  return k ? importSymmetricKey(await decryptToBytes(k, userKey)) : userKey;
}

export async function decryptCipher(raw: RawCipher, userKey: UserKey): Promise<ItemView> {
  const view = emptyItem((raw.type in CIPHER_TYPES ? raw.type : 2) as CipherType, raw.folderId);
  const org = str(raw.organizationId);
  view.organizationId = org;
  view.collectionIds = Array.isArray(raw.collectionIds) ? (raw.collectionIds as string[]) : [];
  view.edit = raw.edit !== false;
  view.viewPassword = raw.viewPassword !== false;
  let broken = false;
  let key: UserKey;
  try {
    key = await itemKey(raw, baseKey(org, userKey));
  } catch {
    return { ...view, id: raw.id, name: t("vault.item.unreadable"), raw, broken: true };
  }
  const dec = async (v: unknown): Promise<string> => {
    const s = str(v);
    if (!s) return "";
    try {
      return await decryptText(s, key);
    } catch {
      broken = true;
      return "";
    }
  };

  view.id = raw.id;
  view.favorite = Boolean(raw.favorite);
  view.reprompt = raw.reprompt === 1;
  view.name = (await dec(raw.name)) || (broken ? t("vault.item.unreadable") : "");
  view.notes = await dec(raw.notes);
  const login = obj(raw.login);
  view.login = {
    username: await dec(login.username),
    password: await dec(login.password),
    totp: await dec(login.totp),
    uris: await Promise.all(
      arr(login.uris).map(async (u) => ({ uri: await dec(u.uri), match: typeof u.match === "number" ? u.match : null })),
    ),
    passwordRevisionDate: str(login.passwordRevisionDate),
    passkeys: [],
  };
  for (const c of arr(login.fido2Credentials)) {
    const p = { creationDate: str(c.creationDate) } as PasskeyView;
    let bad = false;
    for (const f of PASSKEY_FIELDS) {
      const v = str(c[f]);
      p[f] = "";
      if (!v) continue;
      try {
        p[f] = await decryptText(v, key);
      } catch {
        bad = true;
      }
    }
    if (bad) broken = true;
    // Kapot: het origineel bewaren, zodat opslaan niets verliest.
    view.login.passkeys.push(bad ? { ...p, raw: c } : p);
  }
  const card = obj(raw.card);
  view.card = {
    cardholderName: await dec(card.cardholderName),
    brand: await dec(card.brand),
    number: await dec(card.number),
    expMonth: await dec(card.expMonth),
    expYear: await dec(card.expYear),
    code: await dec(card.code),
  };
  const identity = obj(raw.identity);
  for (const k of IDENTITY_KEYS) view.identity[k] = await dec(identity[k]);
  const ssh = obj(raw.sshKey);
  view.sshKey = {
    privateKey: await dec(ssh.privateKey),
    publicKey: await dec(ssh.publicKey),
    keyFingerprint: await dec(ssh.keyFingerprint),
  };
  view.fields = await Promise.all(
    arr(raw.fields).map(async (f) => ({
      name: await dec(f.name),
      value: await dec(f.value),
      type: typeof f.type === "number" ? f.type : 0,
      linkedId: typeof f.linkedId === "number" ? f.linkedId : null,
    })),
  );
  view.passwordHistory = await Promise.all(
    arr(raw.passwordHistory).map(async (h) => ({
      password: await dec(h.password),
      lastUsedDate: str(h.lastUsedDate) ?? "",
    })),
  );
  view.attachments = await Promise.all(
    (raw.attachments ?? []).map(async (a) => ({
      id: a.id,
      fileName: (await dec(a.fileName)) || "bijlage",
      sizeName: a.sizeName,
      url: a.url,
      key: a.key,
    })),
  );
  view.revisionDate = raw.revisionDate;
  view.creationDate = raw.creationDate;
  view.deletedDate = raw.deletedDate;
  view.archivedDate = raw.archivedDate ?? null;
  view.raw = raw;
  view.broken = broken;
  return view;
}

export async function decryptFolder(raw: RawFolder, userKey: UserKey): Promise<FolderView> {
  try {
    return { id: raw.id, name: await decryptText(raw.name, userKey) };
  } catch {
    return { id: raw.id, name: t("vault.item.unreadable") };
  }
}

// Velden die de server beheert of die we bij opslaan opnieuw zetten.
const SERVER_FIELDS = new Set([
  "id",
  "organizationId",
  "edit",
  "viewPassword",
  "permissions",
  "organizationUseTotp",
  "collectionIds",
  "attachments",
  "revisionDate",
  "creationDate",
  "deletedDate",
  "object",
]);

/** "jonas op github.com": wie en waar, zoals de webkluis een passkey toont. */
export function passkeyLabel(p: PasskeyView): string {
  if (p.raw) return t("vault.item.unreadable");
  const who = p.userName || p.userDisplayName || t("vault.item.noUsername");
  return t("vault.item.passkeyOn", { who, site: p.rpId || "?" });
}

/** Passkeys versleutelen met de sleutel van het item (zelfde velden als de Bitwarden-apps). */
async function encryptPasskeys(list: PasskeyView[], key: UserKey): Promise<Record<string, unknown>[]> {
  return Promise.all(
    list.map(async (p) => {
      if (p.raw) return p.raw;
      const out: Record<string, unknown> = {};
      for (const f of PASSKEY_FIELDS) out[f] = p[f] ? await encryptText(p[f], key) : null;
      out.creationDate = p.creationDate;
      return out;
    }),
  );
}

/** Het item versleutelen tot een request voor POST /api/ciphers of PUT /api/ciphers/{id}. */
export async function encryptCipher(view: ItemView, userKey: UserKey): Promise<Record<string, unknown>> {
  const raw = view.raw;
  const key = await itemKey(raw, baseKey(view.organizationId, userKey));
  const enc = async (v: string): Promise<string | null> => (v ? encryptText(v, key) : null);
  const base: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(raw ?? {})) if (!SERVER_FIELDS.has(k)) base[k] = v;

  const body: Record<string, unknown> = {
    ...base,
    type: view.type,
    folderId: view.folderId,
    favorite: view.favorite,
    reprompt: view.reprompt ? 1 : 0,
    organizationId: view.organizationId,
    key: raw ? (str(raw.key) ?? null) : null,
    name: await encryptText(view.name || t("vault.item.untitled"), key),
    notes: await enc(view.notes),
    fields: view.fields.length
      ? await Promise.all(
          view.fields.map(async (f) => ({
            name: await enc(f.name),
            value: await enc(f.value),
            type: f.type,
            linkedId: f.linkedId,
          })),
        )
      : null,
    passwordHistory: view.passwordHistory.length
      ? await Promise.all(
          view.passwordHistory.map(async (h) => ({ password: await encryptText(h.password, key), lastUsedDate: h.lastUsedDate })),
        )
      : null,
    login: null,
    card: null,
    identity: null,
    secureNote: null,
    sshKey: null,
    lastKnownRevisionDate: raw?.revisionDate ?? null,
  };

  if (view.type === 1) {
    const prev = obj(raw?.login);
    body.login = {
      ...prev,
      username: await enc(view.login.username),
      password: await enc(view.login.password),
      totp: await enc(view.login.totp),
      passwordRevisionDate: view.login.passwordRevisionDate,
      uris: await Promise.all(
        view.login.uris
          .filter((u) => u.uri.trim())
          .map(async (u) => ({
            uri: await encryptText(u.uri.trim(), key),
            uriChecksum: await encryptText(await sha256B64(u.uri.trim()), key),
            match: u.match,
          })),
      ),
    };
    // Opnieuw versleuteld (de sleutel kan veranderen, bv. bij delen); een verwijderde passkey valt weg.
    const passkeys = view.login.passkeys ?? [];
    if (passkeys.length || "fido2Credentials" in prev) {
      (body.login as Record<string, unknown>).fido2Credentials = passkeys.length ? await encryptPasskeys(passkeys, key) : null;
    }
  } else if (view.type === 2) {
    body.secureNote = { ...obj(raw?.secureNote), type: 0 };
  } else if (view.type === 3) {
    const c = view.card;
    body.card = {
      cardholderName: await enc(c.cardholderName),
      brand: await enc(c.brand),
      number: await enc(c.number),
      expMonth: await enc(c.expMonth),
      expYear: await enc(c.expYear),
      code: await enc(c.code),
    };
  } else if (view.type === 4) {
    const out: Record<string, string | null> = {};
    for (const k of IDENTITY_KEYS) out[k] = await enc(view.identity[k]);
    body.identity = out;
  } else if (view.type === 5) {
    body.sshKey = {
      privateKey: await enc(view.sshKey.privateKey),
      publicKey: await enc(view.sshKey.publicKey),
      keyFingerprint: await enc(view.sshKey.keyFingerprint),
    };
  }
  return body;
}

/** Wat klonen oplevert: het nieuwe item, wat niet meeging en of de kopie persoonlijk werd. */
export interface Clone {
  view: ItemView;
  /** Wat bij het origineel blijft, bv. ["1 passkey", "2 bijlagen", "de wachtwoordgeschiedenis"]. */
  left: string[];
  /** Een item van een gedeelde kluis waar je niet mag bewerken: de kopie komt in je eigen kluis. */
  personal: boolean;
}

/**
 * Klonen zoals in Bitwarden (backlog 181): een nieuw item met dezelfde inhoud en " - kopie" achter de
 * naam. Passkeys, bijlagen en de wachtwoordgeschiedenis horen bij het origineel en gaan niet mee.
 * Een item van een gedeelde kluis blijft in die kluis, in de collecties waar je mag bewerken (anders
 * de eerste waar dat wel mag); mag je daar nergens bewerken, dan wordt de kopie persoonlijk.
 * Null als het niet mag: een wachtwoord dat de beheerder verbergt, of een beschadigd item.
 */
export function cloneItem(item: ItemView, org?: OrgView): Clone | null {
  if (!item.viewPassword || item.broken) return null;
  const left: string[] = [];
  const passkeys = item.type === 1 ? item.login.passkeys.length : 0;
  if (passkeys) left.push(t("vault.item.nPasskeys", { count: passkeys }));
  const files = item.attachments.length;
  if (files) left.push(t("vault.item.nAttachments", { count: files }));
  if (item.passwordHistory.length) left.push(t("vault.item.passwordHistory"));

  const copy = structuredClone({ ...item, raw: null });
  const view: ItemView = {
    ...emptyItem(item.type, item.folderId),
    favorite: item.favorite,
    reprompt: item.reprompt,
    name: t("vault.item.copyName", { name: item.name }),
    notes: copy.notes,
    login: { ...copy.login, passwordRevisionDate: null, passkeys: [] },
    card: copy.card,
    identity: copy.identity,
    sshKey: copy.sshKey,
    fields: copy.fields,
  };
  let personal = false;
  if (item.organizationId) {
    const writable = org ? org.collections.filter((c) => org.manager || !c.readOnly).map((c) => c.id) : [];
    const keep = item.collectionIds.filter((id) => writable.includes(id));
    if (org && (keep.length || writable.length || org.manager)) {
      view.organizationId = org.id;
      view.collectionIds = keep.length ? keep : writable.slice(0, 1);
    } else {
      personal = true;
    }
  }
  return { view, left, personal };
}

/** Oud wachtwoord bewaren in de geschiedenis wanneer het verandert (zoals Bitwarden, max. 5). */
export function withPasswordHistory(edited: ItemView, original: ItemView | null): ItemView {
  if (!original || edited.type !== 1) return edited;
  const old = original.login.password;
  if (!old || old === edited.login.password) return edited;
  const now = new Date().toISOString();
  return {
    ...edited,
    login: { ...edited.login, passwordRevisionDate: now },
    passwordHistory: [{ password: old, lastUsedDate: now }, ...edited.passwordHistory].slice(0, 5),
  };
}

/** Pad (zonder host) van een URL die de server absoluut teruggeeft, zodat alles same-origin blijft. */
export function localPath(url: string): string {
  try {
    const u = new URL(url, window.location.origin);
    return u.pathname + u.search;
  } catch {
    return url;
  }
}

/** Bijlage downloaden en in de browser ontsleutelen. */
export async function decryptAttachment(
  item: ItemView,
  att: AttachmentView,
  userKey: UserKey,
  data: Uint8Array<ArrayBuffer>,
): Promise<Uint8Array<ArrayBuffer>> {
  const key = await itemKey(item.raw, baseKey(item.organizationId, userKey));
  const attKey = att.key ? await importSymmetricKey(await decryptToBytes(att.key, key)) : key;
  return decryptBytes(data, attKey);
}

/** Bijlage versleutelen met een nieuwe eigen sleutel. */
export async function encryptAttachment(item: ItemView, userKey: UserKey, fileName: string, data: Uint8Array<ArrayBuffer>) {
  const key = await itemKey(item.raw, baseKey(item.organizationId, userKey));
  const raw = crypto.getRandomValues(new Uint8Array(64));
  const encKey = await encryptFromBytes(raw, key);
  const attKey = await importSymmetricKey(raw);
  return {
    fileName: await encryptText(fileName, key),
    key: encKey,
    data: await encryptBytes(data, attKey),
  };
}

/** Bij delen: naam en sleutel van elke bijlage opnieuw versleutelen met de organisatiesleutel
 * (zoals `attachments2` bij Bitwarden). De inhoud zelf blijft dezelfde versleutelde blob. */
export async function attachmentsForOrg(
  item: ItemView,
  userKey: UserKey,
  orgId: string,
): Promise<Record<string, { fileName: string; key: string }>> {
  const from = await itemKey(item.raw, baseKey(item.organizationId, userKey));
  const to = baseKey(orgId, userKey);
  const out: Record<string, { fileName: string; key: string }> = {};
  for (const a of item.attachments) {
    if (!a.key) throw new Error(t("vault.item.attachmentNoKey", { name: a.fileName }));
    const raw = await decryptToBytes(a.key, from);
    try {
      out[a.id] = { fileName: await encryptText(a.fileName, to), key: await encryptFromBytes(raw, to) };
    } finally {
      raw.fill(0);
    }
  }
  return out;
}

/** Domein voor het website-icoon. */
export function iconDomain(item: ItemView): string | null {
  for (const u of item.login.uris) {
    const s = u.uri.trim();
    if (!s) continue;
    try {
      const host = new URL(/^[a-z][a-z0-9+.-]*:\/\//i.test(s) ? s : `https://${s}`).hostname;
      if (host && host.includes(".")) return host;
    } catch {
      /* geen geldige URL */
    }
  }
  return null;
}

/** Link die je kan openen (enkel http/https). */
export function launchUrl(uri: string): string | null {
  const s = uri.trim();
  if (!s) return null;
  const withScheme = /^[a-z][a-z0-9+.-]*:/i.test(s) ? s : `https://${s}`;
  try {
    const u = new URL(withScheme);
    return u.protocol === "http:" || u.protocol === "https:" ? u.href : null;
  } catch {
    return null;
  }
}

/** Korte tweede regel in de lijst. */
export function subtitle(item: ItemView): string {
  switch (item.type) {
    case 1:
      return item.login.username;
    case 3:
      return [item.card.brand, item.card.number ? `*${item.card.number.slice(-4)}` : ""].filter(Boolean).join(", ");
    case 4:
      return [item.identity.firstName, item.identity.lastName].filter(Boolean).join(" ");
    case 5:
      return item.sshKey.keyFingerprint;
    default:
      return item.notes.split("\n")[0].slice(0, 80);
  }
}
