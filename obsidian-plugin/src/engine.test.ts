import { describe, expect, it } from "vitest";
import {
  type Doc,
  type LocalFs,
  type Remote,
  type RemoteNote,
  type SyncState,
  docPath,
  emptyState,
  renameInState,
  renamesByContent,
  syncOnce,
  syncable,
} from "./engine";

const OPT = { syncConfig: false, maxFileBytes: 1000, pluginDir: ".obsidian/plugins/vaultx-sync", now: () => new Date("2026-12-06T12:00:00Z") };

class MemFs implements LocalFs {
  files = new Map<string, string | Uint8Array>();
  async list() {
    return [...this.files.keys()];
  }
  async readText(p: string) {
    const v = this.files.get(p);
    if (typeof v !== "string") throw new Error(`geen tekst: ${p}`);
    return v;
  }
  async writeText(p: string, t: string) {
    this.files.set(p, t);
  }
  async readBytes(p: string) {
    const v = this.files.get(p);
    return typeof v === "string" ? new TextEncoder().encode(v) : v!;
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

class MemRemote implements Remote {
  notes = new Map<string, RemoteNote>();
  files = new Map<string, { path: string; data: Uint8Array }>();
  seq = 0;
  async listNotes() {
    return [...this.notes.values()].map((n) => structuredClone(n));
  }
  async createNote(doc: Doc) {
    const id = `n${++this.seq}`;
    this.notes.set(id, { id, revision: 1, deleted: false, doc: { ...doc } });
    return { id, revision: 1 };
  }
  async updateNote(id: string, doc: Doc, base: number) {
    const n = this.notes.get(id)!;
    if (n.revision !== base) return { conflict: structuredClone(n) };
    n.revision++;
    n.doc = { ...doc };
    return { revision: n.revision };
  }
  async trashNote(id: string) {
    this.notes.get(id)!.deleted = true;
  }
  async listFiles() {
    return [...this.files.entries()].map(([id, f]) => ({ id, path: f.path }));
  }
  async uploadFile(path: string, data: Uint8Array) {
    const id = `f${++this.seq}`;
    this.files.set(id, { path, data });
    return id;
  }
  async downloadFile(id: string) {
    return this.files.get(id)!.data;
  }
  async deleteFile(id: string) {
    this.files.delete(id);
  }
  /** Zoals de webinterface: een notitie wijzigen. */
  edit(title: string, change: Partial<Doc>) {
    const n = [...this.notes.values()].find((x) => x.doc.title === title && !x.deleted)!;
    n.doc = { ...n.doc, ...change };
    n.revision++;
  }
  byTitle(title: string) {
    return [...this.notes.values()].find((x) => x.doc.title === title);
  }
}

async function run(fs: MemFs, remote: MemRemote, state: SyncState) {
  return syncOnce(fs, remote, state, OPT);
}

describe("syncOnce", () => {
  it("eerste keer: lokale en VaultX-notities komen aan beide kanten", async () => {
    const fs = new MemFs();
    const remote = new MemRemote();
    fs.files.set("Werk/Plan.md", "---\ntags: [a]\n---\n# Plan");
    fs.files.set("Bord.canvas", '{"nodes":[],"edges":[]}');
    await remote.createNote({ title: "Uit web", folder: "Dagboek", body: "hallo", pinned: true });
    const { state, report } = await run(fs, remote, emptyState());
    expect(fs.files.get("Dagboek/Uit web.md")).toBe("hallo");
    expect(remote.byTitle("Plan")!.doc).toMatchObject({ folder: "Werk", body: "---\ntags: [a]\n---\n# Plan" });
    expect(remote.byTitle("Bord")!.doc.kind).toBe("canvas");
    expect(Object.keys(state.notes).sort()).toEqual(["Bord.canvas", "Dagboek/Uit web.md", "Werk/Plan.md"]);
    expect(report).toMatchObject({ pulled: 1, pushed: 2, conflicts: [] });
    // Tweede ronde zonder wijzigingen doet niets.
    const again = await run(fs, remote, state);
    expect(again.report).toMatchObject({ pulled: 0, pushed: 0, deletedLocal: 0, deletedRemote: 0 });
  });

  it("wijzigingen gaan de juiste kant op en behouden pinned", async () => {
    const fs = new MemFs();
    const remote = new MemRemote();
    await remote.createNote({ title: "A", folder: "", body: "1", pinned: true });
    let { state } = await run(fs, remote, emptyState());
    fs.files.set("A.md", "2 lokaal");
    ({ state } = await run(fs, remote, state));
    expect(remote.byTitle("A")!.doc).toMatchObject({ body: "2 lokaal", pinned: true });
    remote.edit("A", { body: "3 web" });
    ({ state } = await run(fs, remote, state));
    expect(fs.files.get("A.md")).toBe("3 web");
  });

  it("conflict: VaultX-versie op het pad, lokale versie als kopie, niets kwijt", async () => {
    const fs = new MemFs();
    const remote = new MemRemote();
    fs.files.set("A.md", "basis");
    let { state } = await run(fs, remote, emptyState());
    fs.files.set("A.md", "lokaal");
    remote.edit("A", { body: "web" });
    const res = await run(fs, remote, state);
    state = res.state;
    expect(fs.files.get("A.md")).toBe("web");
    expect(fs.files.get("A (conflict 2026-12-06).md")).toBe("lokaal");
    expect(remote.byTitle("A (conflict 2026-12-06)")!.doc.body).toBe("lokaal");
    expect(res.report.conflicts).toEqual(["A (conflict 2026-12-06).md"]);
  });

  it("nieuwe revisie met dezelfde inhoud (sleutelrotatie in VaultX): geen pull, geen conflict", async () => {
    const fs = new MemFs();
    const remote = new MemRemote();
    fs.files.set("A.md", "basis");
    fs.files.set("B.md", "blijft");
    fs.files.set("C.md", "weg");
    const first = await run(fs, remote, emptyState());
    // VaultX versleutelt alles opnieuw: elke notitie een revisie verder, de inhoud blijft.
    for (const n of remote.notes.values()) n.revision++;
    fs.files.set("A.md", "lokaal gewijzigd");
    fs.files.delete("C.md");
    const res = await run(fs, remote, first.state);
    expect(res.report).toMatchObject({ pulled: 0, pushed: 1, deletedRemote: 1, deletedLocal: 0, conflicts: [] });
    expect(remote.byTitle("A")!.doc.body).toBe("lokaal gewijzigd");
    expect(remote.byTitle("C")!.deleted).toBe(true);
    expect(fs.files.get("B.md")).toBe("blijft");
    expect([...fs.files.keys()].sort()).toEqual(["A.md", "B.md"]);
    // De stand kent de nieuwe revisies: een volgende ronde doet niets.
    const again = await run(fs, remote, res.state);
    expect(again.report).toMatchObject({ pulled: 0, pushed: 0, deletedLocal: 0, deletedRemote: 0 });
    expect(again.state.notes["B.md"].revision).toBe(remote.byTitle("B")!.revision);
  });

  it("verwijderen: lokaal weg = prullenbak in VaultX; in VaultX weg = lokaal weg", async () => {
    const fs = new MemFs();
    const remote = new MemRemote();
    fs.files.set("A.md", "a");
    fs.files.set("B.md", "b");
    let { state } = await run(fs, remote, emptyState());
    fs.files.delete("A.md");
    await remote.trashNote(remote.byTitle("B")!.id);
    ({ state } = await run(fs, remote, state));
    expect(remote.byTitle("A")!.deleted).toBe(true);
    expect(fs.files.has("B.md")).toBe(false);
    expect(state.notes).toEqual({});
  });

  it("weggegooid aan de ene kant maar gewijzigd aan de andere: blijft bestaan", async () => {
    const fs = new MemFs();
    const remote = new MemRemote();
    fs.files.set("A.md", "a");
    let { state } = await run(fs, remote, emptyState());
    await remote.trashNote(remote.byTitle("A")!.id);
    fs.files.set("A.md", "a, maar gewijzigd");
    ({ state } = await run(fs, remote, state));
    expect(fs.files.get("A.md")).toBe("a, maar gewijzigd");
    expect([...remote.notes.values()].filter((n) => !n.deleted).map((n) => n.doc.body)).toEqual(["a, maar gewijzigd"]);
  });

  it("hernoemen in Obsidian hernoemt dezelfde notitie; hernoemen in VaultX hernoemt het bestand", async () => {
    const fs = new MemFs();
    const remote = new MemRemote();
    fs.files.set("Oud/A.md", "a");
    let { state } = await run(fs, remote, emptyState());
    const id = remote.byTitle("A")!.id;
    await fs.rename("Oud/A.md", "Nieuw/B.md");
    state = renameInState(state, "Oud", "Nieuw");
    state = renameInState(state, "Nieuw/A.md", "Nieuw/B.md");
    ({ state } = await run(fs, remote, state));
    expect(remote.notes.get(id)!.doc).toMatchObject({ title: "B", folder: "Nieuw", body: "a" });
    expect(remote.notes.size).toBe(1);
    remote.edit("B", { title: "C", folder: "" });
    ({ state } = await run(fs, remote, state));
    expect(fs.files.has("Nieuw/B.md")).toBe(false);
    expect(fs.files.get("C.md")).toBe("a");
    expect(state.notes["C.md"].id).toBe(id);
  });

  it("bijlagen: uploaden, nieuwe versie vervangt de oude, verwijderen, te groot overslaan", async () => {
    const fs = new MemFs();
    const remote = new MemRemote();
    fs.files.set("img/a.png", new Uint8Array([1, 2, 3]));
    fs.files.set("groot.pdf", new Uint8Array(2000));
    let res = await run(fs, remote, emptyState());
    expect(res.report.skipped).toEqual(["groot.pdf"]);
    expect([...remote.files.values()].map((f) => f.path)).toEqual(["img/a.png"]);
    fs.files.set("img/a.png", new Uint8Array([9]));
    res = await run(fs, remote, res.state);
    expect([...remote.files.values()].map((f) => [...f.data])).toEqual([[9]]);
    // Andere kant: nieuwe bijlage uit de web komt binnen.
    await remote.uploadFile("web.jpg", new Uint8Array([7]));
    res = await run(fs, remote, res.state);
    expect(fs.files.get("web.jpg")).toEqual(new Uint8Array([7]));
    fs.files.delete("img/a.png");
    res = await run(fs, remote, res.state);
    expect([...remote.files.values()].map((f) => f.path)).toEqual(["web.jpg"]);
  });

  it("zelfde bestand aan beide kanten bij de eerste koppeling: geen conflict", async () => {
    const fs = new MemFs();
    const remote = new MemRemote();
    fs.files.set("A.md", "zelfde");
    await remote.createNote({ title: "A", folder: "", body: "zelfde", pinned: false });
    const { report } = await run(fs, remote, emptyState());
    expect(report.conflicts).toEqual([]);
    expect(remote.notes.size).toBe(1);
  });
});

describe("renamesByContent (vaultx-notes zonder bestandsgebeurtenissen)", () => {
  it("herkent hernoemen en verplaatsen aan de inhoud; VaultX houdt dezelfde notitie", async () => {
    const fs = new MemFs();
    const remote = new MemRemote();
    fs.files.set("Oud.md", "inhoud van oud");
    fs.files.set("Map/Blijft.md", "blijft");
    let { state } = await run(fs, remote, emptyState());
    const id = state.notes["Oud.md"].id;
    // Buiten de sync om hernoemd en verplaatst, zonder iets aan de inhoud te veranderen.
    fs.files.delete("Oud.md");
    fs.files.set("Archief/Nieuw.md", "inhoud van oud");
    const pre = await renamesByContent(state, await fs.list(), (p) => fs.readText(p));
    expect(pre.renamed).toEqual([["Oud.md", "Archief/Nieuw.md"]]);
    ({ state } = await run(fs, remote, pre.state));
    expect(state.notes["Archief/Nieuw.md"].id).toBe(id);
    expect(remote.notes.get(id)!.doc).toMatchObject({ title: "Nieuw", folder: "Archief", body: "inhoud van oud" });
    expect([...remote.notes.values()].filter((n) => n.deleted)).toEqual([]);
  });

  it("niet bij twijfel of gewijzigde inhoud: dan gewoon weg en nieuw", async () => {
    const fs = new MemFs();
    const remote = new MemRemote();
    fs.files.set("A.md", "zelfde");
    fs.files.set("B.md", "zelfde");
    fs.files.set("C.md", "c");
    const { state } = await run(fs, remote, emptyState());
    fs.files.delete("A.md");
    fs.files.delete("B.md");
    fs.files.set("X.md", "zelfde");
    fs.files.delete("C.md");
    fs.files.set("D.md", "c, maar gewijzigd");
    const pre = await renamesByContent(state, await fs.list(), (p) => fs.readText(p));
    expect(pre.renamed).toEqual([]);
    expect(pre.state).toBe(state);
  });
});

describe("syncable", () => {
  it("slaat de eigen plugin, de prullenbak en standaard .obsidian over", () => {
    const o = { syncConfig: false, pluginDir: ".obsidian/plugins/vaultx-sync" };
    expect(syncable("Notitie.md", o)).toBe(true);
    expect(syncable(".trash/x.md", o)).toBe(false);
    expect(syncable(".obsidian/app.json", o)).toBe(false);
    expect(syncable(".git/HEAD", o)).toBe(false);
    const c = { ...o, syncConfig: true };
    expect(syncable(".obsidian/plugins/dataview/data.json", c)).toBe(true);
    expect(syncable(".obsidian/plugins/vaultx-sync/data.json", c)).toBe(false);
    expect(syncable(".obsidian/workspace.json", c)).toBe(false);
  });

  it("docPath", () => {
    expect(docPath({ title: "A", folder: "" })).toBe("A.md");
    expect(docPath({ title: "B", folder: "X/Y", kind: "canvas" })).toBe("X/Y/B.canvas");
  });
});
