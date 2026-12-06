import { describe, expect, it } from "vitest";
import { type HttpRequest, type HttpResponse, type Session, VaultXError, VaultXRemote } from "./api";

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
    expect(await remote.listNotes()).toEqual([]);
    expect(seen).toHaveLength(3);
    expect(waits).toEqual([7000, 60000]); // hoogstens een minuut per keer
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
