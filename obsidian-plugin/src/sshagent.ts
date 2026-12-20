/// <reference types="node" />
// Het SSH-agentprotocol (draft-miller-ssh-agent) voor vaultx-ssh-agent (backlog 118): de sleutels
// uit de kluis enkel in het geheugen, aangeboden aan ssh, git en scp via SSH_AUTH_SOCK. Sleutels
// toevoegen of verwijderen via de agent kan niet: ze komen enkel uit de kluis.

import { type KeyObject, sign } from "node:crypto";
import { chmod, lstat, mkdir, unlink } from "node:fs/promises";
import { type Server, type Socket, connect, createServer } from "node:net";
import { dirname } from "node:path";
import { type SshKeyType, Writer } from "../../frontend/src/vault/sshkeys";
import { pt } from "./texts";

export const MSG = {
  FAILURE: 5,
  SUCCESS: 6,
  REQUEST_IDENTITIES: 11,
  IDENTITIES_ANSWER: 12,
  SIGN_REQUEST: 13,
  SIGN_RESPONSE: 14,
} as const;

/** Grootste bericht dat de agent aanneemt (OpenSSH zelf: 256 KiB). */
const MAX_MESSAGE = 256 * 1024;

const RSA_SHA2_256 = 2;
const RSA_SHA2_512 = 4;

export interface AgentKey {
  itemId: string;
  /** De naam van het kluisitem: zo toont `ssh-add -l` de sleutel. */
  comment: string;
  type: SshKeyType;
  blob: Uint8Array;
  fingerprint: string;
  key: KeyObject;
}

export interface SignEvent {
  key: AgentKey;
  /** Gebruiker bij een SSH-login, of de namespace van een SSHSIG-handtekening (git, file …). */
  what: { user: string } | { namespace: string } | null;
}

/** De sleutels van de agent; leeg na vergrendelen. */
export class KeyStore {
  private list: AgentKey[] = [];

  get keys(): readonly AgentKey[] {
    return this.list;
  }

  replace(keys: AgentKey[]): void {
    this.list = [...keys];
  }

  clear(): void {
    this.list = [];
  }

  find(blob: Uint8Array): AgentKey | undefined {
    return this.list.find((k) => k.blob.length === blob.length && k.blob.every((b, i) => b === blob[i]));
  }
}

class Cursor {
  private at = 0;
  constructor(private readonly buf: Uint8Array) {}

  byte(): number {
    if (this.at >= this.buf.length) throw new Error("kort");
    return this.buf[this.at++];
  }

  uint32(): number {
    if (this.at + 4 > this.buf.length) throw new Error("kort");
    const b = this.buf;
    const v = ((b[this.at] << 24) | (b[this.at + 1] << 16) | (b[this.at + 2] << 8) | b[this.at + 3]) >>> 0;
    this.at += 4;
    return v;
  }

  string(): Uint8Array {
    const n = this.uint32();
    if (this.at + n > this.buf.length) throw new Error("kort");
    const out = this.buf.subarray(this.at, this.at + n);
    this.at += n;
    return out;
  }

  text(): string {
    return new TextDecoder().decode(this.string());
  }

  get done(): boolean {
    return this.at === this.buf.length;
  }
}

const copy = (b: Uint8Array) => new Uint8Array(b);

/** De handtekening in het SSH-formaat: string algoritme || string handtekening. */
export function signWith(k: AgentKey, data: Uint8Array, flags: number): Uint8Array {
  if (k.type === "ssh-ed25519") return new Writer().string("ssh-ed25519").string(copy(sign(null, data, k.key))).out();
  if (k.type === "ssh-rsa") {
    const [alg, hash] =
      flags & RSA_SHA2_512 ? ["rsa-sha2-512", "sha512"] : flags & RSA_SHA2_256 ? ["rsa-sha2-256", "sha256"] : ["ssh-rsa", "sha1"];
    return new Writer().string(alg).string(copy(sign(hash, data, k.key))).out();
  }
  const hash = { "ecdsa-sha2-nistp256": "sha256", "ecdsa-sha2-nistp384": "sha384", "ecdsa-sha2-nistp521": "sha512" }[k.type];
  const raw = sign(hash, data, { key: k.key, dsaEncoding: "ieee-p1363" });
  const half = raw.length / 2;
  const rs = new Writer().mpint(copy(raw.subarray(0, half))).mpint(copy(raw.subarray(half))).out();
  return new Writer().string(k.type).string(rs).out();
}

/** Wat er ondertekend wordt, voor het logboek: een SSH-login (gebruiker) of een SSHSIG (namespace). */
export function describeSignData(data: Uint8Array): SignEvent["what"] {
  try {
    const magic = new TextDecoder().decode(data.subarray(0, 6));
    if (magic === "SSHSIG") return { namespace: new Cursor(data.subarray(6)).text() };
    const c = new Cursor(data);
    c.string(); // sessie-id
    if (c.byte() !== 50) return null; // SSH_MSG_USERAUTH_REQUEST
    return { user: c.text() };
  } catch {
    return null;
  }
}

/** Eén bericht van een client beantwoorden (zonder de lengte ervoor). */
export function handleMessage(msg: Uint8Array, store: KeyStore, onSign?: (e: SignEvent) => void): Uint8Array {
  const failure = new Uint8Array([MSG.FAILURE]);
  if (!msg.length) return failure;
  try {
    const c = new Cursor(msg.subarray(1));
    switch (msg[0]) {
      case MSG.REQUEST_IDENTITIES: {
        const w = new Writer().raw(new Uint8Array([MSG.IDENTITIES_ANSWER])).uint32(store.keys.length);
        for (const k of store.keys) w.string(copy(k.blob)).string(k.comment);
        return w.out();
      }
      case MSG.SIGN_REQUEST: {
        const blob = c.string();
        const data = c.string();
        const flags = c.uint32();
        const key = store.find(blob);
        if (!key) return failure;
        const signature = signWith(key, data, flags);
        onSign?.({ key, what: describeSignData(data) });
        return new Writer().raw(new Uint8Array([MSG.SIGN_RESPONSE])).string(signature).out();
      }
      default:
        // Toevoegen, verwijderen, vergrendelen met ssh-add en extensies: de sleutels komen enkel uit de kluis.
        return failure;
    }
  } catch {
    return failure;
  }
}

/** Berichten uit een stroom halen (uint32 lengte + inhoud) en beantwoorden. */
export function attach(socket: Socket, store: KeyStore, onSign?: (e: SignEvent) => void): void {
  let pending = Buffer.alloc(0);
  socket.on("data", (chunk: Buffer) => {
    pending = Buffer.concat([pending, chunk]);
    while (pending.length >= 4) {
      const len = pending.readUInt32BE(0);
      if (len > MAX_MESSAGE) {
        socket.destroy();
        return;
      }
      if (pending.length < 4 + len) return;
      const reply = handleMessage(new Uint8Array(pending.subarray(4, 4 + len)), store, onSign);
      pending = pending.subarray(4 + len);
      const head = Buffer.alloc(4);
      head.writeUInt32BE(reply.length, 0);
      socket.write(Buffer.concat([head, reply]));
    }
  });
  socket.on("error", () => socket.destroy());
}

function alive(path: string): Promise<boolean> {
  return new Promise((done) => {
    const s = connect(path);
    s.once("connect", () => {
      s.destroy();
      done(true);
    });
    s.once("error", () => done(false));
  });
}

export class AgentInUse extends Error {}

export interface AgentServer {
  path: string;
  /** Stoppen: open verbindingen dicht (ssh houdt ze open zolang een sessie loopt), socket weg. */
  close(): Promise<void>;
}

/**
 * Luisteren op een Unix-socket (alleen voor jou: map 0700, socket 0600) of een named pipe op
 * Windows. Een achtergebleven socket van een gestopte agent wordt opgeruimd.
 */
export async function listen(path: string, store: KeyStore, onSign?: (e: SignEvent) => void): Promise<AgentServer> {
  const pipe = path.startsWith("\\\\");
  if (!pipe) {
    await mkdir(dirname(path), { recursive: true, mode: 0o700 });
    const st = await lstat(path).catch(() => null);
    if (st) {
      if (!st.isSocket()) throw new AgentInUse(pt("sshagent.pathAlreadyExistsAndIs", { path }));
      if (await alive(path)) throw new AgentInUse(pt("sshagent.anAgentIsAlreadyListening", { path }));
      await unlink(path);
    }
  }
  const sockets = new Set<Socket>();
  const server: Server = createServer((socket) => {
    sockets.add(socket);
    socket.once("close", () => sockets.delete(socket));
    attach(socket, store, onSign);
  });
  await new Promise<void>((done, fail) => {
    server.once("error", (err: NodeJS.ErrnoException) =>
      fail(err.code === "EADDRINUSE" ? new AgentInUse(pt("sshagent.somethingIsAlreadyListeningOn", { path })) : err),
    );
    server.listen(path, () => done());
  });
  if (!pipe) await chmod(path, 0o600);
  return {
    path,
    async close() {
      for (const s of sockets) s.destroy();
      await new Promise<void>((done) => server.close(() => done()));
      if (!pipe) await unlink(path).catch(() => undefined);
    },
  };
}
