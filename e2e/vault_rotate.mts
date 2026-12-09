// Backlog 217: de sleutel van de kluis vervangen met exact de code van de webkluis
// (frontend/src/vault/keyRotation.ts), voor de test met de Bitwarden-CLI (e2e/bitwarden_e2e.py).
// Praat met VaultX zoals de browser: met het sessiecookie van de webinterface en X-VaultX-CSRF.
// Leest JSON van stdin: {base, cookie, params, password, next}; print {rotation, unreadable, emergencyKept}.
//   node --experimental-transform-types --import ./e2e/ts_resolve.mjs e2e/vault_rotate.mts < input.json
// Met NODE_EXTRA_CA_CERTS voor het eigen certificaat van de testserver. transform-types (niet enkel
// strip-types): api/client.ts gebruikt parameter properties.
import { ApiError } from "../frontend/src/api/client.ts";
import { rotateVaultKey, type RotationHttp } from "../frontend/src/vault/keyRotation.ts";

const input = JSON.parse(await new Response(process.stdin as unknown as ReadableStream).text());
const common: Record<string, string> = { Cookie: input.cookie, "X-VaultX-CSRF": "1", Accept: "application/json" };

type Query = Record<string, string | number | undefined>;
interface Init {
  body?: BodyInit;
  headers?: Record<string, string>;
  query?: Query;
}

async function send(method: string, path: string, init: Init = {}): Promise<Response> {
  const url = new URL(path, input.base);
  for (const [k, v] of Object.entries(init.query ?? {})) if (v !== undefined) url.searchParams.set(k, String(v));
  const res = await fetch(url, { method, headers: { ...common, ...init.headers }, body: init.body });
  if (!res.ok) {
    // Zoals de webkluis (api/client.ts): de rotatie kijkt naar code, bv. key_rotation_incomplete.
    const data = (await res.json().catch(() => ({}))) as { error?: string; detail?: unknown };
    throw new ApiError(res.status, data.error ?? "error", typeof data.detail === "string" ? data.detail : res.statusText);
  }
  return res;
}

const asJson = (body: unknown): Init => ({ body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });

const http: RotationHttp = {
  get: async (path, query) => (await send("GET", path, { query })).json(),
  post: async (path, body) => (await send("POST", path, asJson(body))).json(),
  put: async (path, body) => (await send("PUT", path, asJson(body))).json(),
  del: async (path) => (await send("DELETE", path)).text(),
  getBytes: async (path) => new Uint8Array(await (await send("GET", path)).arrayBuffer()),
  putBytes: async (path, data, headers) => {
    await send("PUT", path, { body: data, headers: { "Content-Type": "application/octet-stream", ...headers } });
  },
};

const result = await rotateVaultKey({
  params: input.params,
  currentPassword: input.password,
  newPassword: input.password,
  next: input.next,
  http,
});
console.log(JSON.stringify(result));
