import { describe, expect, it } from "vitest";
import { taskLines } from "./model";
import {
  addCard,
  archiveCard,
  boardIndent,
  cardMarkdown,
  editCard,
  formatDate,
  isKanban,
  moveCard,
  parseKanban,
  removeCard,
  toggleCard,
  toggleTaskLine,
  type KanbanBoard,
} from "./kanban";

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
