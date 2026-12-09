import { describe, expect, it, vi } from "vitest";
import { type HttpRequest, type HttpResponse, type Session, VaultXError, VaultXRemote, refreshSession } from "./api";

const counted = vi.hoisted(() => ({ decrypts: 0 }));
vi.mock("../../frontend/src/vault/crypto", async (importOriginal) => {
  const real = await importOriginal<typeof import("../../frontend/src/vault/crypto")>();
  return {
    ...real,
    // Testnotities en -namen zijn "plain:<tekst>": zo telt de test hoe vaak de plugin ontsleutelt.
    decryptText: async (text: string, key: Parameters<typeof real.decryptText>[1]) => {
      counted.decrypts++;
      return text.startsWith("plain:") ? text.slice(6) : real.decryptText(text, key);
    },
  };
});

const session = { key: {} as Session["key"], accessToken: "t", credentials: { deviceId: "d" } } as Session;
const reply = (status: number, body: unknown, headers?: Record<string, string>): HttpResponse => ({
  status,
  text: body === undefined ? "" : JSON.stringify(body),
  bytes: new ArrayBuffer(0),
  headers,
});
/** Antwoord van /changes zonder notities. */
const nothing = { cursor: "2026-12-09T10:00:00+00:00", full: true, notes: [], deleted: [] };

describe("VaultXRemote: te veel aanvragen (429)", () => {
  it("wacht zoals de server vraagt en probeert opnieuw", async () => {
    const answers = [reply(429, { retry_after: 7 }), reply(429, { retry_after: 500 }), reply(200, nothing)];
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
    const answers = [reply(429, { retry_after: 2.5 }), reply(200, nothing)];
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

const BASE = "https://vaultx.test/api/v1/me/notes";
const note = (id: string, revision: number, title: string, trashed = false) => ({
  id,
  revision,
  deleted_at: trashed ? "2026-12-09T10:05:00+00:00" : null,
  content: `plain:${JSON.stringify({ v: 1, id, title, folder: "", body: `# ${title}`, pinned: false })}`,
});
const A = "0b8f2a52-0000-4000-8000-00000000000a";
const B = "0b8f2a52-0000-4000-8000-00000000000b";

/** Een VaultX die de antwoorden in volgorde geeft en bijhoudt wat de plugin vroeg. */
function fakeServer(answers: HttpResponse[], server = "https://vaultx.test") {
  const seen: HttpRequest[] = [];
  const remote = new VaultXRemote(
    async (req) => {
      seen.push(req);
      const next = answers.shift();
      if (!next) throw new Error(`onverwachte aanvraag ${req.method} ${req.url}`);
      return next;
    },
    server,
    session,
    async (s) => s,
    "0.2.4",
    async () => {},
  );
  const asked = () => seen.map((r) => `${r.method} ${r.url.replace(/^https:\/\/[^/]+\/api\/v1\/me\/notes/, "")}`);
  return { remote, seen, asked };
}

const titles = (notes: { id: string; revision: number; deleted: boolean; doc: { title: string } }[]) =>
  notes.map((n) => `${n.id === A ? "A" : "B"}${n.revision}:${n.doc.title}${n.deleted ? " (prullenbak)" : ""}`).sort();

describe("incrementele sync (backlog 224)", () => {
  it("eerst alles, daarna enkel wat veranderde; gekende notities niet opnieuw ontsleutelen", async () => {
    const c1 = "2026-12-09T10:00:00.123456+00:00";
    const { remote, asked } = fakeServer([
      reply(200, { cursor: c1, full: true, notes: [note(A, 1, "Eerste"), note(B, 1, "Tweede")], deleted: [] }),
      // B gewijzigd, A naar de prullenbak (zelfde inhoud): enkel B wordt ontsleuteld.
      reply(200, { cursor: "c2", full: false, notes: [note(A, 1, "Eerste", true), note(B, 2, "Tweede bis")], deleted: [] }),
      // A definitief weg.
      reply(200, { cursor: "c3", full: false, notes: [], deleted: [A] }),
    ]);
    counted.decrypts = 0;
    expect(titles(await remote.listNotes())).toEqual(["A1:Eerste", "B1:Tweede"]);
    expect(counted.decrypts).toBe(2);
    expect(titles(await remote.listNotes())).toEqual(["A1:Eerste (prullenbak)", "B2:Tweede bis"]);
    expect(counted.decrypts).toBe(3);
    expect(titles(await remote.listNotes())).toEqual(["B2:Tweede bis"]);
    expect(counted.decrypts).toBe(3);
    expect(asked()).toEqual([
      "GET /changes",
      `GET /changes?since=${encodeURIComponent(c1)}`, // de + van de tijdzone blijft een +
      "GET /changes?since=c2",
    ]);
    expect(asked()[1]).toContain("%2B00%3A00");
  });

  it("een oudere VaultX zonder /changes (405): de hele lijst, en daarna meteen de hele lijst", async () => {
    const { remote, asked } = fakeServer([
      reply(405, { detail: "Method Not Allowed" }),
      reply(200, [note(A, 1, "Eerste")]),
      reply(200, [note(A, 1, "Eerste"), note(B, 1, "Tweede")]),
    ]);
    counted.decrypts = 0;
    expect(titles(await remote.listNotes())).toEqual(["A1:Eerste"]);
    expect(titles(await remote.listNotes())).toEqual(["A1:Eerste", "B1:Tweede"]);
    expect(counted.decrypts).toBe(2); // A maar één keer
    expect(asked()).toEqual(["GET /changes", "GET ", "GET "]);
  });

  it("kluis uitgeschakeld (404): de uitleg van VaultX, en de volgende keer weer /changes", async () => {
    const off = { detail: "De kluis is uitgeschakeld op deze server" };
    const { remote, asked } = fakeServer([reply(404, off), reply(404, off), reply(200, nothing)]);
    await expect(remote.listNotes()).rejects.toThrow("De kluis is uitgeschakeld");
    expect(await remote.listNotes()).toEqual([]);
    expect(asked()).toEqual(["GET /changes", "GET ", "GET /changes"]);
  });

  it("een geweigerde cursor (422) of een onverwacht antwoord: opnieuw alles", async () => {
    const { remote, asked } = fakeServer([
      reply(200, { cursor: "c1", full: true, notes: [note(A, 1, "Eerste"), note(B, 1, "Tweede")], deleted: [] }),
      reply(422, { detail: "since: gebruik de cursor van het vorige antwoord" }),
      reply(200, { cursor: "c2", full: true, notes: [note(B, 1, "Tweede")], deleted: [] }),
      reply(200, ["geen antwoord van VaultX"]), // bv. een proxy ertussen
      reply(200, [note(B, 1, "Tweede")]),
      reply(200, nothing),
    ]);
    await remote.listNotes();
    expect(titles(await remote.listNotes())).toEqual(["B1:Tweede"]); // full: A is weg
    expect(titles(await remote.listNotes())).toEqual(["B1:Tweede"]);
    expect(await remote.listNotes()).toEqual([]); // geen terugval voor altijd
    expect(asked()).toEqual(["GET /changes", "GET /changes?since=c1", "GET /changes", "GET /changes?since=c2", "GET ", "GET /changes"]);
  });

  it("bijlagen: ETag meesturen, 304 = de vorige lijst, gekende namen niet opnieuw ontsleutelen", async () => {
    const one = { files: [{ id: "f1", name: "plain:foto.png" }] };
    const two = { files: [{ id: "f1", name: "plain:foto.png" }, { id: "f2", name: "plain:map/doc.pdf" }] };
    const { remote, seen } = fakeServer([
      reply(200, one, { etag: 'W/"files-1"' }),
      reply(304, undefined, { etag: 'W/"files-1"' }),
      reply(200, two, { etag: 'W/"files-2"' }),
    ]);
    counted.decrypts = 0;
    expect(await remote.listFiles()).toEqual([{ id: "f1", path: "foto.png" }]);
    expect(await remote.listFiles()).toEqual([{ id: "f1", path: "foto.png" }]);
    expect(await remote.listFiles()).toEqual([
      { id: "f1", path: "foto.png" },
      { id: "f2", path: "map/doc.pdf" },
    ]);
    expect(counted.decrypts).toBe(2);
    expect(seen.map((r) => r.headers?.["If-None-Match"])).toEqual([undefined, 'W/"files-1"', 'W/"files-1"']);
  });

  it("een andere server begint opnieuw", async () => {
    const first = fakeServer([reply(200, { cursor: "c1", full: true, notes: [note(A, 1, "Eerste")], deleted: [] })]);
    await first.remote.listNotes();
    const other = fakeServer([reply(200, nothing)], "https://andere.test");
    other.remote.cache = first.remote.cache; // Obsidian geeft elke sync dezelfde cache mee
    expect(await other.remote.listNotes()).toEqual([]);
    expect(other.asked()).toEqual(["GET /changes"]); // zonder since
  });
});
