import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { loadAll, setLocale } from "../i18n";
import { decryptExport } from "./crypto";
import { kitSheet, makeKit, NOTE_CHUNK, notesAsItems } from "./exportKit";

beforeAll(async () => {
  await loadAll();
  setLocale("nl");
});
afterAll(() => setLocale("en"));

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

describe("afdrukblad van de noodkit", () => {
  const kit = { file: "{}", fileName: "vaultx-noodkit-2026-12-14.json", items: 1200, attachments: 3, notes: 2 };
  const opts = { email: "a<b@example.com", url: "https://vaultx.example.com", today: "2026-12-14" };

  it("in het Nederlands, met getallen en meervoud van de taal", async () => {
    const html = await kitSheet(kit, opts);
    expect(html).toContain('<html lang="nl">');
    expect(html).toContain("<title>VaultX-noodkit 2026-12-14</title>");
    expect(html).toContain('1.200 items en 2 notities (map &#34;Notities (VaultX)&#34;) (zonder 3 bijlagen: bewaar die apart)');
    expect(html).toContain("PBKDF2-SHA256 600.000 iteraties");
    expect(html).toContain("a&#60;b@example.com");
    expect(html).toContain("Of met de CLI: <code>bw import bitwardenjson vaultx-noodkit-2026-12-14.json</code>.");
  });

  it("in het Engels", async () => {
    setLocale("en");
    try {
      const html = await kitSheet({ ...kit, notes: 0, attachments: 1 }, opts);
      expect(html).toContain('<html lang="en">');
      expect(html).toContain("<h1>VaultX emergency kit</h1>");
      expect(html).toContain("<td>1,200 items (without 1 attachment: keep those separately)</td>");
      expect(html).toContain("PBKDF2-SHA256 with 600,000 iterations");
      expect(html).toContain("Tools &#62; Import data &#62; &#34;Bitwarden (json)&#34;");
      expect(html).toContain("(<code>sha256sum vaultx-noodkit-2026-12-14.json</code>)");
      expect(html).not.toMatch(/bijlage|wachtwoord|Terugzetten/);
      expect(notesAsItems([{ title: "", folder: "", body: "x".repeat(6000) }], "m")[0].name).toBe("Untitled.md (part 1/2)");
    } finally {
      setLocale("nl");
    }
  });
});
