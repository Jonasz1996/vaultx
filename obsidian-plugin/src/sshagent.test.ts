/// <reference types="node" />
import { spawnSync } from "node:child_process";
import { type KeyObject, createPublicKey, generateKeyPairSync, verify } from "node:crypto";
import { lstat, mkdtemp, rm, writeFile } from "node:fs/promises";
import { type Socket, connect } from "node:net";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { type SshKeyType, Writer, publicBlobOf } from "../../frontend/src/vault/sshkeys";
import {
  type AgentKey,
  AgentInUse,
  KeyStore,
  MSG,
  type SignEvent,
  describeSignData,
  handleMessage,
  listen,
} from "./sshagent";

type Kind = "ed25519" | "rsa" | "P-256" | "P-384" | "P-521";

function makeKey(kind: Kind, comment: string): AgentKey {
  const { privateKey } =
    kind === "ed25519"
      ? generateKeyPairSync("ed25519")
      : kind === "rsa"
        ? generateKeyPairSync("rsa", { modulusLength: 2048 })
        : generateKeyPairSync("ec", { namedCurve: kind });
  const { type, blob } = publicBlobOf(privateKey.export({ format: "jwk" }) as JsonWebKey);
  return { itemId: comment, comment, type, blob, fingerprint: `fp-${comment}`, key: privateKey };
}

class Reader {
  private at = 0;
  constructor(private readonly buf: Uint8Array) {}
  byte(): number {
    return this.buf[this.at++];
  }
  uint32(): number {
    const v = new DataView(this.buf.buffer, this.buf.byteOffset + this.at, 4).getUint32(0);
    this.at += 4;
    return v;
  }
  string(): Uint8Array {
    const n = this.uint32();
    const out = this.buf.slice(this.at, this.at + n);
    this.at += n;
    return out;
  }
  text(): string {
    return new TextDecoder().decode(this.string());
  }
}

const HASH: Record<string, string> = {
  "rsa-sha2-512": "sha512",
  "rsa-sha2-256": "sha256",
  "ssh-rsa": "sha1",
  "ecdsa-sha2-nistp256": "sha256",
  "ecdsa-sha2-nistp384": "sha384",
  "ecdsa-sha2-nistp521": "sha512",
};
const SIZE: Partial<Record<SshKeyType, number>> = {
  "ecdsa-sha2-nistp256": 32,
  "ecdsa-sha2-nistp384": 48,
  "ecdsa-sha2-nistp521": 66,
};

/** Een SIGN_RESPONSE nakijken met de publieke sleutel; geeft het algoritme terug. */
function checkSignature(k: AgentKey, data: Uint8Array, response: Uint8Array): string {
  const r = new Reader(response);
  expect(r.byte()).toBe(MSG.SIGN_RESPONSE);
  const sig = new Reader(r.string());
  const alg = sig.text();
  const raw = sig.string();
  const pub: KeyObject = createPublicKey(k.key);
  if (k.type === "ssh-ed25519") {
    expect(alg).toBe("ssh-ed25519");
    expect(verify(null, data, pub, raw)).toBe(true);
    return alg;
  }
  if (k.type === "ssh-rsa") {
    expect(verify(HASH[alg], data, pub, raw)).toBe(true);
    return alg;
  }
  expect(alg).toBe(k.type);
  const parts = new Reader(raw);
  const size = SIZE[k.type]!;
  const fixed = (v: Uint8Array) => {
    const t = v[0] === 0 ? v.subarray(1) : v;
    expect(t.length).toBeLessThanOrEqual(size);
    const out = new Uint8Array(size);
    out.set(t, size - t.length);
    return out;
  };
  const p1363 = Buffer.concat([fixed(parts.string()), fixed(parts.string())]);
  expect(verify(HASH[alg], data, { key: pub, dsaEncoding: "ieee-p1363" }, p1363)).toBe(true);
  return alg;
}

const signRequest = (k: AgentKey, data: Uint8Array, flags = 0) =>
  new Writer().raw(new Uint8Array([MSG.SIGN_REQUEST])).string(k.blob).string(data).uint32(flags).out();

const userauth = (user: string, k: AgentKey) =>
  new Writer()
    .string(new Uint8Array(32).fill(7))
    .raw(new Uint8Array([50]))
    .string(user)
    .string("ssh-connection")
    .string("publickey")
    .raw(new Uint8Array([1]))
    .string(k.type)
    .string(k.blob)
    .out();

const sshsig = (namespace: string) =>
  new Writer()
    .raw(new TextEncoder().encode("SSHSIG"))
    .string(namespace)
    .string("")
    .string("sha512")
    .string(new Uint8Array(64).fill(1))
    .out();

let keys: AgentKey[];

beforeAll(() => {
  keys = [
    makeKey("ed25519", "Ed"),
    makeKey("rsa", "RSA"),
    makeKey("P-256", "P256"),
    makeKey("P-384", "P384"),
    makeKey("P-521", "P521"),
  ];
});

describe("agentprotocol", () => {
  it("geeft de sleutels met de naam van het item", () => {
    const store = new KeyStore();
    store.replace(keys);
    const r = new Reader(handleMessage(new Uint8Array([MSG.REQUEST_IDENTITIES]), store));
    expect(r.byte()).toBe(MSG.IDENTITIES_ANSWER);
    expect(r.uint32()).toBe(keys.length);
    for (const k of keys) {
      expect(Buffer.from(r.string()).equals(Buffer.from(k.blob))).toBe(true);
      expect(r.text()).toBe(k.comment);
    }
  });

  it("ondertekent met elk sleuteltype, nagekeken met node:crypto", () => {
    const store = new KeyStore();
    store.replace(keys);
    const data = userauth("root", keys[0]);
    for (const k of keys) checkSignature(k, data, handleMessage(signRequest(k, data), store));
  });

  it("kiest het RSA-algoritme volgens de vlaggen", () => {
    const store = new KeyStore();
    const rsa = keys[1];
    store.replace([rsa]);
    const data = sshsig("git");
    expect(checkSignature(rsa, data, handleMessage(signRequest(rsa, data, 4), store))).toBe("rsa-sha2-512");
    expect(checkSignature(rsa, data, handleMessage(signRequest(rsa, data, 2), store))).toBe("rsa-sha2-256");
    expect(checkSignature(rsa, data, handleMessage(signRequest(rsa, data, 0), store))).toBe("ssh-rsa");
  });

  it("meldt elke handtekening met wat er ondertekend werd", () => {
    const store = new KeyStore();
    store.replace(keys);
    const seen: SignEvent[] = [];
    handleMessage(signRequest(keys[0], userauth("deploy", keys[0])), store, (e) => seen.push(e));
    handleMessage(signRequest(keys[2], sshsig("git")), store, (e) => seen.push(e));
    expect(seen.map((e) => [e.key.comment, e.what])).toEqual([
      ["Ed", { user: "deploy" }],
      ["P256", { namespace: "git" }],
    ]);
  });

  it("weigert onbekende sleutels, beheer via ssh-add en kapotte berichten", () => {
    const store = new KeyStore();
    store.replace([keys[0]]);
    const failure = [MSG.FAILURE];
    const other = makeKey("ed25519", "ander");
    expect([...handleMessage(signRequest(other, new Uint8Array([1])), store)]).toEqual(failure);
    for (const code of [17, 18, 19, 22, 23, 25, 27]) {
      expect([...handleMessage(new Uint8Array([code, 0, 0, 0, 0]), store)]).toEqual(failure);
    }
    expect([...handleMessage(new Uint8Array(), store)]).toEqual(failure);
    expect([...handleMessage(signRequest(keys[0], new Uint8Array([1])).subarray(0, 12), store)]).toEqual(failure);
    expect(store.keys).toHaveLength(1);
    store.clear();
    const r = new Reader(handleMessage(new Uint8Array([MSG.REQUEST_IDENTITIES]), store));
    expect(r.byte()).toBe(MSG.IDENTITIES_ANSWER);
    expect(r.uint32()).toBe(0);
  });

  it("leest wat er ondertekend wordt", () => {
    expect(describeSignData(userauth("root", keys[0]))).toEqual({ user: "root" });
    expect(describeSignData(sshsig("file"))).toEqual({ namespace: "file" });
    expect(describeSignData(new Uint8Array([0, 0, 0, 1, 9, 51]))).toBeNull();
    expect(describeSignData(new Uint8Array([1, 2]))).toBeNull();
  });
});

// --------------------------------------------------------------------------- socket

function frame(msg: Uint8Array): Buffer {
  const head = Buffer.alloc(4);
  head.writeUInt32BE(msg.length, 0);
  return Buffer.concat([head, msg]);
}

/** n antwoorden lezen van een verbinding. */
function replies(socket: Socket, n: number): Promise<Uint8Array[]> {
  return new Promise((done, fail) => {
    let buf = Buffer.alloc(0);
    const out: Uint8Array[] = [];
    socket.on("data", (chunk: Buffer) => {
      buf = Buffer.concat([buf, chunk]);
      while (buf.length >= 4 && buf.length >= 4 + buf.readUInt32BE(0)) {
        const len = buf.readUInt32BE(0);
        out.push(new Uint8Array(buf.subarray(4, 4 + len)));
        buf = buf.subarray(4 + len);
      }
      if (out.length >= n) done(out);
    });
    socket.on("error", fail);
  });
}

const connected = (path: string) =>
  new Promise<Socket>((done, fail) => {
    const s = connect(path, () => done(s));
    s.once("error", fail);
  });

describe.skipIf(process.platform === "win32")("Unix-socket", () => {
  let dir: string;

  beforeAll(async () => {
    dir = await mkdtemp(join(tmpdir(), "vaultx-agent-"));
  });

  afterAll(async () => {
    await rm(dir, { recursive: true, force: true });
  });

  it("beantwoordt berichten die samen of in stukken binnenkomen, enkel voor jou leesbaar", async () => {
    const store = new KeyStore();
    store.replace(keys);
    const path = join(dir, "agent.sock");
    const server = await listen(path, store);
    expect((await lstat(path)).mode & 0o777).toBe(0o600);
    const s = await connected(path);
    const data = sshsig("git");
    const both = Buffer.concat([frame(new Uint8Array([MSG.REQUEST_IDENTITIES])), frame(signRequest(keys[3], data))]);
    const answers = replies(s, 2);
    s.write(both.subarray(0, 3));
    await new Promise((r) => setTimeout(r, 20));
    s.write(both.subarray(3));
    const [ids, sig] = await answers;
    expect(ids[0]).toBe(MSG.IDENTITIES_ANSWER);
    checkSignature(keys[3], data, sig);

    // Een tweede agent op dezelfde plaats: duidelijke fout, de eerste blijft werken.
    await expect(listen(path, store)).rejects.toBeInstanceOf(AgentInUse);

    // Stoppen sluit ook open verbindingen (ssh houdt ze open zolang de sessie loopt).
    const closed = new Promise((r) => s.once("close", r));
    await server.close();
    await closed;
    await expect(lstat(path)).rejects.toThrow();
  });

  it("verbreekt de verbinding bij een te groot bericht", async () => {
    const server = await listen(join(dir, "groot.sock"), new KeyStore());
    const s = await connected(join(dir, "groot.sock"));
    const closed = new Promise((r) => s.once("close", r));
    const head = Buffer.alloc(4);
    head.writeUInt32BE(300 * 1024, 0);
    s.write(head);
    await closed;
    await server.close();
  });

  it("ruimt een achtergebleven socket op, maar geen gewoon bestand", async () => {
    const stale = join(dir, "oud.sock");
    const child = spawnSync(process.execPath, [
      "-e",
      `require("node:net").createServer().listen(${JSON.stringify(stale)}, () => process.kill(process.pid, "SIGKILL"))`,
    ]);
    expect(child.signal).toBe("SIGKILL");
    expect((await lstat(stale)).isSocket()).toBe(true);
    const server = await listen(stale, new KeyStore());
    const s = await connected(stale);
    s.destroy();
    await server.close();

    const file = join(dir, "bestand");
    await writeFile(file, "x");
    await expect(listen(file, new KeyStore())).rejects.toThrow(/geen socket/);
  });
});
