// Gedeeld door de end-to-end-scripts van VaultX Sync (sync.ts, limiet.ts): HTTP via fetch, een
// Obsidian-map in het geheugen en de instellingen van de plugin.
import type { Http } from "../src/api";
import type { LocalFs } from "../src/engine";

export const http: Http = async (req) => {
  const r = await fetch(req.url, { method: req.method, headers: req.headers, body: req.body as BodyInit | undefined });
  const bytes = await r.arrayBuffer();
  const headers: Record<string, string> = {};
  r.headers.forEach((value, name) => {
    headers[name] = value;
  });
  return { status: r.status, text: new TextDecoder().decode(bytes), bytes, headers };
};

export class MemFs implements LocalFs {
  files = new Map<string, string | Uint8Array>();
  async list() {
    return [...this.files.keys()];
  }
  async readText(p: string) {
    return this.files.get(p) as string;
  }
  async writeText(p: string, t: string) {
    this.files.set(p, t);
  }
  async readBytes(p: string) {
    const v = this.files.get(p)!;
    return typeof v === "string" ? new TextEncoder().encode(v) : v;
  }
  async writeBytes(p: string, d: Uint8Array) {
    this.files.set(p, d);
  }
  async remove(p: string) {
    this.files.delete(p);
  }
  async rename(a: string, b: string) {
    this.files.set(b, this.files.get(a)!);
    this.files.delete(a);
  }
}

export function assert(cond: unknown, msg: string): asserts cond {
  if (!cond) throw new Error(`MISLUKT: ${msg}`);
}

export const opt = { syncConfig: true, maxFileBytes: 25 * 1024 * 1024, pluginDir: ".obsidian/plugins/vaultx-sync" };
