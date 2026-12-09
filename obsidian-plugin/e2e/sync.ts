// End-to-end: twee "Obsidian-toestellen" (in het geheugen) synchroniseren via een echte VaultX.
//   node e2e-bundle.mjs <server> <email> <master password>
// Gebouwd met esbuild door e2e/obsidian_sync_e2e.py.
import { type Http, VaultXRemote, login, refreshSession } from "../src/api";
import { type RemoteNote, type SyncState, emptyState, syncOnce } from "../src/engine";
import { MemFs, assert, http, opt } from "./harness";

const [server, email, password] = process.argv.slice(2);

async function device(id: string) {
  const session = await login(http, server, email, password, { deviceId: id }, `Obsidian e2e ${id}`, 8);
  const remote = new VaultXRemote(http, server, session, (s) => refreshSession(http, server, s), `0.0.0-${id}`);
  return { fs: new MemFs(), remote, state: emptyState() as SyncState, token: session.accessToken, session };
}

const a = await device("obsidian-a");
const b = await device("obsidian-b");
const sync = async (d: typeof a) => {
  const r = await syncOnce(d.fs, d.remote, d.state, opt);
  d.state = r.state;
  return r.report;
};

console.log("A: notities, canvas, afbeelding en plugindata aanmaken");
a.fs.files.set("Infra/Proxmox.md", "---\ntags: [infra]\n---\n# Proxmox\n- [ ] backup testen 📅 2026-12-10\n```dataview\nLIST FROM #infra\n```");
a.fs.files.set("Bord.canvas", '{"nodes":[{"id":"1","type":"text","text":"hoi","x":0,"y":0,"width":100,"height":50}],"edges":[]}');
a.fs.files.set("Bijlagen/schema.png", new Uint8Array([137, 80, 78, 71, 1, 2, 3]));
a.fs.files.set(".obsidian/plugins/dataview/data.json", '{"renderNullAs":"-"}');
a.fs.files.set(".obsidian/plugins/vaultx-sync/data.json", '{"geheim":"nooit syncen"}');
let rep = await sync(a);
assert(rep.pushed === 4, `A verstuurde ${rep.pushed} in plaats van 4`);

console.log("B: alles komt binnen, behalve de eigen plugindata");
rep = await sync(b);
assert(b.fs.files.get("Infra/Proxmox.md") === a.fs.files.get("Infra/Proxmox.md"), "notitie niet gelijk");
assert(b.fs.files.get("Bord.canvas") === a.fs.files.get("Bord.canvas"), "canvas niet gelijk");
assert(String(b.fs.files.get("Bijlagen/schema.png")) === String(a.fs.files.get("Bijlagen/schema.png")), "bijlage niet gelijk");
const data = b.fs.files.get(".obsidian/plugins/dataview/data.json") as Uint8Array;
assert(new TextDecoder().decode(data) === '{"renderNullAs":"-"}', "plugindata niet gelijk");
assert(!b.fs.files.has(".obsidian/plugins/vaultx-sync/data.json"), "eigen plugindata gesynchroniseerd!");

console.log("B wijzigt, A haalt op; daarna een conflict");
b.fs.files.set("Infra/Proxmox.md", "# Proxmox\nnieuw van B");
await sync(b);
await sync(a);
assert(a.fs.files.get("Infra/Proxmox.md") === "# Proxmox\nnieuw van B", "wijziging van B niet bij A");
a.fs.files.set("Infra/Proxmox.md", "versie A");
b.fs.files.set("Infra/Proxmox.md", "versie B");
await sync(a);
rep = await sync(b);
assert(rep.conflicts.length === 1, "geen conflict gemeld");
assert(b.fs.files.get("Infra/Proxmox.md") === "versie A", "VaultX-versie niet op het pad");
assert(b.fs.files.get(rep.conflicts[0]) === "versie B", "lokale versie kwijt");

console.log("A verwijdert het canvas: B verliest het ook (in VaultX in de prullenbak)");
a.fs.files.delete("Bord.canvas");
await sync(a);
await sync(b);
assert(!b.fs.files.has("Bord.canvas"), "canvas niet weg bij B");
const notes = await a.remote.listNotes();
assert(notes.some((n) => n.doc.title === "Bord" && n.deleted), "canvas niet in de prullenbak");

console.log("VaultX kent de versie van VaultX Sync per toestel");
const dv = await http({
  url: `${server.replace(/\/+$/, "")}/api/v1/me/notes/sync-devices`,
  method: "GET",
  headers: { Authorization: `Bearer ${a.token}` },
});
assert(dv.status === 200, `sync-devices ${dv.status}`);
const versions = (JSON.parse(dv.text) as { client_version: string }[]).map((d) => d.client_version).sort();
assert(
  JSON.stringify(versions) === JSON.stringify(["0.0.0-obsidian-a", "0.0.0-obsidian-b"]),
  `versies ${JSON.stringify(versions)}`,
);

console.log("Incrementeel (backlog 224): B ziet via /changes hetzelfde als de hele lijst, ook na definitief verwijderen");
assert(b.remote.cache.cursor && !b.remote.cache.legacy, "B gebruikt /changes niet");
assert(b.remote.cache.filesTag, "geen ETag voor de lijst met bijlagen");
const canvas = notes.find((n) => n.doc.title === "Bord" && n.deleted)!;
const gone = await http({
  url: `${server.replace(/\/+$/, "")}/api/v1/me/notes/${canvas.id}`,
  method: "DELETE",
  headers: { Authorization: `Bearer ${a.token}` },
});
assert(gone.status === 204, `definitief verwijderen: ${gone.status}`);
b.fs.files.set("Nieuw van B.md", "# Nieuw\nna het verwijderen");
await sync(b);
const view = (list: RemoteNote[]) => JSON.stringify([...list].sort((x, y) => x.id.localeCompare(y.id)));
const incremental = await b.remote.listNotes();
const whole = await new VaultXRemote(http, server, b.session, (s) => refreshSession(http, server, s), "0.0.0-obsidian-b").listNotes();
assert(!incremental.some((n) => n.id === canvas.id), "definitief verwijderd canvas staat nog in de lijst van B");
assert(incremental.some((n) => n.doc.title === "Nieuw van B"), "nieuwe notitie van B ontbreekt");
assert(view(incremental) === view(whole), "de incrementele lijst verschilt van de hele lijst");
// Bijlagen: niets veranderd = 304, en dezelfde lijst.
const statuses: number[] = [];
const watched: Http = async (req) => {
  const r = await http(req);
  if (req.url.endsWith("/files")) statuses.push(r.status);
  return r;
};
const probe = new VaultXRemote(watched, server, b.session, (s) => refreshSession(http, server, s), "0.0.0-obsidian-b");
probe.cache = b.remote.cache;
const files = await probe.listFiles();
assert(statuses.join(",") === "304", `lijst met bijlagen: ${statuses.join(",")} in plaats van 304`);
assert(files.some((f) => f.path === "Bijlagen/schema.png"), "bijlage ontbreekt na 304");
console.log("OK");
