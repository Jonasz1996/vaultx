import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { taskLines } from "./model";
import {
  addCard,
  addLane,
  archiveCard,
  boardIndent,
  cardMarkdown,
  editCard,
  formatDate,
  isKanban,
  laneTitleOk,
  moveCard,
  moveLane,
  parseKanban,
  removeCard,
  removeLane,
  renameLane,
  setLaneComplete,
  toggleCard,
  toggleTaskLine,
  type KanbanBoard,
} from "./kanban";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

// Precies zoals de Kanban-plugin (boardToMd) een bord schrijft, met een tab als inspringing.
const BOARD = [
  "---",
  "",
  "kanban-plugin: board",
  "",
  "---",
  "",
  "## Te doen",
  "",
  "- [ ] Back-up testen",
  "- [ ] Certificaat vernieuwen ^abc123",
  "\tmet een tweede regel",
  "",
  "",
  "",
  "## Bezig (2)",
  "",
  "- [/] Proxmox updaten",
  "",
  "",
  "",
  "## Klaar",
  "",
  "**Complete**",
  "- [x] NPM opgeruimd @{2026-12-01}",
  "",
  "",
  "",
  "## Leeg",
  "",
  "",
  "",
  "",
  "***",
  "",
  "## Archive",
  "",
  "- [x] Oud item",
  "",
  "%% kanban:settings",
  "```",
  '{"kanban-plugin":"board","list-collapse":[false,false,false,false],"new-card-insertion-method":"append"}',
  "```",
  "%%",
].join("\n");

const lane = (b: KanbanBoard, title: string) => b.lanes.find((l) => l.title === title)!;
const titles = (body: string) => parseKanban(body).lanes.map((l) => [l.title, l.cards.map((c) => c.text)]);

/** Welke regels verschillen (zelfde aantal regels verwacht). */
function changedLines(a: string, b: string): number[] {
  const x = a.split("\n");
  const y = b.split("\n");
  expect(y.length).toBe(x.length);
  return x.flatMap((l, i) => (l === y[i] ? [] : [i]));
}

describe("isKanban", () => {
  it("herkent de sleutel kanban-plugin met een waarde, zoals de plugin", () => {
    expect(isKanban(BOARD)).toBe(true);
    expect(isKanban("---\nkanban-plugin: basic\n---\n## A\n")).toBe(true);
    expect(isKanban("---\r\ntags: [x]\r\nkanban-plugin: 'list'\r\n---\r\n")).toBe(true);
    expect(isKanban("---\nkanban-plugin:\n---\n")).toBe(false);
    expect(isKanban("## Te doen\n- [ ] x\n")).toBe(false);
    expect(isKanban("---\ntags: kanban-plugin\n---\n")).toBe(false);
    expect(isKanban("tekst\n---\nkanban-plugin: board\n---\n")).toBe(false);
  });
});

describe("parseKanban", () => {
  it("leest kolommen, kaarten, Complete, maximum, archief en instellingen", () => {
    const b = parseKanban(BOARD);
    expect(b.lanes.map((l) => l.title)).toEqual(["Te doen", "Bezig", "Klaar", "Leeg"]);
    expect(lane(b, "Bezig").max).toBe(2);
    expect(lane(b, "Klaar").complete).toBe(true);
    expect(lane(b, "Te doen").complete).toBe(false);
    expect(lane(b, "Leeg").cards).toEqual([]);
    const [first, second] = lane(b, "Te doen").cards;
    expect(first).toMatchObject({ text: "Back-up testen", task: true, checked: false, mark: " ", blockId: null, start: 8, end: 9 });
    expect(second).toMatchObject({ text: "Certificaat vernieuwen\nmet een tweede regel", blockId: "abc123", indent: "\t", start: 9, end: 11 });
    expect(lane(b, "Bezig").cards[0]).toMatchObject({ mark: "/", checked: true });
    expect(b.archive?.cards.map((c) => c.text)).toEqual(["Oud item"]);
    expect(b.settings["new-card-insertion-method"]).toBe("append");
    expect(b.settingsLine).toBe(38);
    expect(boardIndent(b)).toBe("\t");
  });

  it("negeert koppen in code, tekst tussen kop en lijst en een tweede lijst, zoals de plugin", () => {
    const body = [
      "---",
      "kanban-plugin: board",
      "---",
      "Inleiding die geen kolom is.",
      "## A",
      "Uitleg bij de kolom.",
      "",
      "- [ ] een",
      "luie vervolgregel",
      "",
      "- [ ] twee",
      "",
      "    nog van twee",
      "",
      "Alinea na de lijst.",
      "",
      "- [ ] hoort niet bij het bord",
      "",
      "```",
      "## geen kolom",
      "```",
      "### B",
      "* [x] sterretje",
      "- [ ] andere lijst",
    ].join("\n");
    expect(titles(body)).toEqual([
      ["A", ["een\nluie vervolgregel", "twee\n\nnog van twee"]],
      ["B", ["sterretje"]],
    ]);
  });

  it("archief enkel na *** (anders gewoon een kolom); kapotte instellingen = leeg", () => {
    const body = "---\nkanban-plugin: board\n---\n## Archive\n- [ ] a\n\n%% kanban:settings\n```\n{kapot\n```\n%%\n";
    const b = parseKanban(body);
    expect(b.archive).toBeNull();
    expect(b.lanes[0].title).toBe("Archive");
    expect(b.settings).toEqual({});
  });

  it("gewone lijstitems, genummerde lijsten, lege kaarten en een vertaalde Complete", () => {
    const b = parseKanban("---\nkanban-plugin: board\n---\n## A\n\n__Fertiggestellt__\n1. eerste\n2) ander soort\n\n## B\n- [ ]\n- [x]\n");
    expect(b.lanes[0]).toMatchObject({ complete: true, bullet: "." });
    expect(b.lanes[0].cards.map((c) => [c.text, c.task])).toEqual([["eerste", false]]);
    expect(b.lanes[1].cards.map((c) => [c.text, c.checked])).toEqual([["", false], ["", true]]);
  });

  it("Complete in een langere alinea telt niet", () => {
    const b = parseKanban("---\nkanban-plugin: board\n---\n## A\n\n**Complete**\nmeer tekst\n\n- [ ] x\n");
    expect(b.lanes[0].complete).toBe(false);
    expect(b.lanes[0].cards).toHaveLength(1);
  });

  it("kent de regel van de tekst in een kaart (voor taken in een kaart)", () => {
    const body = "---\nkanban-plugin: board\n---\n## A\n- [ ] kaart\n    - [ ] deeltaak\n    - [x] klaar\n- [ ] oud<br>formaat\n";
    const [card, old] = parseKanban(body).lanes[0].cards;
    const lines = body.split("\n");
    const k = taskLines(card.text)[0];
    expect(lines[card.textStart! + k]).toBe("    - [ ] deeltaak");
    expect(old.text).toBe("oud\nformaat");
    expect(old.textStart).toBeNull();
  });
});

describe("moveCard", () => {
  it("naar een Complete-kolom vinkt af en verandert verder niets", () => {
    const b = parseKanban(BOARD);
    const out = moveCard(BOARD, { lane: lane(b, "Te doen"), index: 0 }, { lane: lane(b, "Klaar"), index: 1 });
    expect(out).toBe(BOARD.replace("- [ ] Back-up testen\n", "").replace("- [x] NPM opgeruimd @{2026-12-01}\n", "- [x] NPM opgeruimd @{2026-12-01}\n- [x] Back-up testen\n"));
    expect(titles(out)[2]).toEqual(["Klaar", ["NPM opgeruimd @{2026-12-01}", "Back-up testen"]]);
  });

  it("uit een Complete-kolom weer open; een kaart met vervolgregels en blok-id gaat in zijn geheel mee", () => {
    const b = parseKanban(BOARD);
    const back = moveCard(BOARD, { lane: lane(b, "Klaar"), index: 0 }, { lane: lane(b, "Te doen"), index: 0 });
    expect(back).toContain("## Te doen\n\n- [ ] NPM opgeruimd @{2026-12-01}\n- [ ] Back-up testen");
    expect(back).toContain("**Complete**\n\n\n\n## Leeg");
    const up = moveCard(BOARD, { lane: lane(b, "Te doen"), index: 1 }, { lane: lane(b, "Te doen"), index: 0 });
    expect(up).toContain("## Te doen\n\n- [ ] Certificaat vernieuwen ^abc123\n\tmet een tweede regel\n- [ ] Back-up testen\n\n");
  });

  it("tussen gewone kolommen blijft het vinkje zoals het is; heen en terug = byte voor byte hetzelfde", () => {
    const b = parseKanban(BOARD);
    const there = moveCard(BOARD, { lane: lane(b, "Bezig"), index: 0 }, { lane: lane(b, "Te doen"), index: 2 });
    expect(there).toContain("\tmet een tweede regel\n- [/] Proxmox updaten\n");
    const b2 = parseKanban(there);
    expect(moveCard(there, { lane: lane(b2, "Te doen"), index: 2 }, { lane: lane(b2, "Bezig"), index: 0 })).toBe(BOARD);
    for (const l of b.lanes) {
      l.cards.forEach((_, i) => {
        expect(moveCard(BOARD, { lane: l, index: i }, { lane: l, index: i })).toBe(BOARD);
        expect(moveCard(BOARD, { lane: l, index: i }, { lane: l, index: i + 1 })).toBe(BOARD);
      });
    }
  });

  it("naar een lege kolom: zoals de plugin, na de lege regel onder de kop", () => {
    const b = parseKanban(BOARD);
    const out = moveCard(BOARD, { lane: lane(b, "Te doen"), index: 0 }, { lane: lane(b, "Leeg"), index: 0 });
    expect(out).toContain("## Leeg\n\n- [ ] Back-up testen\n\n\n\n***");
    expect(parseKanban(out).archive?.cards).toHaveLength(1);
    // Een alinea onder de kop gaat niet bij de kaart horen.
    const body = "---\nkanban-plugin: board\n---\n## A\n- [ ] x\n## B\n\nUitleg\n";
    const b2 = parseKanban(body);
    const moved = moveCard(body, { lane: b2.lanes[0], index: 0 }, { lane: b2.lanes[1], index: 0 });
    expect(moved).toBe("---\nkanban-plugin: board\n---\n## A\n## B\n\n- [ ] x\n\nUitleg\n");
    expect(titles(moved)).toEqual([["A", []], ["B", ["x"]]]);
  });

  it("past het lijstteken aan aan de lijst waar de kaart in komt", () => {
    const body = "---\nkanban-plugin: board\n---\n## A\n* [ ] ster\n## B\n- [ ] streep\n## C\n1. een\n2. twee\n";
    const b = parseKanban(body);
    const out = moveCard(body, { lane: b.lanes[0], index: 0 }, { lane: b.lanes[1], index: 1 });
    expect(out).toContain("## B\n- [ ] streep\n- [ ] ster\n");
    const num = moveCard(body, { lane: b.lanes[1], index: 0 }, { lane: b.lanes[2], index: 2 });
    expect(num).toContain("2. twee\n3. [ ] streep");
    expect(titles(num)[2]).toEqual(["C", ["een", "twee", "streep"]]);
  });

  it("houdt CRLF", () => {
    const crlf = BOARD.replace(/\n/g, "\r\n");
    const b = parseKanban(crlf);
    const out = moveCard(crlf, { lane: lane(b, "Te doen"), index: 0 }, { lane: lane(b, "Klaar"), index: 1 });
    expect(out).not.toMatch(/[^\r]\n/);
    expect(out.replace(/\r\n/g, "\n")).toContain("- [x] NPM opgeruimd @{2026-12-01}\n- [x] Back-up testen\n");
  });
});

describe("toggleCard, addCard, editCard, removeCard", () => {
  it("afvinken verandert één teken", () => {
    const b = parseKanban(BOARD);
    const out = toggleCard(BOARD, { lane: lane(b, "Te doen"), index: 0 });
    expect(changedLines(BOARD, out)).toEqual([8]);
    expect(out.split("\n")[8]).toBe("- [x] Back-up testen");
    expect(toggleCard(out, { lane: lane(parseKanban(out), "Te doen"), index: 0 })).toBe(BOARD);
    const plain = "---\nkanban-plugin: board\n---\n## A\n- gewoon\n";
    expect(toggleCard(plain, { lane: parseKanban(plain).lanes[0], index: 0 })).toBe("---\nkanban-plugin: board\n---\n## A\n- [x] gewoon\n");
  });

  it("taak in een kaart afvinken raakt enkel die regel", () => {
    const body = "---\nkanban-plugin: board\n---\n## A\n- [ ] kaart\n    - [ ] deeltaak\n";
    expect(toggleTaskLine(body, 5)).toBe(body.replace("    - [ ] deeltaak", "    - [x] deeltaak"));
    expect(toggleTaskLine(body, 3)).toBe(body);
  });

  it("nieuwe kaarten: achteraan, bovenaan, in een lege kolom en meerdere regels", () => {
    const b = parseKanban(BOARD);
    expect(addCard(BOARD, lane(b, "Klaar"), "Nieuw")).toContain("- [x] NPM opgeruimd @{2026-12-01}\n- [x] Nieuw\n\n");
    expect(addCard(BOARD, lane(b, "Te doen"), "Eerst", { top: true })).toContain("## Te doen\n\n- [ ] Eerst\n- [ ] Back-up testen");
    const empty = addCard(BOARD, lane(b, "Leeg"), "Regel een\nRegel twee", { indent: boardIndent(b) });
    expect(empty).toContain("## Leeg\n\n- [ ] Regel een\n\tRegel twee\n\n\n\n***");
    expect(titles(empty)[3]).toEqual(["Leeg", ["Regel een\nRegel twee"]]);
    expect(addCard(BOARD, lane(b, "Leeg"), "   ")).toBe(BOARD);
  });

  it("tekst wijzigen houdt het vinkje en de blok-id", () => {
    const b = parseKanban(BOARD);
    const out = editCard(BOARD, { lane: lane(b, "Te doen"), index: 1 }, "Certificaat vernieuwen\nvoor 31/12\nen herladen");
    expect(out).toContain("- [ ] Certificaat vernieuwen ^abc123\n\tvoor 31/12\n\ten herladen\n\n\n\n## Bezig");
    expect(editCard(BOARD, { lane: lane(b, "Te doen"), index: 0 }, "Back-up testen")).toBe(BOARD);
    expect(editCard(BOARD, { lane: lane(b, "Te doen"), index: 0 }, "")).toBe(BOARD);
  });

  it("verwijderen haalt enkel de regels van de kaart weg", () => {
    const b = parseKanban(BOARD);
    expect(removeCard(BOARD, { lane: lane(b, "Te doen"), index: 1 })).toBe(BOARD.replace("- [ ] Certificaat vernieuwen ^abc123\n\tmet een tweede regel\n", ""));
  });
});

describe("archiveCard", () => {
  it("in het bestaande archief", () => {
    const b = parseKanban(BOARD);
    const out = archiveCard(BOARD, b, { lane: lane(b, "Klaar"), index: 0 });
    expect(out).toContain("## Archive\n\n- [x] Oud item\n- [x] NPM opgeruimd @{2026-12-01}\n\n%% kanban:settings");
    expect(lane(parseKanban(out), "Klaar").cards).toEqual([]);
  });

  it("maakt het archief aan vóór de instellingen, met datum als het bord dat vraagt", () => {
    const body = [
      "---",
      "kanban-plugin: board",
      "---",
      "## Klaar",
      "- [x] Klus ^k1",
      "%% kanban:settings",
      "```",
      '{"kanban-plugin":"board","archive-with-date":true,"archive-date-separator":"-","date-format":"DD/MM/YYYY"}',
      "```",
      "%%",
    ].join("\n");
    const b = parseKanban(body);
    const out = archiveCard(body, b, { lane: b.lanes[0], index: 0 }, new Date(2026, 11, 8, 9, 5));
    expect(out).toBe(
      [
        "---",
        "kanban-plugin: board",
        "---",
        "## Klaar",
        "",
        "",
        "",
        "***",
        "",
        "## Archive",
        "",
        "- [x] 08/12/2026 09:05 - Klus ^k1",
        "",
        "",
        "%% kanban:settings",
        "```",
        '{"kanban-plugin":"board","archive-with-date":true,"archive-date-separator":"-","date-format":"DD/MM/YYYY"}',
        "```",
        "%%",
      ].join("\n"),
    );
    const again = parseKanban(out);
    expect(again.archive?.cards.map((c) => c.text)).toEqual(["08/12/2026 09:05 - Klus"]);
    expect(again.lanes.map((l) => l.title)).toEqual(["Klaar"]);
  });

  it("zonder instellingen achteraan", () => {
    const body = "---\nkanban-plugin: board\n---\n## A\n\n- [ ] x\n- [ ] y\n";
    const b = parseKanban(body);
    expect(archiveCard(body, b, { lane: b.lanes[0], index: 0 })).toBe("---\nkanban-plugin: board\n---\n## A\n\n- [ ] y\n\n\n\n***\n\n## Archive\n\n- [ ] x\n");
  });
});

describe("hulpjes", () => {
  it("formatDate kent de moment-tokens van een archiefdatum", () => {
    const d = new Date(2026, 0, 5, 14, 7, 9);
    expect(formatDate("YYYY-MM-DD HH:mm", d)).toBe("2026-01-05 14:07");
    expect(formatDate("D/M/YY h:mm:ss a [uur]", d)).toBe("5/1/26 2:07:09 pm uur");
  });

  it("cardMarkdown toont datums en tijden van de plugin", () => {
    expect(cardMarkdown("Vergadering @{2026-12-24} @@{09:30}")).toBe("Vergadering 📅 2026-12-24 🕓 09:30");
    expect(cardMarkdown("mail@{x}")).toBe("mail@{x}");
  });
});

describe("kolommen", () => {
  it("adds a lane after the last one, before the archive, in the format of the plugin", () => {
    const b = parseKanban(BOARD);
    const next = addLane(BOARD, b, "Wachten", 2);
    expect(titles(next).map((t) => t[0])).toEqual(["Te doen", "Bezig", "Klaar", "Leeg", "Wachten"]);
    expect(lane(parseKanban(next), "Wachten").max).toBe(2);
    expect(next).toContain("## Leeg\n\n\n\n## Wachten (2)\n\n\n\n***\n\n## Archive");
    // Het archief en de instellingen blijven byte voor byte gelijk.
    // Het archief blijft gelijk; de instellingen krijgen een vijfde (open) kolom in list-collapse.
    expect(next.slice(next.indexOf("***"), next.indexOf("%%"))).toBe(BOARD.slice(BOARD.indexOf("***"), BOARD.indexOf("%%")));
    expect(parseKanban(next).settings["list-collapse"]).toEqual([false, false, false, false, false]);
    expect(parseKanban(next).archive?.cards.map((c) => c.text)).toEqual(["Oud item"]);
  });

  it("adds a lane to a board without lanes and at the end of a note", () => {
    const empty = "---\n\nkanban-plugin: board\n\n---\n\n";
    const one = addLane(empty, parseKanban(empty), "Te doen");
    expect(titles(one)).toEqual([["Te doen", []]]);
    expect(one).toBe("---\n\nkanban-plugin: board\n\n---\n\n## Te doen\n");
    const two = addLane(one, parseKanban(one), "Klaar");
    expect(titles(two).map((t) => t[0])).toEqual(["Te doen", "Klaar"]);
    const card = addCard(two, lane(parseKanban(two), "Klaar"), "Eerste");
    expect(titles(card)).toEqual([["Te doen", []], ["Klaar", ["Eerste"]]]);
  });

  it("refuses an empty name or the name of the archive", () => {
    const b = parseKanban(BOARD);
    expect(laneTitleOk("  ")).toBe(false);
    expect(laneTitleOk("Archive")).toBe(false);
    expect(addLane(BOARD, b, " ")).toBe(BOARD);
    expect(renameLane(BOARD, lane(b, "Klaar"), "Archive")).toBe(BOARD);
  });

  it("renames only the heading line and keeps the level and the maximum", () => {
    const b = parseKanban(BOARD);
    const next = renameLane(BOARD, lane(b, "Bezig"), "Onderhanden");
    expect(changedLines(BOARD, next)).toEqual([14]);
    expect(next.split("\n")[14]).toBe("## Onderhanden (2)");
    const nomax = renameLane(BOARD, lane(b, "Bezig"), "Bezig", 0);
    expect(nomax.split("\n")[14]).toBe("## Bezig");
    expect(renameLane(BOARD, lane(b, "Bezig"), "Bezig")).toBe(BOARD);
    const level3 = BOARD.replace("## Te doen", "### Te doen");
    expect(renameLane(level3, lane(parseKanban(level3), "Te doen"), "Nu").split("\n")[6]).toBe("### Nu");
  });

  it("turns Complete on and off", () => {
    const b = parseKanban(BOARD);
    const on = setLaneComplete(BOARD, lane(b, "Bezig"), true);
    expect(lane(parseKanban(on), "Bezig").complete).toBe(true);
    expect(lane(parseKanban(on), "Bezig").cards.map((c) => c.text)).toEqual(["Proxmox updaten"]);
    const off = setLaneComplete(on, lane(parseKanban(on), "Bezig"), false);
    expect(off).toBe(BOARD);
    const klaarOff = setLaneComplete(BOARD, lane(b, "Klaar"), false);
    expect(lane(parseKanban(klaarOff), "Klaar").complete).toBe(false);
    expect(lane(parseKanban(klaarOff), "Klaar").cards.map((c) => c.text)).toEqual(["NPM opgeruimd @{2026-12-01}"]);
  });

  it("removes a lane with its cards, the rest stays", () => {
    const b = parseKanban(BOARD);
    const next = removeLane(BOARD, b, lane(b, "Bezig"));
    expect(titles(next)).toEqual(titles(BOARD).filter((t) => t[0] !== "Bezig"));
    expect(next).toContain("met een tweede regel\n\n\n\n## Klaar");
    const last = removeLane(BOARD, b, lane(b, "Leeg"));
    expect(titles(last).map((t) => t[0])).toEqual(["Te doen", "Bezig", "Klaar"]);
    expect(last).toContain("NPM opgeruimd @{2026-12-01}\n\n\n\n***");
    expect(parseKanban(last).archive?.cards).toHaveLength(1);
  });

  it("moves a lane left and right, the cards come along unchanged", () => {
    const b = parseKanban(BOARD);
    const right = moveLane(BOARD, b, lane(b, "Te doen"), 1);
    expect(titles(right).map((t) => t[0])).toEqual(["Bezig", "Te doen", "Klaar", "Leeg"]);
    expect(titles(right)).toEqual([titles(BOARD)[1], titles(BOARD)[0], ...titles(BOARD).slice(2)]);
    expect(right.split("\n")).toHaveLength(BOARD.split("\n").length);
    // Terug naar links geeft weer precies het bord van voordien.
    expect(parseKanban(right).settings["list-collapse"]).toEqual([false, false, false, false]);
    const rb = parseKanban(right);
    expect(moveLane(right, rb, lane(rb, "Te doen"), -1)).toBe(BOARD);
    // De laatste kolom vóór het archief.
    const left = moveLane(BOARD, b, lane(b, "Leeg"), -1);
    expect(titles(left).map((t) => t[0])).toEqual(["Te doen", "Bezig", "Leeg", "Klaar"]);
    expect(lane(parseKanban(left), "Klaar").complete).toBe(true);
    expect(parseKanban(left).archive?.cards).toHaveLength(1);
    expect(moveLane(BOARD, b, lane(b, "Te doen"), -1)).toBe(BOARD);
  });

  it("moves the last lane of a note without blank lines at the end", () => {
    const body = "---\nkanban-plugin: board\n---\n## A\n- [ ] a\n## B\n- [ ] b";
    const b = parseKanban(body);
    const next = moveLane(body, b, b.lanes[1], -1);
    expect(titles(next)).toEqual([["B", ["b"]], ["A", ["a"]]]);
    expect(next).toBe("---\nkanban-plugin: board\n---\n## B\n- [ ] b\n\n## A\n- [ ] a");
  });
});

describe("kolommen en list-collapse", () => {
  const collapsed = BOARD.replace('"list-collapse":[false,false,false,false]', '"list-collapse":[true,false,false,true]');
  it("keeps the collapsed state with its lane when moving, removing and adding", () => {
    const b = parseKanban(collapsed);
    const moved = moveLane(collapsed, b, lane(b, "Te doen"), 1);
    expect(parseKanban(moved).settings["list-collapse"]).toEqual([false, true, false, true]);
    expect(parseKanban(moved).settings["new-card-insertion-method"]).toBe("append");
    const removed = removeLane(collapsed, b, lane(b, "Bezig"));
    expect(parseKanban(removed).settings["list-collapse"]).toEqual([true, false, true]);
    const added = addLane(collapsed, b, "Nieuw");
    expect(parseKanban(added).settings["list-collapse"]).toEqual([true, false, false, true, false]);
    // Terugzetten geeft weer precies hetzelfde bestand (de plugin schrijft compacte JSON).
    const mb = parseKanban(moved);
    expect(moveLane(moved, mb, lane(mb, "Te doen"), -1)).toBe(collapsed);
  });
});
