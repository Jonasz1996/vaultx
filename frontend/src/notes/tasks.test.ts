import { describe, expect, it } from "vitest";
import { bucketOf, parseRule, parseTasks, shift, toggleTaskAt } from "./tasks";

const note = (body: string) => ({ id: "n1", title: "Notitie", folder: "", body, tags: [] }) as never;

describe("taken (zoals Obsidian Tasks)", () => {
  it("leest datums, prioriteit en herhaling", () => {
    const [t] = parseTasks(note("- [ ] Back-up testen ⏫ 🔁 every week 📅 2026-12-05"));
    expect(t).toMatchObject({ description: "Back-up testen", due: "2026-12-05", recurrence: "every week", status: "todo" });
    expect(t.priority).toBeLessThan(3);
  });

  it("afvinken van een herhalende taak maakt de volgende", () => {
    const body = "- [ ] Facturen 🔁 every month 📅 2026-11-30";
    const out = toggleTaskAt(body, 0, "2026-11-30").split("\n");
    expect(out).toHaveLength(2);
    expect(out[0]).toContain("📅 2026-12-30");
    expect(out[1]).toMatch(/^- \[x\] .*✅ 2026-11-30/);
  });

  it("kent Nederlandse herhalingen", () => {
    const r = parseRule("elke 2 weken")!;
    expect(shift("2026-11-30", r)).toBe("2026-12-14");
  });

  it("deelt in per dag", () => {
    const [late, today] = parseTasks(note("- [ ] a 📅 2026-11-01\n- [ ] b 📅 2026-11-30"));
    expect(bucketOf(late, "2026-11-30")).toBe("overdue");
    expect(bucketOf(today, "2026-11-30")).toBe("today");
  });
});
