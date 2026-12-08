import { strFromU8, unzipSync } from "fflate";
import { describe, expect, it } from "vitest";
import { OBSIDIAN_APP_SETTINGS, exportZip } from "./importExport";
import type { Note } from "./model";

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
