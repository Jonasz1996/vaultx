import { describe, expect, it } from "vitest";
import { type HttpRequest, type HttpResponse, type Session, VaultXError, VaultXRemote, refreshSession } from "./api";

const session = { key: {} as Session["key"], accessToken: "t", credentials: { deviceId: "d" } } as Session;
const reply = (status: number, body: unknown): HttpResponse => ({
  status,
  text: JSON.stringify(body),
  bytes: new ArrayBuffer(0),
});

describe("VaultXRemote: te veel aanvragen (429)", () => {
  it("wacht zoals de server vraagt en probeert opnieuw", async () => {
    const answers = [reply(429, { retry_after: 7 }), reply(429, { retry_after: 500 }), reply(200, [])];
    const seen: HttpRequest[] = [];
    const waits: number[] = [];
    const remote = new VaultXRemote(
      async (req) => {
        seen.push(req);
        return answers.shift()!;
      },
      "https://vaultx.test/",
      session,
      async (s) => s,
      "0.2.1",
      async (ms) => {
        waits.push(ms);
      },
    );
    const shown: [number, number][] = [];
    remote.onWait = (seconds, attempt) => shown.push([seconds, attempt]);
    expect(await remote.listNotes()).toEqual([]);
    expect(seen).toHaveLength(3);
    expect(waits).toEqual([7000, 60000]); // hoogstens een minuut per keer
    // Backlog 126: de app of CLI hoort vóór elke wachttijd hoe lang (en de hoeveelste poging).
    expect(shown).toEqual([
      [7, 1],
      [60, 2],
    ]);
  });

  it("een fout bij het tonen breekt de sync niet", async () => {
    const answers = [reply(429, { retry_after: 2.5 }), reply(200, [])];
    const waits: number[] = [];
    const remote = new VaultXRemote(
      async () => answers.shift()!,
      "https://vaultx.test",
      session,
      async (s) => s,
      undefined,
      async (ms) => {
        waits.push(ms);
      },
    );
    remote.onWait = () => {
      throw new Error("venster dicht");
    };
    expect(await remote.listNotes()).toEqual([]);
    expect(waits).toEqual([3000]); // naar boven afgerond op hele seconden
  });

  it("geeft na enkele pogingen een duidelijke fout", async () => {
    const remote = new VaultXRemote(
      async () => reply(429, { detail: "Te veel aanvragen van dit toestel", retry_after: 1 }),
      "https://vaultx.test",
      session,
      async (s) => s,
      undefined,
      async () => {},
    );
    await expect(remote.listNotes()).rejects.toThrow(VaultXError);
    await expect(remote.listNotes()).rejects.toThrow("Te veel aanvragen");
  });
});

describe("afgemeld door VaultX (backlog 204)", () => {
  it("een geweigerd refresh-token (bv. na een sleutelrotatie) zegt waarom en vraagt opnieuw ontgrendelen", async () => {
    const http = async () => reply(400, { error: "invalid_grant", error_description: "invalid_grant" });
    const s = { ...session, credentials: { deviceId: "d", refreshToken: "oud" } } as Session;
    const err = await refreshSession(http, "https://vaultx.test", s).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(VaultXError);
    expect((err as VaultXError).status).toBe(401); // de plugin vergrendelt dan
    expect((err as VaultXError).message).toMatch(/afgemeld.*nieuwe sleutel.*Ontgrendel opnieuw/);
  });
});
