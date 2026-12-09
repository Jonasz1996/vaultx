// Sleutelrotatie in de webkluis (backlog 203): de encryptiesleutel van je kluis (de user key)
// vervangen, zoals "Ook mijn encryptiesleutel vervangen" bij Bitwarden. De browser ontsleutelt alles
// met de oude sleutel, versleutelt het met een nieuwe, controleert het resultaat en zet het klaar bij
// VaultX. Pas als alles klaarstaat, vervangt VaultX alles in één keer (backlog 202, docs/sleutelrotatie.md).
// De nieuwe sleutel en de ontsleutelde gegevens verlaten deze browser nooit.

import { ApiError, api, mutationHeaders } from "../api/client";
import {
  decryptBytes,
  decryptToBytes,
  deriveLogin,
  encryptBytes,
  encryptFromBytes,
  importSymmetricKey,
  openUserKey,
  publicKeyFingerprint,
  rotationPayload,
  sameBytes,
  wrapForPublicKey,
  type PasswordChangePayload,
  type UnlockParams,
  type UserKey,
} from "./crypto";

export const ROTATION_BASE = "/api/v1/me/vault/key-rotation";
const UPLOAD_BASE = "/api/v1/me/notes/key-rotation";
const NOTE_FILES = "/api/v1/me/notes/files";

/** Alles wat de user key versleutelt, in de volgorde van de server. */
export const KINDS = [
  "cipher",
  "cipher_version",
  "attachment",
  "folder",
  "send",
  "emergency",
  "note",
  "note_version",
  "note_file",
  "config",
  "config_version",
  "profile",
] as const;
export type RotationKind = (typeof KINDS)[number];

export const KIND_LABELS: Record<RotationKind, string> = {
  cipher: "items",
  cipher_version: "versies van items",
  attachment: "bijlagen van items",
  folder: "mappen",
  send: "Sends",
  emergency: "noodtoegang",
  note: "notities",
  note_version: "versies van notities",
  note_file: "bijlagen van notities",
  config: "configs",
  config_version: "versies van configs",
  profile: "browserprofiel",
};

/** Versleutelde kolommen per soort (zoals de server ze verwacht). */
const COLUMNS: Record<Exclude<RotationKind, "note_file">, readonly string[]> = {
  cipher: ["data"],
  cipher_version: ["data"],
  attachment: ["key", "file_name"],
  folder: ["name"],
  send: ["key"],
  emergency: ["key_encrypted"],
  note: ["content"],
  note_version: ["content"],
  config: ["content"],
  config_version: ["content"],
  profile: ["data"],
};

// Rijen per pagina: tekst (notities, configs) kan groot zijn, de rest is klein.
const PAGE: Record<RotationKind, number> = {
  cipher: 500,
  cipher_version: 500,
  attachment: 500,
  folder: 500,
  send: 500,
  emergency: 500,
  note: 100,
  note_version: 100,
  note_file: 100,
  config: 100,
  config_version: 100,
  profile: 100,
};

// Klaarzetten in pakjes van hoogstens zoveel (nginx laat op dit pad 30 MB toe).
const STAGE_BYTES = 4_000_000;
const STAGE_ROWS = 500;
const COMMIT_ATTEMPTS = 3;

const ENC2 = /^2\.[A-Za-z0-9+/]+=*\|[A-Za-z0-9+/]+=*\|[A-Za-z0-9+/]+=*$/;
// Type 0 (AES-CBC zonder MAC) en 1 (AES-128): oude formaten zonder (sterke) controle.
const LEGACY = /^[01]\.[A-Za-z0-9+/]+=*\|/;

export interface RotationInfo {
  id: string;
  status: "staging" | "done" | "undone";
  created_at: string;
  expires_at: string;
  committed_at: string | null;
  backup_until: string | null;
  undone_at: string | null;
  counts: Partial<Record<RotationKind, number>>;
}

export interface RotationStatus {
  key_generation: number;
  active: RotationInfo | null;
  last: RotationInfo | null;
  blockers: string[];
}

interface StartOut extends RotationInfo {
  user_key: string;
  private_key: string;
}

type Row = Record<string, unknown> & { id: string; stamp: string };

interface RowsOut {
  kind: RotationKind;
  rows: Row[];
  next: string | null;
}

export interface RotationProgress {
  kind: RotationKind | null;
  label: string;
  done: number;
  total: number;
  step: "starten" | "versleutelen" | "vervangen";
}

export interface RotationResult {
  rotation: RotationInfo;
  /** Waarden die al niet te ontsleutelen waren en ongewijzigd bleven, per soort. */
  unreadable: Partial<Record<RotationKind, number>>;
  /** Noodtoegang waarvan de sleutel van de vertrouwde persoon veranderde: niet opnieuw ingepakt. */
  emergencyKept: number;
}

export class RotationError extends Error {}

/** Hoe de rotatie met VaultX praat; los te vervangen in tests. */
export interface RotationHttp {
  get<T>(path: string, query?: Record<string, string | number | undefined>): Promise<T>;
  post<T>(path: string, body: unknown): Promise<T>;
  put<T>(path: string, body: unknown): Promise<T>;
  del(path: string): Promise<unknown>;
  getBytes(path: string): Promise<Uint8Array<ArrayBuffer>>;
  putBytes(path: string, data: Uint8Array<ArrayBuffer>, headers: Record<string, string>): Promise<void>;
}

async function failure(res: Response): Promise<ApiError> {
  const data = (await res.json().catch(() => ({}))) as { error?: string; detail?: unknown };
  return new ApiError(res.status, data.error ?? "error", typeof data.detail === "string" ? data.detail : res.statusText);
}

export const browserHttp: RotationHttp = {
  get: (path, query) => api.get(path, query),
  post: (path, body) => api.post(path, body),
  put: (path, body) => api.put(path, body),
  del: (path) => api.delete(path),
  async getBytes(path) {
    // no-store: nooit een bewaarde kopie, en ook niets bewaren.
    const res = await fetch(path, { credentials: "same-origin", cache: "no-store" });
    if (!res.ok) throw await failure(res);
    return new Uint8Array(await res.arrayBuffer());
  },
  async putBytes(path, data, headers) {
    const res = await fetch(path, {
      method: "PUT",
      credentials: "same-origin",
      headers: { Accept: "application/json", "Content-Type": "application/octet-stream", ...mutationHeaders(), ...headers },
      body: data,
    });
    if (!res.ok) throw await failure(res);
  },
};

interface Ctx {
  old: UserKey;
  next: UserKey;
  /** De nieuwe sleutel als bytes, enkel voor noodtoegang (RSA). */
  raw: Uint8Array<ArrayBuffer>;
  unreadable: Partial<Record<RotationKind, number>>;
  emergencyKept: number;
  /** Items met een eigen sleutel: hun bijlagen zijn met die sleutel versleuteld. */
  cipherKeyed: Set<string>;
}

function legacy(kind: RotationKind): RotationError {
  return new RotationError(
    `Een van je ${KIND_LABELS[kind]} gebruikt nog een heel oud versleutelingsformaat. Open en bewaar het opnieuw ` +
      "in een Bitwarden-app (die versleutelt het dan opnieuw) en probeer daarna nog eens. Er is niets gewijzigd.",
  );
}

const CHECK_FAILED = "Controle na het opnieuw versleutelen mislukt. Er is niets gewijzigd.";

/** Bytes versleutelen met de nieuwe sleutel en meteen controleren of ze weer open gaan. */
async function sealChecked(plain: Uint8Array<ArrayBuffer>, ctx: Ctx): Promise<string> {
  const sealed = await encryptFromBytes(plain, ctx.next);
  const check = await decryptToBytes(sealed, ctx.next);
  const ok = sameBytes(check, plain);
  check.fill(0);
  if (!ok) throw new RotationError(CHECK_FAILED);
  return sealed;
}

/**
 * Eén EncString opnieuw versleutelen: ontsleutelen met de oude sleutel, versleutelen met de nieuwe en
 * controleren. Lukt ontsleutelen niet (versleuteld met een itemsleutel, of al onleesbaar), dan blijft
 * de waarde zoals ze is (`ok: false`). Wat geen EncString is, blijft ook ongewijzigd.
 */
async function rewrap(value: string, ctx: Ctx, kind: RotationKind): Promise<{ value: string; ok: boolean }> {
  if (LEGACY.test(value)) throw legacy(kind);
  if (!ENC2.test(value)) return { value, ok: true };
  let plain: Uint8Array<ArrayBuffer>;
  try {
    plain = await decryptToBytes(value, ctx.old);
  } catch {
    return { value, ok: false };
  }
  try {
    return { value: await sealChecked(plain, ctx), ok: true };
  } finally {
    plain.fill(0);
  }
}

function unreadable(ctx: Ctx, kind: RotationKind) {
  ctx.unreadable[kind] = (ctx.unreadable[kind] ?? 0) + 1;
}

async function rewrapTree(value: unknown, ctx: Ctx, kind: RotationKind, stats: { failed: number }): Promise<unknown> {
  if (typeof value === "string") {
    const r = await rewrap(value, ctx, kind);
    if (!r.ok) stats.failed++;
    return r.value;
  }
  if (Array.isArray(value)) {
    const out: unknown[] = [];
    for (const v of value) out.push(await rewrapTree(v, ctx, kind, stats));
    return out;
  }
  if (value && typeof value === "object") {
    const out: Record<string, unknown> = {};
    for (const [k, v] of Object.entries(value)) out[k] = await rewrapTree(v, ctx, kind, stats);
    return out;
  }
  return value;
}

/**
 * Itemdata. Heeft het item een eigen sleutel (`key`), dan zijn alle velden daarmee versleuteld en
 * krijgt enkel die sleutel een nieuwe verpakking, zoals bij Bitwarden. Anders elk versleuteld veld.
 */
async function rewrapCipher(data: Record<string, unknown>, ctx: Ctx, kind: RotationKind, id: string) {
  if (typeof data.key === "string" && data.key) {
    if (kind === "cipher") ctx.cipherKeyed.add(id);
    const r = await rewrap(data.key, ctx, kind);
    if (!r.ok) unreadable(ctx, kind);
    return { ...data, key: r.value };
  }
  const stats = { failed: 0 };
  const out = await rewrapTree(data, ctx, kind, stats);
  if (stats.failed) unreadable(ctx, kind);
  return out;
}

async function rowValues(kind: Exclude<RotationKind, "note_file">, row: Row, ctx: Ctx): Promise<Record<string, unknown>> {
  if (kind === "emergency") {
    // Enkel opnieuw inpakken voor de sleutel die je bij het toekennen bevestigde (vingerafdruk). Veranderde
    // die intussen, dan blijft de oude verpakking staan: die noodtoegang werkt toch pas na opnieuw bevestigen.
    const pub = typeof row.grantee_public_key === "string" ? row.grantee_public_key : "";
    if (pub && (await publicKeyFingerprint(pub)) === row.grantee_key_fingerprint)
      return { key_encrypted: await wrapForPublicKey(pub, ctx.raw) };
    ctx.emergencyKept++;
    return { key_encrypted: row.key_encrypted };
  }
  if (kind === "cipher" || kind === "cipher_version") {
    const data = row.data as Record<string, unknown>;
    const itemId = kind === "cipher" ? row.id : String(row.cipher_id ?? "");
    return { data: await rewrapCipher(data, ctx, kind, itemId) };
  }
  const values: Record<string, unknown> = {};
  let failed = 0;
  for (const col of COLUMNS[kind]) {
    const v = row[col];
    if (typeof v !== "string") {
      values[col] = v;
      continue;
    }
    const r = await rewrap(v, ctx, kind);
    if (!r.ok) failed++;
    values[col] = r.value;
  }
  // Bijlagen van een item met een eigen sleutel: die sleutel versleutelt ze, niet de user key.
  const expected = kind === "attachment" && ctx.cipherKeyed.has(String(row.cipher_id ?? ""));
  if (failed && !expected) unreadable(ctx, kind);
  return values;
}

/** Een bijlage van een notitie: de inhoud zelf opnieuw versleutelen (EncArrayBuffer). */
async function stageNoteFile(http: RotationHttp, rid: string, row: Row, ctx: Ctx) {
  const blob = await http.getBytes(`${NOTE_FILES}/${row.id}?rotatie=${rid}`);
  let plain: Uint8Array<ArrayBuffer> | null = null;
  try {
    plain = await decryptBytes(blob, ctx.old);
  } catch {
    // Al onleesbaar: ongewijzigd laten (zoals bij tekst).
    unreadable(ctx, "note_file");
  }
  let sealed = blob;
  if (plain) {
    try {
      sealed = await encryptBytes(plain, ctx.next);
      const check = await decryptBytes(sealed, ctx.next);
      const ok = sameBytes(check, plain);
      check.fill(0);
      if (!ok) throw new RotationError(CHECK_FAILED);
    } finally {
      plain.fill(0);
    }
  }
  const name = await rewrap(String(row.name ?? ""), ctx, "note_file");
  if (!name.ok && sealed !== blob) unreadable(ctx, "note_file");
  await http.putBytes(`${UPLOAD_BASE}/${rid}/files/${row.id}`, sealed, { "X-VaultX-File-Name": name.value });
}

async function stageRows(http: RotationHttp, rid: string, kind: RotationKind, rows: { id: string; stamp: string; values: Record<string, unknown> }[]) {
  let batch: typeof rows = [];
  let size = 0;
  const flush = async () => {
    if (!batch.length) return;
    await http.put(`${UPLOAD_BASE}/${rid}/rows`, { kind, rows: batch });
    batch = [];
    size = 0;
  };
  for (const row of rows) {
    const n = JSON.stringify(row.values).length + 200;
    if (batch.length && (size + n > STAGE_BYTES || batch.length >= STAGE_ROWS)) await flush();
    batch.push(row);
    size += n;
  }
  await flush();
}

/** Alle rijen die nog openstaan opnieuw versleutelen en klaarzetten. Geeft het aantal terug. */
async function stageAll(
  http: RotationHttp,
  rid: string,
  kinds: readonly RotationKind[],
  ctx: Ctx,
  progress: (kind: RotationKind, n: number) => void,
): Promise<number> {
  let total = 0;
  for (const kind of kinds) {
    let after: string | undefined;
    for (;;) {
      const page = await http.get<RowsOut>(`${ROTATION_BASE}/${rid}/rows`, { kind, after, limit: PAGE[kind] });
      if (kind === "note_file") {
        for (const row of page.rows) {
          await stageNoteFile(http, rid, row, ctx);
          progress(kind, 1);
        }
      } else {
        const staged = [];
        for (const row of page.rows) {
          staged.push({ id: row.id, stamp: row.stamp, values: await rowValues(kind, row, ctx) });
          progress(kind, 1);
        }
        await stageRows(http, rid, kind, staged);
      }
      total += page.rows.length;
      if (!page.next) break;
      after = page.next;
    }
  }
  return total;
}

export interface RotateInput {
  params: UnlockParams;
  currentPassword: string;
  /** Het nieuwe master password; hetzelfde als het huidige mag. */
  newPassword: string;
  next: Omit<UnlockParams, "salt">;
  onProgress?: (p: RotationProgress) => void;
  http?: RotationHttp;
}

/**
 * De user key vervangen. Gooit een fout als iets niet lukt; dan is er niets gewijzigd (de klaargezette
 * rotatie wordt afgebroken). Na succes is elk apparaat afgemeld, ook deze webkluis.
 */
export async function rotateVaultKey(input: RotateInput): Promise<RotationResult> {
  const http = input.http ?? browserHttp;
  const report = input.onProgress ?? (() => undefined);
  report({ kind: null, label: "Sleutels afleiden", done: 0, total: 0, step: "starten" });
  const current = await deriveLogin(input.params, input.currentPassword);
  let raw: Uint8Array<ArrayBuffer> | null = null;
  let rid: string | null = null;
  // Viel de verbinding weg tijdens het vervangen en is niet na te gaan of het lukte: niets afbreken.
  let unknown = false;
  try {
    const start = await http.post<StartOut>(ROTATION_BASE, { master_password_hash: current.loginHash });
    rid = start.id;
    const old = await openUserKey(current.masterKey, start.user_key);
    const made = await rotationPayload(current, input.params.salt, input.newPassword, input.next);
    raw = made.raw;
    const ctx: Ctx = {
      old,
      next: await importSymmetricKey(raw.slice()),
      raw,
      unreadable: {},
      emergencyKept: 0,
      cipherKeyed: new Set(),
    };
    // Hetzelfde sleutelpaar (gedeelde kluizen blijven werken), de private key versleuteld met de nieuwe user key.
    let pkcs8: Uint8Array<ArrayBuffer>;
    try {
      pkcs8 = await decryptToBytes(start.private_key, old);
    } catch {
      throw new RotationError("Je private key is niet te ontsleutelen. Er is niets gewijzigd.");
    }
    let privateKey: string;
    try {
      privateKey = await sealChecked(pkcs8, ctx);
    } finally {
      pkcs8.fill(0);
    }

    let total = Object.values(start.counts).reduce((a, b) => a + (b ?? 0), 0);
    let done = 0;
    const progress = (kind: RotationKind, n: number) => {
      done += n;
      total = Math.max(total, done);
      report({ kind, label: KIND_LABELS[kind], done, total, step: "versleutelen" });
    };
    // Eerst wat er bij het starten was; wat intussen bijkwam of wijzigde, meldt de server bij vervangen.
    let kinds: readonly RotationKind[] = KINDS.filter((k) => (start.counts[k] ?? 0) > 0);
    const body: PasswordChangePayload & { private_key: string } = { ...made.payload, private_key: privateKey };
    for (let attempt = 1; ; attempt++) {
      await stageAll(http, start.id, kinds, ctx, progress);
      report({ kind: null, label: "Alles in één keer vervangen", done, total, step: "vervangen" });
      let rotation: RotationInfo;
      try {
        rotation = await http.post<RotationInfo>(`${ROTATION_BASE}/${start.id}/commit`, body);
      } catch (err) {
        if (err instanceof ApiError && err.code === "key_rotation_incomplete") {
          if (attempt < COMMIT_ATTEMPTS) {
            kinds = KINDS;
            continue;
          }
          throw new RotationError(
            "Je kluis veranderde te vaak terwijl de sleutel vervangen werd (synchroniseert of bewaart een andere " +
              "app iets?). Er is niets gewijzigd; probeer het zo nog eens.",
          );
        }
        if (err instanceof ApiError) throw err;
        // Geen antwoord: misschien lukte het toch.
        const status = await http.get<RotationStatus>(ROTATION_BASE).catch(() => null);
        if (status?.last?.id === start.id && status.last.status === "done") rotation = status.last;
        else {
          unknown = status === null;
          throw err;
        }
      }
      return { rotation, unreadable: ctx.unreadable, emergencyKept: ctx.emergencyKept };
    }
  } catch (err) {
    if (rid && !unknown) await http.del(`${ROTATION_BASE}/${rid}`).catch(() => undefined);
    throw err;
  } finally {
    current.masterKey.fill(0);
    raw?.fill(0);
  }
}

/** Ongedaan maken: de vorige sleutel en het vorige master password gelden weer. */
export async function undoRotation(params: UnlockParams, masterPassword: string, rotationId: string, http: RotationHttp = browserHttp) {
  const { masterKey, loginHash } = await deriveLogin(params, masterPassword);
  masterKey.fill(0);
  return http.post<RotationInfo>(`${ROTATION_BASE}/${rotationId}/undo`, { master_password_hash: loginHash });
}

/** Klaarzetten afbreken, of de back-up van een afgeronde rotatie meteen wissen. */
export async function discardRotation(rotationId: string, http: RotationHttp = browserHttp) {
  return http.del(`${ROTATION_BASE}/${rotationId}`);
}
