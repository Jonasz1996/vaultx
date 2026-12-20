import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { BDate, formatDate, parseDate, parseExpr, runBase, Unsupported, type BaseResult } from "./bases";
import { buildIndex, type Note } from "./model";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const note = (title: string, folder: string, body: string, kind?: "canvas"): Note => ({
  v: 1,
  title,
  folder,
  body,
  pinned: false,
  ...(kind ? { kind } : {}),
  id: title,
  revision: 1,
  created_at: "2026-11-01T10:00:00Z",
  updated_at: "2026-12-01T10:00:00Z",
  deleted_at: null,
});

const index = buildIndex([
  note("Proxmox", "Infra", "---\nstatus: klaar\nprioriteit: 2\nprijs: 450\ngekocht: 2024-03-01\ntags: [server]\n---\n# Proxmox\n#infra/hypervisor"),
  note("OPNsense", "Infra/Netwerk", '---\nstatus: bezig\nprioriteit: 1\nprijs: 120.5\ngekocht: 2025-06-15\nbuur: "[[Proxmox]]"\nactief: true\n---\nZie [[Proxmox]] #infra'),
  note("TrueNAS", "Infra", "---\nstatus: bezig\nprioriteit: 3\n---\n#infra #opslag"),
  note("Boodschappen", "", "melk #privé"),
  note("Plan", "Infra", '{"nodes":[{"id":"a","type":"text","text":"#infra op een canvas","x":0,"y":0,"width":10,"height":10}],"edges":[]}', "canvas"),
]);

const NOW = new Date(2026, 11, 8, 12, 0).getTime();
const run = (src: string, opts: Parameters<typeof runBase>[2] = {}) => runBase(src, index, { now: NOW, ...opts });
const titles = (r: BaseResult) => r.groups.flatMap((g) => g.rows.map((row) => row.note.title));
const cells = (r: BaseResult) => r.groups.flatMap((g) => g.rows.map((row) => row.cells.map((c) => c.parts.map((p) => p.text).join(""))));

describe("Obsidian Bases", () => {
  it("filtert met and, or en not, ook genest, en sorteert op meerdere kolommen", () => {
    const r = run(`filters:
  and:
    - file.hasTag("infra")
    - not:
        - file.ext == "canvas"
views:
  - type: table
    name: Infra
    order: [file.name, status, prioriteit]
    sort:
      - property: status
        direction: DESC
      - property: prioriteit
        direction: ASC
`);
    expect(r.error).toBeUndefined();
    expect(r.view).toBe("Infra");
    expect(r.columns.map((c) => c.label)).toEqual(["Naam", "status", "prioriteit"]);
    expect(titles(r)).toEqual(["Proxmox", "OPNsense", "TrueNAS"]);
    expect(cells(r)[0]).toEqual(["Proxmox", "klaar", "2"]);
    expect(r.groups[0].rows[0].cells[0].parts).toEqual([{ text: "Proxmox", noteId: "Proxmox" }]);
    expect(r.notices).toEqual([]);

    // or met een lege lijst laat alles door; not met twee voorwaarden sluit beide uit.
    expect(titles(run("filters:\n  or: []"))).toEqual(["Boodschappen", "OPNsense", "Plan", "Proxmox", "TrueNAS"]);
    expect(titles(run('filters:\n  not:\n    - file.inFolder("Infra")\n    - file.hasTag("privé")'))).toEqual([]);
  });

  it("geneste tags, mappen, links en eigenschappen", () => {
    expect(titles(run('filters: file.hasTag("infra/hypervisor")'))).toEqual(["Proxmox"]);
    expect(titles(run('filters: file.hasTag("opslag", "privé")'))).toEqual(["Boodschappen", "TrueNAS"]);
    expect(titles(run('filters: file.inFolder("Infra/Netwerk")'))).toEqual(["OPNsense"]);
    expect(titles(run('filters: file.folder == "Infra"'))).toEqual(["Plan", "Proxmox", "TrueNAS"]);
    expect(titles(run('filters: file.hasLink("Proxmox")'))).toEqual(["OPNsense"]);
    expect(titles(run("filters: file.hasLink(this.file)", { self: index.byId.get("Proxmox") }))).toEqual(["OPNsense"]);
    expect(titles(run("filters: this.file.backlinks.contains(file)", { self: index.byId.get("Proxmox") }))).toEqual(["OPNsense"]);
    expect(titles(run('filters: file.hasProperty("buur")'))).toEqual(["OPNsense"]);
    expect(titles(run("filters: buur == link(\"Proxmox\")"))).toEqual(["OPNsense"]);
    expect(titles(run("filters: actief"))).toEqual(["OPNsense"]);
    expect(titles(run("filters: '!actief && file.ext == \"md\"'"))).toEqual(["Boodschappen", "Proxmox", "TrueNAS"]);
  });

  it("vergelijkt getallen, tekst en datums", () => {
    expect(titles(run("filters: prioriteit >= 2"))).toEqual(["Proxmox", "TrueNAS"]);
    expect(titles(run('filters: prijs > "200"'))).toEqual(["Proxmox"]);
    expect(titles(run('filters: status != "bezig" && status'))).toEqual(["Proxmox"]);
    expect(titles(run('filters: gekocht < date("2025-01-01")'))).toEqual(["Proxmox"]);
    expect(titles(run('filters: gekocht > today() - "2 years"'))).toEqual(["OPNsense"]);
    expect(titles(run('filters: gekocht == "2025-06-15"'))).toEqual(["OPNsense"]);
    expect(titles(run('filters: file.mtime > now() - "30 days"'))).toHaveLength(5);
    expect(titles(run('filters: status.contains("ez") && status.startsWith("b")'))).toEqual(["OPNsense", "TrueNAS"]);
    expect(titles(run('filters: gekocht.year == 2024'))).toEqual(["Proxmox"]);
  });

  it("formules, ook op elkaar, met eigen kolomnamen en een fout per kolom", () => {
    const r = run(`filters: prijs
formulas:
  btw: prijs * 0.21
  totaal: (prijs + formula.btw).toFixed(2) + " euro"
  dagen: (today() - gekocht) / 86400000
  lus: formula.lus + 1
  maand: gekocht.format("MMMM YYYY")
properties:
  formula.totaal:
    displayName: Met btw
views:
  - type: table
    order: [file.basename, formula.totaal, formula.maand, formula.lus]
`);
    expect(r.columns.map((c) => c.label)).toEqual(["Naam", "Met btw", "maand", "lus"]);
    expect(cells(r)).toEqual([
      ["OPNsense", "145.81 euro", "juni 2025", ""],
      ["Proxmox", "544.50 euro", "maart 2024", ""],
    ]);
    expect(r.groups[0].rows[0].cells[3].error).toMatch(/verwijst naar zichzelf/);
    expect(r.notices).toEqual(["Kolom lus: formule lus verwijst naar zichzelf."]);
  });

  it("groepeert, beperkt en vat samen", () => {
    const r = run(`filters: file.hasTag("infra") && file.ext == "md"
views:
  - type: table
    order: [file.name, prioriteit, prijs, gekocht]
    groupBy:
      property: status
      direction: ASC
    summaries:
      prioriteit: Sum
      prijs: Average
      gekocht: Earliest
`);
    expect(r.groups.map((g) => [g.label, g.rows.map((x) => x.note.title)])).toEqual([
      ["bezig", ["OPNsense", "TrueNAS"]],
      ["klaar", ["Proxmox"]],
    ]);
    expect(r.summaries).toEqual([
      null,
      { label: "Som", value: "6" },
      { label: "Gemiddelde", value: "285.25" },
      { label: "Vroegste", value: "2024-03-01" },
    ]);
    const limited = run('filters: file.hasTag("infra")\nviews:\n  - type: table\n    limit: 2\n    sort:\n      - property: prioriteit\n        direction: DESC');
    expect(titles(limited)).toEqual(["TrueNAS", "Proxmox"]);
    expect([limited.matched, limited.shown]).toEqual([4, 2]);
  });

  it("kiest de weergave en legt uit wat VaultX niet kent", () => {
    const src = `filters: file.hasTag("infra")
formulas:
  foto: image(cover)
  regex: 'file.name.matches(/x/)'
summaries:
  eigen: values.length
views:
  - type: table
    name: Tabel
  - type: cards
    name: Kaarten
    image: cover
    order: [file.name]
    filters: prioriteit > 2
`;
    const r = run(src, { view: "kaarten" });
    expect(r.views).toEqual(["Tabel", "Kaarten"]);
    expect(r.view).toBe("Kaarten");
    expect(titles(r)).toEqual(["TrueNAS"]);
    expect(r.notices).toEqual([
      "Formule foto: image() toont VaultX niet; die kolom blijft leeg.",
      "Formule regex: reguliere uitdrukkingen (/…/) kent VaultX niet; die kolom blijft leeg.",
      "Eigen samenvattingen (eigen) kent VaultX niet; enkel de vaste zoals Sum en Average.",
      'De weergave "cards" toont VaultX als tabel.',
    ]);
    expect(run(src, { view: "Bestaat niet" }).notices).toContain('De weergave "Bestaat niet" staat niet in deze base; dit is de eerste.');
    expect(run('filters: file.foo == 1').notices).toEqual(['Filter: "file.foo == 1" gaf een fout bij Boodschappen: file.foo kent VaultX niet.']);
    expect(run("filters: onbekend(1)").notices).toEqual(['Filter: "onbekend(1)" telt niet mee: de functie onbekend() kent VaultX niet.']);
  });

  it("een base die niet te lezen is, zegt waarom", () => {
    expect(run("filters: [a\nviews: 1").error).toMatch(/^YAML niet te lezen, regel 1/);
    expect(run("- a\n- b").error).toBe("Een base begint met sleutels zoals filters en views.");
    // Leeg: alle notities, op naam.
    const r = run("");
    expect(r.error).toBeUndefined();
    expect(titles(r)).toEqual(["Boodschappen", "OPNsense", "Plan", "Proxmox", "TrueNAS"]);
  });

  it("leest het concept van de open notitie", () => {
    const live = (n: Note) => (n.id === "Boodschappen" ? "---\nstatus: klaar\n---\nmelk #infra" : n.body);
    expect(titles(run('filters: status == "klaar"', { live }))).toEqual(["Boodschappen", "Proxmox"]);
    expect(titles(run('filters: file.hasTag("infra") && file.ext == "md"', { live }))).toEqual(["Boodschappen", "OPNsense", "Proxmox", "TrueNAS"]);
  });

  it("links in cellen wijzen naar de notitie", () => {
    const r = run("filters: buur\nviews:\n  - type: table\n    order: [file.name, buur, file.links]");
    expect(r.groups[0].rows[0].cells[1].parts).toEqual([{ text: "Proxmox", noteId: "Proxmox" }]);
    expect(r.groups[0].rows[0].cells[2].parts).toEqual([{ text: "Proxmox", noteId: "Proxmox" }]);
    const ext = run('filters: file.name == "Proxmox.md"\nformulas:\n  site: link("https://pve.lan:8006", "Beheer")\nviews:\n  - type: table\n    order: [formula.site]');
    expect(ext.groups[0].rows[0].cells[0].parts).toEqual([{ text: "Beheer", url: "https://pve.lan:8006" }]);
  });
});

describe("uitdrukkingen", () => {
  it("leest voorrang, methoden en lijsten", () => {
    expect(parseExpr("1 + 2 * 3 > 6 && !false")).toMatchObject({ t: "bin", op: "&&" });
    expect(() => parseExpr("html(x)")).toThrow(Unsupported);
    expect(() => parseExpr("status.wat()")).toThrow(/\.wat\(\) kent VaultX niet/);
    expect(() => parseExpr("(1 + 2")).toThrow(/"\)" verwacht/);
    const r = run(`filters: file.name == "Proxmox.md"
formulas:
  lijst: '[3, 1, 2].sort().map(value * 10).join("-")'
  som: '[1, 2, 3].reduce(acc + value, 0)'
  min: min(4, prioriteit, 9)
  kort: '"vaultx".slice(0, 5).upper().title()'
  als: 'if(prijs > 1000, "duur", "goed")'
  aantal: file.tags.length
views:
  - type: table
    order: [formula.lijst, formula.som, formula.min, formula.kort, formula.als, formula.aantal]
`);
    expect(cells(r)).toEqual([["10-20-30", "6", "2", "VAULT", "goed", "2"]]);
  });

  it("datums: lezen, rekenen en opmaken", () => {
    const d = parseDate("2026-12-08 14:05")!;
    expect(d).toBeInstanceOf(BDate);
    expect(formatDate(d, "dddd D MMMM YYYY [om] HH:mm")).toBe("dinsdag 8 december 2026 om 14:05");
    expect(parseDate("8/12/2026")).toBeNull();
    const r = run(`filters: file.name == "Proxmox.md"
formulas:
  later: (gekocht + "1M").format("YYYY-MM-DD")
  terug: (gekocht - "1 week").format("YYYY-MM-DD")
  rel: (now() - "2 hours").relative()
views:
  - type: table
    order: [formula.later, formula.terug, formula.rel]
`);
    expect(cells(r)).toEqual([["2024-04-01", "2024-02-23", "2 uur geleden"]]);
  });
});
