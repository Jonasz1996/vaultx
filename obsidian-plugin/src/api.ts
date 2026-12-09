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

/** Hoe vaak VaultX Sync na een 429 opnieuw probeert, per aanvraag. */
export const RATE_RETRIES = 5;

/** Notitie-API van VaultX met versleuteling in de client (zelfde formaat als de webinterface). */
export class VaultXRemote implements Remote {
  private base: string;
  /** Vóór elke wachttijd na een 429 (seconden, poging 1..RATE_RETRIES): Obsidian of de CLI toont dat
   * de sync wacht, in plaats van stil tot een minuut te blijven staan. */
  onWait?: (seconds: number, attempt: number) => void;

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

  async listNotes(): Promise<RemoteNote[]> {
    const r = await this.call("GET", "");
    return Promise.all((JSON.parse(r.text) as EncryptedNote[]).map((e) => this.open(e)));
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

  async listFiles(): Promise<RemoteFile[]> {
    const r = await this.call("GET", "/files");
    const files = (JSON.parse(r.text) as { files: { id: string; name: string }[] }).files;
    return Promise.all(files.map(async (f) => ({ id: f.id, path: await decryptText(f.name, this.session.key) })));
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
