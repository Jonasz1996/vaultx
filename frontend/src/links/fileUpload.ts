// Een pdf of afbeelding bewaren als link (backlog 253, plugin links-bestanden). De browser stuurt het
// bestand in stukken van 768 KB, ruim onder de standaardlimiet van nginx (1 MB), zodat er geen eigen
// nginx-regel nodig is; daarna zet één verzoek de stukken samen tot een link zonder adres. Een stuk dat
// mislukt door de verbinding of een tijdelijke fout (5xx), probeert het nog eens. Dezelfde getallen als de
// server (backend/app/schemas/links.py).
import { ApiError, mutationHeaders } from "../api/client";
import type { LinkItem } from "../api/types";

export const PART_BYTES = 768 * 1024;
export const MAX_FILE_BYTES = 100 * 1024 * 1024;
export const ACCEPT = "application/pdf,image/png,image/jpeg,image/webp,image/gif";
const TRIES = 3;

export interface FileMeta {
  name: string;
  description: string;
  collection_id: string | null;
  tags: string[];
  pinned: boolean;
}

export type Send = (input: string, init: RequestInit) => Promise<Response>;

export interface UploadOptions {
  /** 0..1: welk deel van de stukken binnen is. */
  progress?: (done: number) => void;
  signal?: AbortSignal;
  send?: Send;
  wait?: (ms: number) => Promise<void>;
}

export function partCount(size: number): number {
  return Math.max(1, Math.ceil(size / PART_BYTES));
}

/** Kan dit een bestand voor Links zijn? Een onbekend type (leeg) laat de server beslissen. */
export function acceptedType(type: string): boolean {
  return !type || ACCEPT.split(",").includes(type);
}

/** De titel uit een bestandsnaam: zonder extensie ("Factuur 2025.pdf" -> "Factuur 2025"). */
export function titleFrom(fileName: string): string {
  const name = fileName.split(/[\\/]/).pop()?.trim() ?? "";
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(0, dot).trim() : name;
}

/** Een willekeurige UUID (versie 4), ook op een adres zonder https, waar crypto.randomUUID ontbreekt. */
export function newUploadId(): string {
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}

async function failure(res: Response): Promise<ApiError> {
  const data = await res.json().catch(() => ({}));
  if (typeof data.detail === "string") return new ApiError(res.status, data.error ?? "error", data.detail);
  // Geen antwoord van VaultX zelf: een proxy ertussen weigerde (bv. 413 van een strengere nginx).
  return new ApiError(res.status, res.status === 413 ? "proxy_too_large" : "error", res.statusText);
}

function aborted(signal?: AbortSignal): void {
  if (signal?.aborted) throw new DOMException("Afgebroken", "AbortError");
}

/** Het bestand opladen en bewaren. Lukt het niet of breek je af, dan gaan de stukken weg. */
export async function uploadFile(file: Blob, fileName: string, meta: FileMeta, opts: UploadOptions = {}) {
  const send: Send = opts.send ?? ((input, init) => fetch(input, init));
  const wait = opts.wait ?? ((ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)));
  const base = `/api/v1/links/bestanden/${newUploadId()}`;
  const parts = partCount(file.size);
  try {
    for (let i = 0; i < parts; i++) {
      const body = file.slice(i * PART_BYTES, (i + 1) * PART_BYTES);
      for (let attempt = 1; ; attempt++) {
        aborted(opts.signal);
        let res: Response | null = null;
        try {
          res = await send(`${base}/${i}`, {
            method: "PUT",
            credentials: "same-origin",
            headers: { Accept: "application/json", "Content-Type": "application/octet-stream", ...mutationHeaders() },
            body,
            signal: opts.signal,
          });
        } catch (err) {
          if (opts.signal?.aborted || attempt >= TRIES) throw err;
        }
        if (res?.ok) break;
        if (res && (res.status < 500 || attempt >= TRIES)) throw await failure(res);
        await wait(attempt * 1000);
      }
      opts.progress?.((i + 1) / parts);
    }
    aborted(opts.signal);
    const res = await send(base, {
      method: "POST",
      credentials: "same-origin",
      headers: { Accept: "application/json", "Content-Type": "application/json", ...mutationHeaders() },
      body: JSON.stringify({ ...meta, parts, size: file.size, file_name: fileName }),
      signal: opts.signal,
    });
    if (!res.ok) throw await failure(res);
    return (await res.json()) as LinkItem;
  } catch (err) {
    void send(base, { method: "DELETE", credentials: "same-origin", headers: mutationHeaders() }).catch(() => undefined);
    throw err;
  }
}
