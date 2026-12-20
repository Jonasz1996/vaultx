import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { lineDiff } from "../diff";
import type { Note } from "./model";
import type { NoteVersion } from "./store";
import { ordered, otherEntry, sameContent, titleChange, versionEntries, versionText } from "./versions";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const note: Note = {
  v: 1,
  id: "n1",
  title: "Proxmox herstel",
  folder: "",
  body: "Zie [[runbook]]\n- [ ] back-up testen\n- [x] restore proberen",
  pinned: false,
  revision: 7,
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-08T10:00:00Z",
  deleted_at: null,
};

function version(revision: number, body: string, title = note.title): NoteVersion {
  return { v: 1, title, folder: "", body, pinned: false, revision, saved_at: `2026-12-0${revision}T09:00:00Z` };
}

describe("notitieversies vergelijken (backlog 158)", () => {
  const versions = [version(2, "Zie [[runbook]]", "Proxmox"), version(5, "Zie [[runbook]]\n- [ ] back-up testen")];
  const entries = versionEntries(note, versions);

  it("zet de huidige versie bovenaan en de bewaarde nieuwste eerst", () => {
    expect(entries.map((e) => e.revision)).toEqual([7, 5, 2]);
    expect(entries[0].version).toBeUndefined();
    expect(entries[1].version?.revision).toBe(5);
  });

  it("vergelijkt standaard met de vorige versie, en bij de oudste met de volgende", () => {
    expect(otherEntry(entries, 0, null)?.revision).toBe(5);
    expect(otherEntry(entries, 2, null)?.revision).toBe(5);
    // Een gekozen andere kant blijft, ook als je een andere versie in de lijst kiest ...
    expect(otherEntry(entries, 1, 2)?.revision).toBe(2);
    expect(otherEntry(entries, 0, 2)?.revision).toBe(2);
    // ... maar niet met zichzelf.
    expect(otherEntry(entries, 2, 2)?.revision).toBe(5);
  });

  it("vergelijkt altijd van oud naar nieuw, met de titel erbij", () => {
    const [older, newer] = ordered(entries[0], entries[2]);
    expect([older.revision, newer.revision]).toEqual([2, 7]);
    expect(titleChange(older, newer)).toBe(' De titel veranderde van "Proxmox" naar "Proxmox herstel".');
    expect(titleChange(entries[1], entries[0])).toBe("");
    const diff = lineDiff(versionText(older), versionText(newer))!;
    expect(diff.filter((l) => l.kind === "add").map((l) => l.text)).toEqual(["- [ ] back-up testen", "- [x] restore proberen"]);
  });

  it("weet wanneer terugzetten niets verandert", () => {
    expect(sameContent(entries[0], entries[1])).toBe(false);
    const same = versionEntries(note, [version(6, note.body)]);
    expect(sameContent(same[0], same[1])).toBe(true);
    const renamed = versionEntries(note, [version(6, note.body, "Andere titel")]);
    expect(sameContent(renamed[0], renamed[1])).toBe(false);
  });

  it("vergelijkt bij een canvas de tekst van de kaarten", () => {
    const canvas = { ...note, kind: "canvas" as const, body: JSON.stringify({ nodes: [{ id: "a", type: "text", text: "Kaart een" }], edges: [] }) };
    const [cur] = versionEntries(canvas, []);
    expect(versionText(cur)).toContain("Kaart een");
  });
});
