import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import type { LinkItem } from "../api/types";
import { fileLabel, fileOf } from "./files";
import { PART_BYTES, acceptedType, newUploadId, partCount, titleFrom, uploadFile, type Send } from "./fileUpload";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const META = { name: "", description: "", collection_id: null, tags: [], pinned: false };
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/** Een nep-server: elk verzoek komt in `calls`; `answer` geeft het antwoord (of gooit). */
function server(answer: (method: string, url: string, n: number) => Response | Error) {
  const calls: { method: string; url: string; size?: number; body?: unknown }[] = [];
  const send: Send = async (url, init) => {
    const method = init.method ?? "GET";
    const body = init.body;
    calls.push({
      method,
      url,
      size: body instanceof Blob ? body.size : undefined,
      body: typeof body === "string" ? JSON.parse(body) : undefined,
    });
    const out = answer(method, url, calls.length);
    if (out instanceof Error) throw out;
    return out;
  };
  return { calls, send };
}

const ok = (method: string) =>
  method === "PUT" || method === "DELETE" ? new Response(null, { status: 204 }) : json(201, { id: "l1", url: "" });

describe("bestanden in Links (backlog 253)", () => {
  it("stukken en titels", () => {
    expect([partCount(0), partCount(PART_BYTES), partCount(PART_BYTES + 1)]).toEqual([1, 1, 2]);
    expect(titleFrom("C:\\Users\\jonas\\Factuur 2025.pdf")).toBe("Factuur 2025");
    expect(titleFrom("foto.van.zee.jpeg")).toBe("foto.van.zee");
    expect(titleFrom(".verborgen")).toBe(".verborgen");
    expect(acceptedType("application/pdf") && acceptedType("image/webp") && acceptedType("")).toBe(true);
    expect(acceptedType("image/heic") || acceptedType("text/html")).toBe(false);
    expect(newUploadId()).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  });

  it("stuurt het bestand in stukken en bewaart het daarna", async () => {
    const { calls, send } = server(ok);
    const done: number[] = [];
    const file = new Blob([new Uint8Array(PART_BYTES * 2 + 10)]);
    const link = await uploadFile(file, "rapport.pdf", { ...META, tags: ["a"] }, { send, progress: (p) => done.push(p) });
    expect(link.id).toBe("l1");
    const base = calls[0].url.replace(/\/0$/, "");
    expect(base).toMatch(/^\/api\/v1\/links\/bestanden\/[0-9a-f-]{36}$/);
    expect(calls.map((c) => [c.method, c.url.slice(base.length), c.size])).toEqual([
      ["PUT", "/0", PART_BYTES],
      ["PUT", "/1", PART_BYTES],
      ["PUT", "/2", 10],
      ["POST", "", undefined],
    ]);
    expect(calls[3].body).toEqual({ ...META, tags: ["a"], parts: 3, size: PART_BYTES * 2 + 10, file_name: "rapport.pdf" });
    expect(done.map((p) => Math.round(p * 3))).toEqual([1, 2, 3]);
  });

  it("probeert een stuk opnieuw na een haperende verbinding of een 5xx, niet na een 4xx", async () => {
    const waits: number[] = [];
    const wait = async (ms: number) => void waits.push(ms);
    const flaky = server((method, _url, n) =>
      n === 1 ? new TypeError("Failed to fetch") : n === 2 ? json(503, { detail: "bijgewerkt" }) : ok(method),
    );
    await uploadFile(new Blob(["%PDF-1.7"]), "a.pdf", META, { send: flaky.send, wait });
    expect(flaky.calls.map((c) => c.method)).toEqual(["PUT", "PUT", "PUT", "POST"]);
    expect(waits).toEqual([1000, 2000]);

    const refused = server((method) => (method === "PUT" ? json(413, { detail: "Een stuk mag hoogstens 768 KB zijn" }) : ok(method)));
    const err = await uploadFile(new Blob(["x"]), "a.pdf", META, { send: refused.send, wait }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect([err.status, err.code, err.message]).toEqual([413, "error", "Een stuk mag hoogstens 768 KB zijn"]);
    expect(refused.calls.map((c) => c.method)).toEqual(["PUT", "DELETE"]);
  });

  it("een 413 van een proxy, een mislukte bewaarstap en afbreken ruimen de stukken op", async () => {
    const proxy = server((method) => (method === "PUT" ? new Response("<html>413</html>", { status: 413 }) : ok(method)));
    const err = await uploadFile(new Blob(["x"]), "a.pdf", META, { send: proxy.send }).catch((e) => e);
    expect(err.code).toBe("proxy_too_large");

    const wrong = server((method) => (method === "POST" ? json(422, { detail: "Enkel een pdf" }) : ok(method)));
    const err2 = await uploadFile(new Blob(["x"]), "a.txt", META, { send: wrong.send }).catch((e) => e);
    expect(err2.message).toBe("Enkel een pdf");
    expect(wrong.calls.map((c) => c.method)).toEqual(["PUT", "POST", "DELETE"]);

    const stop = new AbortController();
    const slow = server((method) => {
      stop.abort();
      return ok(method);
    });
    const err3 = await uploadFile(new Blob([new Uint8Array(PART_BYTES + 1)]), "a.pdf", META, {
      send: slow.send,
      signal: stop.signal,
    }).catch((e) => e);
    expect(err3.name).toBe("AbortError");
    expect(slow.calls.map((c) => c.method)).toEqual(["PUT", "DELETE"]);
  });

  it("een link zonder adres is een bestand", () => {
    const archive = (kind: string, media_type: string) => ({ kind, media_type, size: 1, created_at: "" });
    const link = (url: string, ...archives: ReturnType<typeof archive>[]) =>
      ({ url, archives }) as unknown as Pick<LinkItem, "url" | "archives">;
    expect(fileOf(link("", archive("preview", "image/jpeg"), archive("pdf", "application/pdf")))?.kind).toBe("pdf");
    expect(fileOf(link("", archive("screenshot", "image/png")))?.kind).toBe("screenshot");
    expect(fileOf(link("https://example.com", archive("pdf", "application/pdf")))).toBe(null);
    expect(fileOf(link(""))).toBe(null);
    expect([fileLabel({ media_type: "application/pdf" }), fileLabel({ media_type: "image/webp" })]).toEqual(["PDF", "WebP"]);
  });
});
