// @vitest-environment jsdom
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { parseQuery, runDataview } from "./dataview";
import { renderBody } from "./markdown";
import { buildIndex } from "./model";
import { lineKey, locateTask, parseTaskRef } from "./tasks";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const note = (title: string, folder: string, body: string, updated = "2026-12-01T10:00:00Z") => ({
  v: 1 as const,
  title,
  folder,
  body,
  pinned: false,
  id: title,
  revision: 1,
  created_at: "2026-11-01T10:00:00Z",
  updated_at: updated,
  deleted_at: null,
});

const index = buildIndex([
  note("Proxmox", "Infra", "---\nstatus: klaar\nprioriteit: 2\ntags: [server]\n---\n# Proxmox\n#infra/hypervisor"),
  note("OPNsense", "Infra", "---\nstatus: bezig\nprioriteit: 1\n---\nZie [[Proxmox]] #infra"),
  note("Boodschappen", "", "melk #privé"),
  note("Index", "", "```dataview\nLIST FROM #infra\n```"),
]);
const names = (src: string) => runDataview(src, index).rows.map((r) => r.note.title);

describe("dataview-lite", () => {
  it("leest LIST, TABLE, FROM, WHERE, SORT en LIMIT", () => {
    const q = parseQuery(
      'TABLE status AS "Stand", prioriteit\nFROM "Infra"\nWHERE status != "klaar"\nSORT prioriteit DESC\nLIMIT 5',
    );
    expect(q).toMatchObject({ kind: "table", from: '"Infra"', where: 'status != "klaar"', limit: 5 });
    expect(q.columns).toEqual([
      { field: "status", label: "Stand" },
      { field: "prioriteit", label: "prioriteit" },
    ]);
    expect(q.sort).toEqual([{ field: "prioriteit", desc: true }]);
  });

  it("FROM met tags (ook geneste), mappen, links en uitsluiten", () => {
    expect(names("LIST FROM #infra")).toEqual(["OPNsense", "Proxmox"]);
    expect(names('LIST FROM "Infra" and -#infra/hypervisor')).toEqual(["OPNsense"]);
    expect(names("LIST FROM [[Proxmox]]")).toEqual(["OPNsense"]);
    expect(names('LIST FROM #privé or "Infra"')).toEqual(["Boodschappen", "OPNsense", "Proxmox"]);
  });

  it("WHERE, SORT en LIMIT", () => {
    expect(names('LIST WHERE status = "klaar"')).toEqual(["Proxmox"]);
    expect(names("LIST WHERE prioriteit < 2")).toEqual(["OPNsense"]);
    expect(names('LIST WHERE contains(file.tags, "#infra") and !contains(status, "klaar")')).toEqual(["OPNsense"]);
    expect(names("LIST WHERE status SORT prioriteit ASC")).toEqual(["OPNsense", "Proxmox"]);
    expect(names('LIST FROM "Infra" SORT file.name DESC LIMIT 1')).toEqual(["Proxmox"]);
  });

  it("LIST en TABLE lezen het concept van de open notitie: velden, inline velden en tags (backlog 128)", () => {
    const draft = "---\nstatus: klaar\nprioriteit: 3\n---\n# OPNsense\neigenaar:: Jonas\nZie [[Proxmox]] #infra #nieuw";
    const live = (n: { id: string; body: string }) => (n.id === "OPNsense" ? draft : n.body);
    const run = (src: string) => runDataview(src, index, live);
    // Bewaard: status bezig, prioriteit 1, geen eigenaar, geen #nieuw.
    expect(names('LIST WHERE status = "klaar"')).toEqual(["Proxmox"]);
    expect(run('LIST WHERE status = "klaar"').rows.map((r) => r.note.title)).toEqual(["OPNsense", "Proxmox"]);
    const table = run('TABLE prioriteit, eigenaar FROM "Infra" SORT prioriteit DESC');
    expect(table.rows.map((r) => [r.note.title, ...r.values])).toEqual([
      ["OPNsense", "3", "Jonas"],
      ["Proxmox", "2", null],
    ]);
    expect(run("LIST FROM #nieuw").rows.map((r) => r.note.title)).toEqual(["OPNsense"]);
    expect(names("LIST FROM #nieuw")).toEqual([]);
    expect(run('LIST WHERE contains(file.tags, "#nieuw")').rows.map((r) => r.note.title)).toEqual(["OPNsense"]);
    // Zonder verschil met de bewaarde tekst: dezelfde index, hetzelfde resultaat.
    const same = (n: { body: string }) => n.body;
    expect(runDataview('TABLE status FROM "Infra"', index, same)).toEqual(runDataview('TABLE status FROM "Infra"', index));
  });

  it("geeft een duidelijke fout bij onbekende syntaxis", () => {
    expect(runDataview("TASK status FROM #infra", index).error).toContain("TASK toont geen velden");
    expect(runDataview("CALENDAR file.ctime", index).error).toContain("LIST, TABLE of TASK");
    expect(runDataview("LIST FROM infra", index).error).toContain("FROM begrijpt");
  });

  it("rendert een tabel met links, enkel als de plugin aan staat", () => {
    const src = '```dataview\nTABLE status FROM "Infra"\n```';
    const on = renderBody(src, { index, apps: [], dataview: (s) => runDataview(s, index) });
    expect(on).toContain("<th>Bestand</th><th>status</th>");
    expect(on).toContain('data-note="OPNsense"');
    expect(on).toContain("2 resultaten");
    const off = renderBody(src, { index, apps: [] });
    expect(off).toContain("TABLE status");
    expect(off).not.toContain("<table>");
  });
});

describe("dataview-lite: inline velden", () => {
  const idx = buildIndex([
    note(
      "Server A",
      "Infra",
      "# A\nrol:: hypervisor\n- **ram**:: 64\nTekst met [eigenaar:: Jonas] erin.\n`code:: niet`",
    ),
    note("Server B", "Infra", "rol:: firewall\nram:: 8\nrol:: router"),
  ]);
  const run = (src: string) => runDataview(src, idx);

  it("leest sleutel:: waarde, ook vet, in lijsten en tussen haakjes", () => {
    const r = run('TABLE rol, ram, eigenaar FROM "Infra"');
    expect(r.rows.map((x) => x.values)).toEqual([
      ["hypervisor", "64", "Jonas"],
      [["firewall", "router"], "8", null],
    ]);
  });

  it("werkt in WHERE en SORT, en niet in code", () => {
    expect(run("LIST WHERE ram > 16").rows.map((x) => x.note.title)).toEqual(["Server A"]);
    expect(run("LIST SORT ram ASC").rows.map((x) => x.note.title)).toEqual(["Server B", "Server A"]);
    expect(run("LIST WHERE code").rows).toEqual([]);
  });
});

describe("dataview-lite: TASK (backlog 101)", () => {
  const idx = buildIndex([
    note(
      "Werk",
      "Infra",
      "#werk\n- [ ] Backup testen 📅 2026-12-10\n- [x] Proxmox updaten ✅ 2026-12-01\n- [/] OPNsense #dringend\n```\n- [ ] in code\n```",
    ),
    note("Thuis", "", "- [ ] Lampen\n- [-] Oude taak"),
    note("Lijst", "", "```dataview\nTASK FROM #werk WHERE !completed\n```"),
  ]);
  const texts = (src: string) =>
    (runDataview(src, idx).tasks ?? []).map((g) => `${g.note.title}: ${g.tasks.map((t) => t.description).join(" | ")}`);

  it("toont open taken per notitie, met WHERE op taakvelden", () => {
    expect(texts("TASK FROM #werk WHERE !completed")).toEqual(["Werk: Backup testen | OPNsense #dringend"]);
    expect(texts("TASK WHERE completed")).toEqual(["Werk: Proxmox updaten"]);
    expect(texts('TASK WHERE status = "-"')).toEqual(["Thuis: Oude taak"]);
    expect(texts('TASK WHERE contains(tags, "dringend")')).toEqual(["Werk: OPNsense #dringend"]);
    expect(texts("TASK WHERE due")).toEqual(["Werk: Backup testen"]);
    expect(texts('TASK WHERE file.folder = "Infra" and !completed LIMIT 1')).toEqual(["Werk: Backup testen"]);
    expect(texts("TASK WHERE !checked SORT text DESC")).toEqual(["Thuis: Lampen", "Werk: Backup testen"]);
    expect(texts("TASK WHERE !completed and !due")).toEqual(["Thuis: Lampen | Oude taak", "Werk: OPNsense #dringend"]);
  });

  it("rendert vinkjes die naar de juiste regel in de juiste notitie wijzen (backlog 111)", () => {
    const html = renderBody(idx.notes.find((n) => n.title === "Lijst")!.body, {
      index: idx,
      apps: [],
      dataview: (s) => runDataview(s, idx),
    });
    expect(html).toContain('data-note="Werk"');
    expect(html).toContain("Backup testen");
    expect(html).toContain("📅 2026-12-10");
    expect(html).toContain("2 taken");
    const refs = [...html.matchAll(/<input type="checkbox" aria-label="Taak afvinken" data-task-ref="([^"]+)">/g)].map((m) => m[1]);
    const werk = idx.byId.get("Werk")!.body.split("\n");
    expect(refs.map(parseTaskRef)).toEqual([
      { noteId: "Werk", line: 1, key: lineKey(werk[1]) },
      { noteId: "Werk", line: 3, key: lineKey(werk[3]) },
    ]);
    // Geen in-notitievinkje: die tellen de taken van de notitie zelf.
    expect(html).not.toContain("data-task=");
    expect(html).not.toContain("disabled");
    expect(html).not.toContain("Lampen");
  });

  it("leest de open notitie uit het concept, zodat de regels kloppen", () => {
    const draft = "Nieuwe regel bovenaan\n" + idx.byId.get("Werk")!.body;
    const live = (n: { id: string; body: string }) => (n.id === "Werk" ? draft : n.body);
    const [g] = runDataview("TASK FROM #werk WHERE !completed", idx, live).tasks!;
    expect(g.tasks.map((t) => t.line)).toEqual([2, 4]);
    const lines = draft.split("\n");
    expect(g.tasks.every((t) => locateTask(draft, t.line, t.key) === t.line && lineKey(lines[t.line]) === t.key)).toBe(true);
  });
});
