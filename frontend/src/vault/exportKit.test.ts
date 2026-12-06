import { describe, expect, it } from "vitest";
import { decryptExport } from "./crypto";
import { makeKit, NOTE_CHUNK, notesAsItems } from "./exportKit";

describe("noodkit met notities", () => {
  it("zet notities als beveiligde notities in een eigen map en splitst lange notities", () => {
    const long = Array.from({ length: 400 }, (_, i) => `Regel ${i} met wat tekst erin`).join("\n");
    const items = notesAsItems(
      [
        { title: "Runbook", folder: "Werk", body: "# Herstel\n- [ ] stap" },
        { title: "Lang", folder: "", body: long },
        { title: "Bord", folder: "", body: '{"nodes":[]}', kind: "canvas" },
      ],
      "map-1",
    );
    expect(items[0]).toMatchObject({ type: 2, name: "Werk/Runbook.md", folderId: "map-1", notes: "# Herstel\n- [ ] stap" });
    const parts = items.filter((i) => String(i.name).startsWith("Lang.md"));
    expect(parts.length).toBeGreaterThan(1);
    expect(parts.map((p) => p.notes).join("")).toBe(long);
    expect(parts.every((p) => String(p.notes).length <= NOTE_CHUNK)).toBe(true);
    expect(parts[0].name).toBe(`Lang.md (deel 1/${parts.length})`);
    expect(items.at(-1)?.name).toBe("Bord.canvas");
  });

  it("de export gaat open met het wachtwoord en bevat de notities", async () => {
    const kit = await makeKit([], [], "export-wachtwoord", "2026-12-06", [{ title: "A", folder: "", body: "tekst" }]);
    expect(kit.notes).toBe(1);
    const plain = JSON.parse(await decryptExport(kit.file, "export-wachtwoord"));
    expect(plain.folders).toEqual([expect.objectContaining({ name: "Notities (VaultX)" })]);
    expect(plain.items).toEqual([expect.objectContaining({ type: 2, name: "A.md", notes: "tekst", folderId: plain.folders[0].id })]);
  });
});
