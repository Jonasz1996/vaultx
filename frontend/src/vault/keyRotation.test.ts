import { beforeAll, describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import {
  createVaultKeys,
  decryptBytes,
  decryptText,
  decryptToBytes,
  deriveLogin,
  encryptBytes,
  encryptFromBytes,
  encryptText,
  importSymmetricKey,
  openOrgKeyRaw,
  openPrivateKey,
  openUserKey,
  publicKeyFingerprint,
  type UnlockParams,
  type UserKey,
} from "./crypto";
import { KINDS, ROTATION_BASE, RotationError, rotateVaultKey, type RotationHttp, type RotationKind } from "./keyRotation";

const UPLOAD = "/api/v1/me/notes/key-rotation";
const OLD_PW = "oud wachtwoord";
const NEW_PW = "nieuw wachtwoord";
const params = (salt: string): UnlockParams => ({ salt, kdf: 0, iterations: 600_000 });
const next = { kdf: 0, iterations: 600_000 };

type Row = Record<string, unknown> & { id: string; stamp: string };
interface State {
  account: { hash: string; user_key: string; private_key: string };
  rows: Record<RotationKind, Row[]>;
  blobs: Record<string, Uint8Array<ArrayBuffer>>;
}

const COLUMNS: Record<RotationKind, string[]> = {
  cipher: ["data"],
  cipher_version: ["data"],
  attachment: ["key", "file_name"],
  folder: ["name"],
  send: ["key"],
  emergency: ["key_encrypted"],
  note: ["content"],
  note_version: ["content"],
  note_file: ["name"],
  config: ["content"],
  config_version: ["content"],
  profile: ["data"],
};

/** Een nagebootste server met het protocol van backlog 202 (klaarzetten, 409 bij wat ontbreekt). */
class FakeServer implements RotationHttp {
  staged = new Map<string, { stamp: string; values: Record<string, unknown>; blob?: Uint8Array<ArrayBuffer> }>();
  deleted: string[] = [];
  commits = 0;
  committed = false;
  beforeCommit: ((s: FakeServer) => void) | null = null;
  commitFails: "network" | null = null;
  statusFails = false;

  constructor(public state: State) {}

  private pending(kind: RotationKind) {
    return this.state.rows[kind].filter((r) => {
      const s = this.staged.get(`${kind}:${r.id}`);
      return !s || s.stamp !== r.stamp;
    });
  }

  async get<T>(path: string, query?: Record<string, string | number | undefined>): Promise<T> {
    if (path === ROTATION_BASE) {
      if (this.statusFails) throw new TypeError("Failed to fetch");
      const last = this.committed ? { id: "rot-1", status: "done", counts: {} } : null;
      return { key_generation: this.committed ? 2 : 1, active: null, last, blockers: [] } as T;
    }
    expect(path).toBe(`${ROTATION_BASE}/rot-1/rows`);
    const kind = query!.kind as RotationKind;
    const after = query!.after as string | undefined;
    const limit = Number(query!.limit);
    const rows = this.pending(kind)
      .filter((r) => !after || r.id > after)
      .sort((a, b) => a.id.localeCompare(b.id))
      .slice(0, limit)
      .map((r) => structuredClone(r));
    return { kind, rows, next: rows.length === limit ? rows[rows.length - 1].id : null } as T;
  }

  async post<T>(path: string, body: unknown): Promise<T> {
    const b = body as Record<string, unknown>;
    if (path === ROTATION_BASE) {
      if (b.master_password_hash !== this.state.account.hash) throw new ApiError(422, "invalid", "Master password onjuist");
      const counts = Object.fromEntries(KINDS.map((k) => [k, this.state.rows[k].length]));
      return { id: "rot-1", status: "staging", counts, ...this.state.account } as T;
    }
    expect(path).toBe(`${ROTATION_BASE}/rot-1/commit`);
    this.commits++;
    this.beforeCommit?.(this);
    expect(b.current_master_password_hash).toBe(this.state.account.hash);
    const missing = KINDS.filter((k) => this.pending(k).length);
    if (missing.length) throw new ApiError(409, "key_rotation_incomplete", `Nog ${missing.join(", ")}`);
    for (const kind of KINDS)
      for (const row of this.state.rows[kind]) {
        const s = this.staged.get(`${kind}:${row.id}`)!;
        Object.assign(row, s.values);
        if (s.blob) this.state.blobs[row.id] = s.blob;
      }
    this.state.account = {
      hash: String(b.master_password_hash),
      user_key: String(b.user_key),
      private_key: String(b.private_key),
    };
    this.committed = true;
    if (this.commitFails === "network") throw new TypeError("Failed to fetch");
    return { id: "rot-1", status: "done", counts: {} } as T;
  }

  async put<T>(path: string, body: unknown): Promise<T> {
    expect(path).toBe(`${UPLOAD}/rot-1/rows`);
    const { kind, rows } = body as { kind: RotationKind; rows: { id: string; stamp: string; values: Record<string, unknown> }[] };
    for (const r of rows) {
      expect(Object.keys(r.values).sort()).toEqual([...COLUMNS[kind]].sort());
      this.staged.set(`${kind}:${r.id}`, { stamp: r.stamp, values: r.values });
    }
    return { staged: rows.length } as T;
  }

  async del(path: string) {
    this.deleted.push(path);
    return { result: "cancelled" };
  }

  async getBytes(path: string) {
    const id = /\/files\/([^?]+)/.exec(path)![1];
    return this.state.blobs[id].slice();
  }

  async putBytes(path: string, data: Uint8Array<ArrayBuffer>, headers: Record<string, string>) {
    const id = new RegExp(`^${UPLOAD}/rot-1/files/(.+)$`).exec(path)![1];
    this.staged.set(`note_file:${id}`, { stamp: "", values: { name: headers["X-VaultX-File-Name"] }, blob: data });
  }
}

let base: State;
let oldKey: UserKey;
let bobPrivate: CryptoKey;
let cipherKeyRaw: Uint8Array<ArrayBuffer>;
let pkcs8: Uint8Array<ArrayBuffer>;

const id = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`;
const row = (n: number, fields: Record<string, unknown>, stamp = ""): Row => ({ id: id(n), stamp, ...fields });

beforeAll(async () => {
  const jonas = await createVaultKeys("jonas@example.com", OLD_PW);
  const bob = await createVaultKeys("bob@example.com", "bob");
  const login = await deriveLogin(params(jonas.salt), OLD_PW);
  oldKey = await openUserKey(login.masterKey, jonas.user_key);
  const bobLogin = await deriveLogin(params(bob.salt), "bob");
  bobPrivate = await openPrivateKey(bob.private_key, await openUserKey(bobLogin.masterKey, bob.user_key));
  pkcs8 = await decryptToBytes(jonas.private_key, oldKey);

  cipherKeyRaw = crypto.getRandomValues(new Uint8Array(64));
  const cipherKey = await importSymmetricKey(cipherKeyRaw.slice());
  const other = await importSymmetricKey(crypto.getRandomValues(new Uint8Array(64)));
  const e = (t: string) => encryptText(t, oldKey);
  const item = async (name: string) => ({
    name: await e(name),
    notes: null,
    login: { username: await e("admin"), password: await e("pw"), uris: [{ uri: await e("https://grafana.example.com"), match: null }] },
    fields: [{ name: await e("veld"), value: await e("waarde"), type: 0 }],
    passwordHistory: [{ password: await e("oud"), lastUsedDate: "2026-12-01T10:00:00Z" }],
  });
  const keyed = {
    key: await encryptFromBytes(cipherKeyRaw.slice(), oldKey),
    name: await encryptText("Met eigen sleutel", cipherKey),
    login: { password: await encryptText("geheim", cipherKey) },
  };
  const bobFp = await publicKeyFingerprint(bob.public_key);
  base = {
    account: { hash: login.loginHash, user_key: jonas.user_key, private_key: jonas.private_key },
    rows: {
      cipher: [row(1, { data: await item("Grafana") }, "1"), row(2, { data: keyed }, "2")],
      cipher_version: [{ id: "7", stamp: "", data: await item("Grafana (oud)"), cipher_id: id(1) }],
      attachment: [
        row(3, { key: await e("bijlagesleutel"), file_name: await e("backup.tar"), cipher_id: id(1) }),
        row(4, { key: await encryptText("k", cipherKey), file_name: await encryptText("a.txt", cipherKey), cipher_id: id(2) }),
      ],
      folder: [row(5, { name: await e("Infra") }, "5")],
      send: [row(6, { key: await e("sendsleutel") }, "6")],
      emergency: [
        row(7, { key_encrypted: "4.b3Vk", grantee_public_key: bob.public_key, grantee_key_fingerprint: bobFp }, bobFp),
        row(8, { key_encrypted: "4.YW5kZXJz", grantee_public_key: bob.public_key, grantee_key_fingerprint: "ff".repeat(32) }, "ff".repeat(32)),
      ],
      note: [row(9, { content: await e("Wifi: geheim") }, "1"), row(10, { content: await encryptText("onleesbaar", other) }, "1")],
      note_version: [row(11, { content: await e("Wifi: eerste"), note_id: id(9) })],
      note_file: [row(12, { name: await e("schema.png"), size: 0 })],
      config: [row(13, { content: await e('{"body":"x"}') }, "1")],
      config_version: [row(14, { content: await e('{"body":"oud"}'), file_id: id(13) })],
      profile: [row(15, { data: await e('{"bar":[]}'), section: "bladwijzers" })],
    },
    blobs: { [id(12)]: await encryptBytes(new TextEncoder().encode("PNG-inhoud"), oldKey) },
  };
});

async function newKey(state: State, password = NEW_PW): Promise<UserKey> {
  const { masterKey, loginHash } = await deriveLogin(params("jonas@example.com"), password);
  expect(state.account.hash).toBe(loginHash);
  return openUserKey(masterKey, state.account.user_key);
}

describe("sleutelrotatie in de webkluis", () => {
  it("versleutelt alles opnieuw, controleert het en vervangt in één keer", async () => {
    const server = new FakeServer(structuredClone(base));
    const seen: string[] = [];
    const result = await rotateVaultKey({
      params: params("jonas@example.com"),
      currentPassword: OLD_PW,
      newPassword: NEW_PW,
      next,
      http: server,
      onProgress: (p) => p.kind && !seen.includes(p.kind) && seen.push(p.kind),
    });
    expect(result.rotation.status).toBe("done");
    expect(seen).toEqual([...KINDS]);
    expect(result.unreadable).toEqual({ note: 1 });
    expect(result.emergencyKept).toBe(1);
    expect(server.deleted).toEqual([]);

    const s = server.state;
    const key = await newKey(s);
    const d = (v: unknown) => decryptText(String(v), key);
    // De oude sleutel opent niets meer.
    await expect(decryptText(String(s.rows.folder[0].name), oldKey)).rejects.toThrow();

    const item = s.rows.cipher[0].data as Record<string, any>;
    expect(await d(item.name)).toBe("Grafana");
    expect(await d(item.login.password)).toBe("pw");
    expect(await d(item.login.uris[0].uri)).toBe("https://grafana.example.com");
    expect(item.login.uris[0].match).toBeNull();
    expect(await d(item.fields[0].value)).toBe("waarde");
    expect(await d(item.passwordHistory[0].password)).toBe("oud");
    expect(item.passwordHistory[0].lastUsedDate).toBe("2026-12-01T10:00:00Z");
    expect(await d((s.rows.cipher_version[0].data as Record<string, string>).name)).toBe("Grafana (oud)");

    // Item met eigen sleutel: enkel die sleutel is opnieuw ingepakt, de velden zijn onaangeroerd.
    const keyed = s.rows.cipher[1].data as Record<string, any>;
    const before = base.rows.cipher[1].data as Record<string, any>;
    expect(keyed.name).toBe(before.name);
    expect(keyed.key).not.toBe(before.key);
    const cipherKey = await importSymmetricKey(await decryptToBytes(keyed.key, key));
    expect(await decryptText(keyed.name, cipherKey)).toBe("Met eigen sleutel");
    expect(s.rows.attachment[1]).toEqual(base.rows.attachment[1]);

    expect(await d(s.rows.attachment[0].key)).toBe("bijlagesleutel");
    expect(await d(s.rows.attachment[0].file_name)).toBe("backup.tar");
    expect(await d(s.rows.folder[0].name)).toBe("Infra");
    expect(await d(s.rows.send[0].key)).toBe("sendsleutel");
    expect(await d(s.rows.note[0].content)).toBe("Wifi: geheim");
    expect(s.rows.note[1].content).toBe(base.rows.note[1].content);
    expect(await d(s.rows.note_version[0].content)).toBe("Wifi: eerste");
    expect(await d(s.rows.note_file[0].name)).toBe("schema.png");
    expect(new TextDecoder().decode(await decryptBytes(s.blobs[id(12)], key))).toBe("PNG-inhoud");
    expect(await d(s.rows.config[0].content)).toBe('{"body":"x"}');
    expect(await d(s.rows.config_version[0].content)).toBe('{"body":"oud"}');
    expect(await d(s.rows.profile[0].data)).toBe('{"bar":[]}');

    // Noodtoegang: Bob opent met zijn private key de nieuwe sleutel; een gewijzigde sleutel blijft zoals hij was.
    const forBob = await importSymmetricKey(await openOrgKeyRaw(String(s.rows.emergency[0].key_encrypted), bobPrivate));
    expect(await decryptText(String(s.rows.folder[0].name), forBob)).toBe("Infra");
    expect(s.rows.emergency[1].key_encrypted).toBe("4.YW5kZXJz");

    // Hetzelfde sleutelpaar, nu versleuteld met de nieuwe user key.
    expect(await decryptToBytes(s.account.private_key, key)).toEqual(pkcs8);
  });

  it("zet opnieuw klaar wat intussen wijzigde en houdt het master password als je dat wil", async () => {
    const server = new FakeServer(structuredClone(base));
    // Een andere app bewaart een notitie terwijl de browser klaarzet (vlak voor het eerste vervangen).
    const content = await encryptText("Wifi: gewijzigd", oldKey);
    server.beforeCommit = (srv) => {
      if (srv.commits === 1) Object.assign(srv.state.rows.note[0], { content, stamp: "2" });
    };
    const result = await rotateVaultKey({
      params: params("jonas@example.com"),
      currentPassword: OLD_PW,
      newPassword: OLD_PW,
      next,
      http: server,
    });
    expect(result.rotation.status).toBe("done");
    expect(server.commits).toBe(2);
    const key = await newKey(server.state, OLD_PW);
    expect(await decryptText(String(server.state.rows.note[0].content), key)).toBe("Wifi: gewijzigd");
  });

  it("breekt af bij een heel oud versleutelingsformaat en wijzigt niets", async () => {
    const state = structuredClone(base);
    (state.rows.cipher[0].data as Record<string, unknown>).notes = "0.YWJjZA==|ZWZnaA==";
    const server = new FakeServer(state);
    await expect(
      rotateVaultKey({ params: params("jonas@example.com"), currentPassword: OLD_PW, newPassword: NEW_PW, next, http: server }),
    ).rejects.toThrow(RotationError);
    expect(server.commits).toBe(0);
    expect(server.deleted).toEqual([`${ROTATION_BASE}/rot-1`]);
    expect(server.state.account).toEqual(base.account);
  });

  it("fout master password: er start niets", async () => {
    const server = new FakeServer(structuredClone(base));
    await expect(
      rotateVaultKey({ params: params("jonas@example.com"), currentPassword: "fout", newPassword: NEW_PW, next, http: server }),
    ).rejects.toThrow(/onjuist/);
    expect(server.deleted).toEqual([]);
  });

  it("geen antwoord op vervangen: lukte het toch, dan is dat geen fout", async () => {
    const server = new FakeServer(structuredClone(base));
    server.commitFails = "network";
    const result = await rotateVaultKey({
      params: params("jonas@example.com"),
      currentPassword: OLD_PW,
      newPassword: NEW_PW,
      next,
      http: server,
    });
    expect(result.rotation.status).toBe("done");
    expect(server.deleted).toEqual([]);

    // Ook de stand opvragen lukt niet: niets afbreken (de back-up mag niet weg).
    const lost = new FakeServer(structuredClone(base));
    lost.commitFails = "network";
    lost.statusFails = true;
    await expect(
      rotateVaultKey({ params: params("jonas@example.com"), currentPassword: OLD_PW, newPassword: NEW_PW, next, http: lost }),
    ).rejects.toThrow(/fetch/);
    expect(lost.deleted).toEqual([]);
  });
});
