// End-to-end (backlog 113): VaultX Sync tegen een VaultX met een lage limiet per toestel.
//   node limiet.mjs <server> <email> <master password> <limiet per minuut>
// Het toestel gebruikt eerst de hele limiet op. Een volledige sync in een lege map moet daarna toch
// afgerond raken: VaultX antwoordt 429 met Retry-After, VaultX Sync wacht dat af en gaat verder.
// Gebouwd met esbuild door e2e/obsidian_sync_e2e.py, tegen een tweede VaultX met die limiet.
import { type Http, VaultXRemote, login, refreshSession } from "../src/api";
import { emptyState, syncOnce } from "../src/engine";
import { MemFs, assert, http as fetchHttp, opt } from "./harness";

const [server, email, password, perMinute] = process.argv.slice(2);
const limit = Number(perMinute);
assert(limit > 0, "geef de limiet per minuut mee");

// Alle antwoorden van de notitie-API, in volgorde; inloggen telt niet mee voor de limiet.
const statuses: number[] = [];
const retryAfter: number[] = [];
const http: Http = async (req) => {
  const r = await fetchHttp(req);
  if (req.url.includes("/api/v1/me/notes")) {
    statuses.push(r.status);
    if (r.status === 429) retryAfter.push(Number(JSON.parse(r.text).retry_after));
  }
  return r;
};
const waits: number[] = [];
const sleep = async (ms: number) => {
  waits.push(ms);
  await new Promise((r) => setTimeout(r, ms));
};

const session = await login(http, server, email, password, { deviceId: "obsidian-limiet" }, "Obsidian e2e limiet", 8);
const remote = new VaultXRemote(http, server, session, (s) => refreshSession(http, server, s), "0.0.0-limiet", sleep);
// Backlog 126: wat Obsidian en de CLI tonen terwijl de sync wacht.
const shown: [number, number][] = [];
remote.onWait = (seconds, attempt) => shown.push([seconds, attempt]);

console.log(`Limiet ${limit} per minuut: het toestel gebruikt ze eerst allemaal op`);
for (let i = 0; i < limit; i++) await remote.listNotes();
assert(statuses.length === limit && statuses.every((s) => s === 200), `voorbereiding: ${statuses.join(",")}`);

console.log("Volledige sync in een lege map: VaultX zegt 429, VaultX Sync wacht en maakt de sync af");
const fs = new MemFs();
const started = Date.now();
const { report } = await syncOnce(fs, remote, emptyState(), opt);
const took = Math.round((Date.now() - started) / 1000);
const after = statuses.slice(limit);
assert(after[0] === 429, `eerste aanvraag van de sync: ${after[0]} in plaats van 429`);
assert(after.at(-1) === 200, `laatste aanvraag: ${after.at(-1)}`);
assert(retryAfter.every((s) => s >= 1 && s <= 60), `retry_after ${retryAfter.join(",")}`);
assert(waits.length === retryAfter.length, `${waits.length} keer gewacht, ${retryAfter.length} keer 429`);
assert(waits.every((ms, i) => ms === retryAfter[i] * 1000), `wachttijden ${waits.join(",")} ms`);
assert(
  shown.length === waits.length && shown.every(([s, n], i) => s * 1000 === waits[i] && n >= 1 && n <= 5),
  `getoond: ${JSON.stringify(shown)}`,
);
assert(report.pulled > 0 && report.conflicts.length === 0, `rapport ${JSON.stringify(report)}`);
assert(typeof fs.files.get("Infra/Proxmox.md") === "string", "Infra/Proxmox.md ontbreekt na de sync");
const png = fs.files.get("Bijlagen/schema.png");
assert(png instanceof Uint8Array && png.join(",") === "137,80,78,71,1,2,3", "bijlage ontbreekt of verschilt");

console.log("VaultX toont bij het toestel dat het de limiet raakte");
// Ook deze aanvraag telt mee voor de limiet: net als de plugin de Retry-After afwachten.
const devices = () =>
  fetchHttp({
    url: `${server.replace(/\/+$/, "")}/api/v1/me/notes/sync-devices`,
    method: "GET",
    headers: { Authorization: `Bearer ${session.accessToken}` },
  });
let dv = await devices();
for (let tries = 0; dv.status === 429 && tries < 5; tries++) {
  await new Promise((r) => setTimeout(r, Number(JSON.parse(dv.text).retry_after) * 1000));
  dv = await devices();
}
assert(dv.status === 200, `sync-devices ${dv.status}`);
const me = (JSON.parse(dv.text) as { client_version: string; throttled_at: string | null; rate_per_minute: number }[]).find(
  (d) => d.client_version === "0.0.0-limiet",
);
assert(me && me.throttled_at && me.rate_per_minute === limit, `toestel ${JSON.stringify(me)}`);
console.log(`OK: ${report.pulled} binnengehaald na ${waits.length}x wachten (${took} s)`);
