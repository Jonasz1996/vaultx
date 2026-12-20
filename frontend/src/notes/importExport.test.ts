import { strFromU8, unzipSync } from "fflate";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { OBSIDIAN_APP_SETTINGS, exportZip, planImport } from "./importExport";
import { buildIndex, type Note } from "./model";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const note = (title: string, folder = "", body = "", extra: Partial<Note> = {}): Note => ({
  v: 1,
  id: title,
  title,
  folder,
  body,
  pinned: false,
  revision: 1,
  created_at: "2026-12-08T00:00:00Z",
  updated_at: "2026-12-08T00:00:00Z",
  deleted_at: null,
  ...extra,
});

describe("exportZip: een map die Obsidian rechtstreeks opent", () => {
  it("notities, mappen, bijlagen en .obsidian/app.json", async () => {
    const blob = exportZip(
      [
        note("Proxmox", "Infra", "---\ntags: [infra]\n---\nZie [[NAS]] #homelab"),
        note("Proxmox", "Infra", "tweede met dezelfde titel"),
        note("Bord", "", "{}", { kind: "canvas" }),
        note("Weg", "", "in de prullenbak", { deleted_at: "2026-12-08T01:00:00Z" }),
      ],
      [
        { name: "Bijlagen/schema.png", data: new Uint8Array([1, 2, 3]) },
        { name: ".obsidian/app.json", data: new Uint8Array([9]) },
      ],
    );
    const files = unzipSync(new Uint8Array(await blob.arrayBuffer()));
    expect(Object.keys(files).sort()).toEqual([
      ".obsidian/app.json",
      "Bijlagen/schema.png",
      "Bord.canvas",
      "Infra/Proxmox 1.md",
      "Infra/Proxmox.md",
    ]);
    expect(strFromU8(files["Infra/Proxmox.md"])).toBe("---\ntags: [infra]\n---\nZie [[NAS]] #homelab");
    expect(JSON.parse(strFromU8(files[".obsidian/app.json"]))).toEqual(OBSIDIAN_APP_SETTINGS);
    expect([...files["Bijlagen/schema.png"]]).toEqual([1, 2, 3]);
  });
});

describe("de instellingen van de dagnotitie (backlog 229)", () => {
  const daily = '{"folder":"Journal","format":"YYYY-MM-DD","template":"","autorun":false}';

  it("gaan mee in de export, als het bestand van Obsidian", async () => {
    const blob = exportZip([note("A")], [{ name: ".obsidian/daily-notes.json", data: new TextEncoder().encode(daily) }]);
    const files = unzipSync(new Uint8Array(await blob.arrayBuffer()));
    expect(Object.keys(files).sort()).toEqual([".obsidian/app.json", ".obsidian/daily-notes.json", "A.md"]);
    expect(strFromU8(files[".obsidian/daily-notes.json"])).toBe(daily);
  });

  it("komen mee bij het importeren van een kluis; de rest van .obsidian niet", async () => {
    const inVault = (path: string, text: string) => {
      const f = new File([text], path.split("/").pop()!);
      Object.defineProperty(f, "webkitRelativePath", { value: `Kluis/${path}` });
      return f;
    };
    const files = [
      inVault("Notitie.md", "# Hallo"),
      inVault(".obsidian/daily-notes.json", daily),
      inVault(".obsidian/app.json", "{}"),
      inVault(".trash/Weg.md", "weg"),
    ];
    const plan = await planImport(files, buildIndex([]));
    expect(plan.docs.map((d) => d.title)).toEqual(["Notitie"]);
    expect(plan.attachments.map((a) => a.name)).toEqual([".obsidian/daily-notes.json"]);
    // Heeft VaultX al instellingen, dan blijven die.
    const again = await planImport(files, buildIndex([]), [".obsidian/daily-notes.json"]);
    expect(again.attachments).toEqual([]);
    expect(again.skipped.map((x) => x.reason)).toContain("bijlage bestaat al");
  });
});

describe("de types van de eigenschappen (backlog 250)", () => {
  const types = '{"types":{"prijs":"number"}}';

  it("gaan mee in de export en komen mee bij het importeren van een kluis", async () => {
    const blob = exportZip([note("A")], [{ name: ".obsidian/types.json", data: new TextEncoder().encode(types) }]);
    const files = unzipSync(new Uint8Array(await blob.arrayBuffer()));
    expect(Object.keys(files).sort()).toEqual([".obsidian/app.json", ".obsidian/types.json", "A.md"]);
    const f = new File([types], "types.json");
    Object.defineProperty(f, "webkitRelativePath", { value: "Kluis/.obsidian/types.json" });
    const plan = await planImport([f], buildIndex([]));
    expect(plan.attachments.map((a) => a.name)).toEqual([".obsidian/types.json"]);
  });
});
