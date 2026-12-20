import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { bucketOf, lineKey, locateTask, parseRule, parseTaskRef, parseTasks, shift, taskRef, toggleTaskAt } from "./tasks";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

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

describe("vinkjes buiten de notitie (```tasks, Dataview TASK)", () => {
  const body = "# Lijst\n- [ ] melk\n- [ ] brood\n```\n- [ ] brood\n```\n- [ ] kaas";

  it("verwijst naar notitie, regel en vingerafdruk", () => {
    const [melk] = parseTasks(note(body));
    expect(melk).toMatchObject({ noteId: "n1", line: 1, key: lineKey("- [ ] melk") });
    expect(parseTaskRef(taskRef(melk))).toEqual({ noteId: "n1", line: 1, key: melk.key });
    expect(parseTaskRef("n1:1")).toBeNull();
    expect(parseTaskRef("n1:x:abc")).toBeNull();
  });

  it("vindt de taak terug als er regels bij of af kwamen", () => {
    const [, brood] = parseTasks(note(body));
    expect(locateTask(body, brood.line, brood.key)).toBe(2);
    expect(locateTask("Bovenaan\nnog een\n" + body, brood.line, brood.key)).toBe(4);
    expect(locateTask(body.replace("# Lijst\n", ""), brood.line, brood.key)).toBe(1);
  });

  it("raakt nooit een andere regel: gewijzigde taak of enkel in een codeblok = -1", () => {
    const [melk, brood] = parseTasks(note(body));
    expect(locateTask(body.replace("- [ ] melk", "- [ ] havermelk"), melk.line, melk.key)).toBe(-1);
    expect(locateTask(body.replace("- [x] melk", ""), melk.line, lineKey("- [x] melk"))).toBe(-1);
    // Zonder de echte taak staat "brood" alleen nog in een codeblok: niet afvinken.
    expect(locateTask(body.replace("- [ ] brood\n```", "```"), brood.line, brood.key)).toBe(-1);
    expect(locateTask(body, 99, melk.key)).toBe(1);
  });

  it("kiest bij dubbele taken de dichtstbijzijnde", () => {
    const twice = "- [ ] melk\na\nb\nc\n- [ ] melk";
    expect(locateTask("x\n" + twice, 4, lineKey("- [ ] melk"))).toBe(5);
    expect(locateTask("x\n" + twice, 0, lineKey("- [ ] melk"))).toBe(1);
  });
});
