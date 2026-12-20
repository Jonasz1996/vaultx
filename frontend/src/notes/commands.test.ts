import { beforeEach, describe, expect, it } from "vitest";
import { loadRecentCommands, pushRecentCommand, randomNote, rankCommands, titleFromSelection, type Command } from "./commands";

const cmd = (id: string, name: string): Command => ({ id, name, run: () => {} });
const LIST = [
  cmd("note:new", "Nieuwe notitie"),
  cmd("canvas:new", "Nieuw canvas"),
  cmd("daily:today", "Dagnotitie van vandaag openen"),
  cmd("template:abc", "Sjabloon invoegen: Dagnotitie"),
  cmd("view:graph", "Grafiek tonen"),
];
const ids = (r: ReturnType<typeof rankCommands>) => r.map((x) => x.command.id);

describe("commandopalet", () => {
  beforeEach(() => localStorage.clear());

  it("without a query: recent first, then the list order", () => {
    const r = rankCommands(LIST, "", ["view:graph", "gone", "canvas:new"]);
    expect(ids(r)).toEqual(["view:graph", "canvas:new", "note:new", "daily:today", "template:abc"]);
    expect(r.map((x) => x.recent)).toEqual([true, true, false, false, false]);
  });

  it("with a query: every word must occur, best first", () => {
    expect(ids(rankCommands(LIST, "nieuw", []))).toEqual(["canvas:new", "note:new"]);
    expect(ids(rankCommands(LIST, "sjabloon dag", []))).toEqual(["template:abc"]);
    expect(ids(rankCommands(LIST, "dag", [])).slice(0, 2)).toEqual(["daily:today", "template:abc"]);
    expect(ids(rankCommands(LIST, "graf", []))).toEqual(["view:graph"]);
    expect(rankCommands(LIST, "xyz", [])).toEqual([]);
  });

  it("recent wins a tie", () => {
    const two = [cmd("a", "Tonen A"), cmd("b", "Tonen B")];
    expect(ids(rankCommands(two, "tonen", ["b"]))).toEqual(["b", "a"]);
  });

  it("remembers only ids, newest first, at most 10", () => {
    for (let i = 0; i < 12; i++) pushRecentCommand(`c${i}`);
    pushRecentCommand("c5");
    const list = loadRecentCommands();
    expect(list[0]).toBe("c5");
    expect(list).toHaveLength(10);
    expect(localStorage.getItem("vaultx.notes.commands")).not.toContain("Dagnotitie");
  });
});

describe("selectie naar nieuwe notitie", () => {
  it("takes the first heading, else the first line, without Markdown", () => {
    expect(titleFromSelection("Intro\n## Back-up van **pve1**\ntekst")).toBe("Back-up van pve1");
    expect(titleFromSelection("\n\n- [ ] Certificaat [[Infra/NPM|NPM]] vernieuwen\n")).toBe("Certificaat NPM vernieuwen");
    expect(titleFromSelection("> [!note] Let op: map/pad#kop")).toBe("Let op map pad kop");
    expect(titleFromSelection("")).toBe("");
  });

  it("cuts a long first line at a word boundary", () => {
    const t = titleFromSelection("Dit is een heel lange eerste regel die veel meer dan zestig tekens telt, echt waar");
    expect(t.length).toBeLessThanOrEqual(60);
    expect(t).toBe("Dit is een heel lange eerste regel die veel meer dan zestig");
  });
});

describe("willekeurige notitie", () => {
  const notes = [{ id: "a" }, { id: "b" }, { id: "c" }];
  it("never the open note when there is another", () => {
    expect(randomNote(notes, "a", () => 0)?.id).toBe("b");
    expect(randomNote(notes, "a", () => 0.999)?.id).toBe("c");
    expect(randomNote([{ id: "a" }], "a", () => 0.5)?.id).toBe("a");
    expect(randomNote([], null)).toBeNull();
  });
});
