// VaultX-server: inloggen zoals een Bitwarden-client en de notitie-API (end-to-end versleuteld).
//
// Het master password verlaat dit toestel nooit: enkel de afgeleide login-hash gaat naar de
// server. De user key blijft enkel in het geheugen zolang Obsidian open is; na een herstart
// ontgrendel je opnieuw. Op schijf (data.json van de plugin) staan enkel het refresh-token, het
// "onthoud dit toestel"-token van de tweede stap en de apparaat-id.

import {
  type UnlockParams,
  type UserKey,
  decryptBytes,
  decryptText,
  deriveLogin,
  encryptBytes,
  encryptText,
  openUserKey,
} from "../../frontend/src/vault/crypto";
import type { Doc, Remote, RemoteFile, RemoteNote, UpdateResult } from "./engine";

export interface HttpRequest {
  url: string;
  method: string;
  headers?: Record<string, string>;
  body?: string | ArrayBuffer;
}

export interface HttpResponse {
  status: number;
  text: string;
  bytes: ArrayBuffer;
  /** Headers van het antwoord, namen in kleine letters (enkel ETag wordt gebruikt). */
  headers?: Record<string, string>;
}

/** Headers met namen in kleine letters: Obsidian op een telefoon behoudt soms "ETag" of "Etag". */
export function lowerHeaders(headers: Record<string, string> | undefined): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(headers ?? {})) out[k.toLowerCase()] = v;
  return out;
}

export type Http = (req: HttpRequest) => Promise<HttpResponse>;

export interface Credentials {
  refreshToken?: string;
  rememberToken?: string;
  deviceId: string;
}

export class VaultXError extends Error {
  constructor(
    message: string,
    readonly status = 0,
  ) {
    super(message);
  }
}

/** De server vraagt een code van je authenticator-app (tweede stap). */
export class NeedsTwoFactor extends VaultXError {}

const json = (r: HttpResponse) => (r.text ? (JSON.parse(r.text) as Record<string, unknown>) : {});

function errorText(r: HttpResponse): string {
  try {
    const body = json(r);
    const model = body.ErrorModel as { Message?: string } | undefined;
    return String(model?.Message ?? body.error_description ?? body.detail ?? body.message ?? `HTTP ${r.status}`);
  } catch {
    return `HTTP ${r.status}`;
  }
}

function form(values: Record<string, string>): string {
  return Object.entries(values)
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`)
    .join("&");
}

export interface Session {
  key: UserKey;
  accessToken: string;
  credentials: Credentials;
}

export async function login(
  http: Http,
  server: string,
  email: string,
  masterPassword: string,
  credentials: Credentials,
  deviceName: string,
  deviceType: number,
  totp?: string,
): Promise<Session> {
  const base = server.replace(/\/+$/, "");
  const pre = await http({
    url: `${base}/identity/accounts/prelogin`,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email }),
  });
  if (pre.status !== 200) throw new VaultXError(errorText(pre), pre.status);
  const p = json(pre);
  const params: UnlockParams = {
    salt: String(p.salt ?? email.trim().toLowerCase()),
    kdf: Number(p.kdf),
    iterations: Number(p.kdfIterations),
    memory: (p.kdfMemory as number | null) ?? null,
    parallelism: (p.kdfParallelism as number | null) ?? null,
  };
  const { masterKey, loginHash } = await deriveLogin(params, masterPassword);
  const fields: Record<string, string> = {
    grant_type: "password",
    username: email,
    password: loginHash,
    scope: "api offline_access",
    client_id: "desktop",
    deviceType: String(deviceType),
    deviceIdentifier: credentials.deviceId,
    deviceName,
  };
  if (totp) Object.assign(fields, { twoFactorToken: totp, twoFactorProvider: "0", twoFactorRemember: "1" });
  else if (credentials.rememberToken)
    Object.assign(fields, { twoFactorToken: credentials.rememberToken, twoFactorProvider: "5" });
  const r = await http({
    url: `${base}/identity/connect/token`,
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: form(fields),
  });
  const body = r.text ? json(r) : {};
  if (r.status !== 200) {
    if (body.TwoFactorProviders2 || body.TwoFactorProviders) {
      if (!totp && credentials.rememberToken) {
        // Onthouden toestel verlopen: opnieuw met een code.
        return login(http, server, email, masterPassword, { ...credentials, rememberToken: undefined }, deviceName, deviceType);
      }
      throw new NeedsTwoFactor("Geef de code van je authenticator-app");
    }
    throw new VaultXError(errorText(r), r.status);
  }
  let key: UserKey;
  try {
    key = await openUserKey(masterKey, String(body.Key));
  } catch {
    throw new VaultXError("Kon je kluis niet ontgrendelen met dit master password");
  }
  return {
    key,
    accessToken: String(body.access_token),
    credentials: {
      deviceId: credentials.deviceId,
      refreshToken: body.refresh_token ? String(body.refresh_token) : credentials.refreshToken,
      rememberToken: body.TwoFactorToken ? String(body.TwoFactorToken) : credentials.rememberToken,
    },
  };
}

interface EncryptedNote {
  id: string;
  content: string;
  revision: number;
  deleted_at: string | null;
}

interface ChangesBody {
  cursor: string;
  full: boolean;
  notes: EncryptedNote[];
  deleted: string[];
}

function changesBody(text: string): ChangesBody | null {
  try {
    const b = JSON.parse(text) as Partial<ChangesBody> | null;
    if (!b || typeof b.cursor !== "string" || !b.cursor || typeof b.full !== "boolean") return null;
    if (!Array.isArray(b.notes) || !Array.isArray(b.deleted)) return null;
    return b as ChangesBody;
  } catch {
    return null;
  }
}

interface CachedNote {
  /** De versleutelde inhoud: dezelfde tekst hoeft niet opnieuw ontsleuteld te worden. */
  content: string;
  doc: Doc;
  revision: number;
  deleted: boolean;
}

/** Wat VaultX Sync tussen twee syncs onthoudt (backlog 224), enkel in het geheugen: weg bij vergrendelen
 * of herstarten, en nooit in data.json. Een sync vraagt dan enkel wat veranderde sinds de vorige keer, en
 * ontsleutelt geen notities of bestandsnamen die hij al kent. */
export class RemoteCache {
  /** Voor welke server: een andere server begint opnieuw. */
  base = "";
  /** De cursor van /changes; leeg = de volgende keer de hele lijst. */
  cursor?: string;
  /** Een oudere VaultX zonder /changes: dan altijd de hele lijst. */
  legacy = false;
  notes = new Map<string, CachedNote>();
  /** ETag van de lijst met bijlagen (If-None-Match) en per bijlage de versleutelde naam en het pad. */
  filesTag?: string;
  files = new Map<string, { name: string; path: string }>();

  /** Alles vergeten (vergrendelen, andere server): de volgende sync haalt weer alles op. */
  reset(base = ""): void {
    this.base = base;
    this.cursor = undefined;
    this.legacy = false;
    this.notes = new Map();
    this.filesTag = undefined;
    this.files = new Map();
  }
}

/** Hoe vaak VaultX Sync na een 429 opnieuw probeert, per aanvraag. */
export const RATE_RETRIES = 5;

/** Notitie-API van VaultX met versleuteling in de client (zelfde formaat als de webinterface). */
export class VaultXRemote implements Remote {
  private base: string;
  /** Vóór elke wachttijd na een 429 (seconden, poging 1..RATE_RETRIES): Obsidian of de CLI toont dat
   * de sync wacht, in plaats van stil tot een minuut te blijven staan. */
  onWait?: (seconds: number, attempt: number) => void;
  /** Wat de vorige sync zag (backlog 224). Obsidian geeft elke sync dezelfde mee tot je vergrendelt. */
  cache = new RemoteCache();

  constructor(
    private http: Http,
    server: string,
    private session: Session,
    private refresh: (s: Session) => Promise<Session>,
    private clientVersion?: string,
    private sleep: (ms: number) => Promise<void> = (ms) => new Promise((r) => setTimeout(r, ms)),
  ) {
    this.base = `${server.replace(/\/+$/, "")}/api/v1/me/notes`;
  }

  private async call(method: string, path: string, body?: string | ArrayBuffer, headers: Record<string, string> = {}) {
    const send = () =>
      this.http({
        url: `${this.base}${path}`,
        method,
        headers: {
          Authorization: `Bearer ${this.session.accessToken}`,
          // VaultX toont per toestel welke versie van VaultX Sync het heeft.
          ...(this.clientVersion ? { "X-VaultX-Sync-Version": this.clientVersion } : {}),
          ...headers,
        },
        body,
      });
    let r = await send();
    if (r.status === 401) {
      this.session = await this.refresh(this.session);
      r = await send();
    }
    // Te veel aanvragen (VaultX limiteert per toestel): wachten zoals de server vraagt, hoogstens
    // een minuut per keer, en een paar keer opnieuw proberen. Een grote eerste sync gaat dan trager.
    for (let tries = 0; r.status === 429 && tries < RATE_RETRIES; tries++) {
      let wait = 5;
      try {
        wait = Number(json(r).retry_after) || 5;
      } catch {
        // geen JSON: standaardwachttijd
      }
      const seconds = Math.min(60, Math.max(1, Math.ceil(wait)));
      try {
        this.onWait?.(seconds, tries + 1);
      } catch {
        // tonen mag de sync nooit breken
      }
      await this.sleep(seconds * 1000);
      r = await send();
    }
    if (r.status >= 400 && r.status !== 409) throw new VaultXError(errorText(r), r.status);
    return r;
  }

  private async open(e: EncryptedNote): Promise<RemoteNote> {
    const raw = JSON.parse(await decryptText(e.content, this.session.key)) as Partial<Doc> & { id?: string };
    // Het id zit versleuteld in de inhoud: de server kan twee notities niet ongemerkt omwisselen.
    if (raw.id !== undefined && raw.id !== e.id) throw new VaultXError("Notitie hoort bij een ander id");
    return {
      id: e.id,
      revision: e.revision,
      deleted: e.deleted_at !== null,
      doc: {
        title: typeof raw.title === "string" ? raw.title : "Naamloos",
        folder: typeof raw.folder === "string" ? raw.folder : "",
        body: typeof raw.body === "string" ? raw.body : "",
        pinned: raw.pinned === true,
        ...(raw.kind === "canvas" ? { kind: "canvas" as const } : {}),
      },
    };
  }

  private seal(doc: Doc, id: string): Promise<string> {
    const payload = { v: 1, title: doc.title, folder: doc.folder, body: doc.body, pinned: doc.pinned, ...(doc.kind ? { kind: doc.kind } : {}), id };
    return encryptText(JSON.stringify(payload), this.session.key);
  }

  /** De cache, leeg voor een andere server. */
  private current(): RemoteCache {
    if (this.cache.base !== this.base) this.cache.reset(this.base);
    return this.cache;
  }

  /** Ontsleutelt enkel wat nieuw of anders is; revisie en prullenbak komen altijd van de server. */
  private async remember(into: Map<string, CachedNote>, known: Map<string, CachedNote>, notes: EncryptedNote[]) {
    const opened = await Promise.all(
      notes.map(async (e) => {
        const old = known.get(e.id);
        const doc = old && old.content === e.content ? old.doc : (await this.open(e)).doc;
        return { id: e.id, entry: { content: e.content, doc, revision: e.revision, deleted: e.deleted_at !== null } };
      }),
    );
    for (const { id, entry } of opened) into.set(id, entry);
  }

  private notesOf(cache: RemoteCache): RemoteNote[] {
    return [...cache.notes].map(([id, n]) => ({ id, revision: n.revision, deleted: n.deleted, doc: n.doc }));
  }

  /** Backlog 224: bij VaultX met /changes enkel wat veranderde sinds de vorige sync (de rest kent de
   * cache al); bij een oudere VaultX de hele lijst. De engine krijgt altijd alle notities. */
  async listNotes(): Promise<RemoteNote[]> {
    const c = this.current();
    let missing = false;
    if (!c.legacy) {
      let r: HttpResponse | undefined;
      try {
        r = await this.call("GET", `/changes${c.cursor ? `?since=${encodeURIComponent(c.cursor)}` : ""}`);
      } catch (err) {
        const status = err instanceof VaultXError ? err.status : 0;
        if (status === 422 && c.cursor) {
          // VaultX aanvaardt de cursor niet (meer): opnieuw alles.
          c.cursor = undefined;
          return this.listNotes();
        }
        // 405/404: een oudere VaultX kent /changes niet. Staat de kluis uit (ook 404), dan faalt de
        // hele lijst hieronder met de uitleg van VaultX.
        if (status !== 404 && status !== 405) throw err;
        missing = true;
      }
      const body = r ? changesBody(r.text) : null;
      if (body) {
        const next = body.full ? new Map<string, CachedNote>() : new Map(c.notes);
        for (const id of body.deleted) next.delete(id);
        await this.remember(next, c.notes, body.notes);
        c.notes = next;
        c.cursor = body.cursor;
        return this.notesOf(c);
      }
      c.cursor = undefined; // onverwacht antwoord (bv. van een proxy): deze keer de hele lijst
    }
    const r = await this.call("GET", "");
    const next = new Map<string, CachedNote>();
    await this.remember(next, c.notes, JSON.parse(r.text) as EncryptedNote[]);
    c.notes = next;
    if (missing) c.legacy = true;
    return this.notesOf(c);
  }

  async createNote(doc: Doc) {
    const id = globalThis.crypto.randomUUID();
    const r = await this.call("POST", "", JSON.stringify({ id, content: await this.seal(doc, id) }), {
      "Content-Type": "application/json",
    });
    const out = JSON.parse(r.text) as EncryptedNote;
    return { id: out.id, revision: out.revision };
  }

  async updateNote(id: string, doc: Doc, baseRevision: number): Promise<UpdateResult> {
    const r = await this.call(
      "PUT",
      `/${id}`,
      JSON.stringify({ content: await this.seal(doc, id), base_revision: baseRevision }),
      { "Content-Type": "application/json" },
    );
    if (r.status === 409) return { conflict: await this.open((JSON.parse(r.text) as { current: EncryptedNote }).current) };
    return { revision: (JSON.parse(r.text) as EncryptedNote).revision };
  }

  async trashNote(id: string) {
    await this.call("POST", `/${id}/trash`);
  }

  /** Met de ETag van de vorige keer: 304 = niets veranderd. Gekende namen niet opnieuw ontsleutelen. */
  async listFiles(): Promise<RemoteFile[]> {
    const c = this.current();
    const r = await this.call("GET", "/files", undefined, c.filesTag ? { "If-None-Match": c.filesTag } : {});
    if (r.status === 304 && c.filesTag) return [...c.files].map(([id, f]) => ({ id, path: f.path }));
    const files = (JSON.parse(r.text) as { files: { id: string; name: string }[] }).files;
    const opened = await Promise.all(
      files.map(async (f) => {
        const old = c.files.get(f.id);
        const path = old && old.name === f.name ? old.path : await decryptText(f.name, this.session.key);
        return [f.id, { name: f.name, path }] as const;
      }),
    );
    c.files = new Map(opened);
    c.filesTag = lowerHeaders(r.headers).etag || undefined;
    return opened.map(([id, f]) => ({ id, path: f.path }));
  }

  async uploadFile(path: string, data: Uint8Array): Promise<string> {
    const blob = await encryptBytes(new Uint8Array(data), this.session.key);
    const r = await this.call("POST", "/files", blob.buffer.slice(blob.byteOffset, blob.byteOffset + blob.byteLength), {
      "Content-Type": "application/octet-stream",
      "X-VaultX-File-Name": await encryptText(path, this.session.key),
    });
    return (JSON.parse(r.text) as { id: string }).id;
  }

  async downloadFile(id: string): Promise<Uint8Array> {
    const r = await this.call("GET", `/files/${id}`);
    return decryptBytes(new Uint8Array(r.bytes), this.session.key);
  }

  async deleteFile(id: string) {
    await this.call("DELETE", `/files/${id}`);
  }
}

export async function refreshSession(http: Http, server: string, s: Session): Promise<Session> {
  if (!s.credentials.refreshToken) throw new VaultXError("Opnieuw ontgrendelen nodig", 401);
  const r = await http({
    url: `${server.replace(/\/+$/, "")}/identity/connect/token`,
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: form({ grant_type: "refresh_token", client_id: "desktop", refresh_token: s.credentials.refreshToken }),
  });
  // VaultX kent dit toestel niet meer: na een nieuw master password, een nieuwe sleutel voor de kluis
  // (sleutelrotatie), "Overal afmelden" of na 30 dagen niet gebruikt. Opnieuw ontgrendelen meldt aan.
  if (r.status !== 200)
    throw new VaultXError(
      "je bent afgemeld (nieuw master password, nieuwe sleutel voor je kluis of Overal afmelden). Ontgrendel opnieuw",
      401,
    );
  const body = json(r);
  return {
    ...s,
    accessToken: String(body.access_token),
    credentials: { ...s.credentials, refreshToken: body.refresh_token ? String(body.refresh_token) : s.credentials.refreshToken },
  };
}
