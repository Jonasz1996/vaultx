// @vitest-environment jsdom
// jsdom: in happy-dom geeft DOMPurify de HTML ongefilterd terug (isSupported is daar false).
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { runBase } from "./bases";
import { renderDrawing } from "./excalidraw";
import { renderBody, renderNote, type RenderContext } from "./markdown";
import { buildIndex, isExcalidraw, type Note } from "./model";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const ctx = { index: buildIndex([]), apps: [] };

describe("markdown: XSS", () => {
  it("DOMPurify werkt in deze omgeving", async () => {
    const { default: DOMPurify } = await import("dompurify");
    expect(DOMPurify.isSupported).toBe(true);
  });

  const cases = [
    '<img src=x onerror="alert(1)">',
    "<script>alert(1)</script>",
    "[klik](javascript:alert(1))",
    '<a href="javascript:alert(1)">x</a>',
    '<svg><script>alert(1)</script></svg>',
    '<iframe src="https://evil.example"></iframe>',
    "![x](javascript:alert(1))",
  ];
  for (const src of cases) {
    it(`maakt onschadelijk: ${src}`, () => {
      const html = renderBody(src, ctx).toLowerCase();
      expect(html).not.toMatch(/<script|onerror=|javascript:|<iframe/);
    });
  }

  // style-attributen laat DOMPurify staan (KaTeX gebruikt ze); browsers voeren geen javascript: uit in
  // CSS, en de CSP (style-src 'self') blokkeert inline stijlen toch.

  it("laat gewone opmaak staan", () => {
    const html = renderBody("**vet** en `code`", ctx);
    expect(html).toContain("<strong>vet</strong>");
    expect(html).toContain("<code>code</code>");
  });
});

describe("markdown: blok-ID's (Obsidian ^id)", () => {
  const note = (title: string, body: string) => ({
    v: 1 as const,
    title,
    folder: "",
    body,
    pinned: false,
    id: title,
    revision: 1,
    created_at: "",
    updated_at: "",
    deleted_at: null,
  });
  const bron = note(
    "Bron",
    ["# Bron", "", "Eerste alinea.", "Tweede regel van de alinea. ^kern", "", "- punt een", "- punt twee ^lijst", "", "| a | b |", "|---|---|", "| 1 | 2 |", "", "^tabel", "", "```", "code ^niet", "```"].join("\n"),
  );
  const idx = buildIndex([bron]);
  const c = { index: idx, apps: [] };

  it("verbergt het ID en zet een anker", () => {
    const html = renderBody(bron.body, c);
    expect(html).not.toContain("^kern");
    expect(html).toContain('data-heading="kern"');
    expect(html).toContain('data-heading="lijst"');
    expect(html).toContain("code ^niet");
  });

  it("sluit een alinea, lijstitem en tabel in", () => {
    const alinea = renderBody("![[Bron#^kern]]", c);
    expect(alinea).toContain("Eerste alinea.");
    expect(alinea).toContain("Tweede regel");
    expect(alinea).not.toContain("punt een");
    const lijst = renderBody("![[Bron#^lijst]]", c);
    expect(lijst).toContain("punt twee");
    expect(lijst).not.toContain("punt een");
    const tabel = renderBody("![[Bron#^tabel]]", c);
    expect(tabel).toContain("<table");
    expect(renderBody("![[Bron#^weg]]", c)).toContain("niet gevonden");
  });

  it("linkt naar het blok", () => {
    expect(renderBody("[[Bron#^kern]]", c)).toContain('data-heading="kern"');
  });
});

describe("markdown: Obsidian-syntaxis (backlog 63)", () => {
  const note = (title: string, body: string) => ({
    v: 1 as const,
    title,
    folder: "",
    body,
    pinned: false,
    id: title,
    revision: 1,
    created_at: "",
    updated_at: "",
    deleted_at: null,
  });
  const c = { index: buildIndex([note("Met", "---\nstatus: klaar\n---\n# Met\n\ninhoud")]), apps: [] };

  it("inline voetnoot ^[...] wordt een genummerde voetnoot, niet in code", () => {
    const html = renderBody("Tekst.^[uitleg hier] en `code^[niet]`", c);
    expect(html).toContain("uitleg hier");
    expect(html).toMatch(/<sup>.*1<\/a><\/sup>/);
    expect(html).toContain("<code>code^[niet]</code>");
  });

  it("enkele regeleinde is een <br> zoals in Obsidian", () => {
    expect(renderBody("een\ntwee", c)).toContain("een<br>twee");
  });

  it("takenstatussen [/] en [-] zonder dat de nummering van gewone taken verschuift", () => {
    const html = renderBody("- [/] bezig\n- [-] weg\n- [ ] open", c);
    expect(html).toContain('class="task-status task-progress"');
    expect(html).toContain('class="task-status task-cancelled"');
    expect(html).toContain('data-task="0"');
    expect(html).not.toContain('data-task="1"');
  });

  it("insluiten toont geen eigenschappen", () => {
    const html = renderBody("![[Met]]", c);
    expect(html).toContain("inhoud");
    expect(html).not.toContain("status: klaar");
  });
});

describe("markdown: callouts met regeleinden", () => {
  it("titel en inhoud blijven gescheiden nu een regeleinde een <br> is", () => {
    const html = renderBody("> [!info]- Callouts\n> eerste regel\n> tweede regel", ctx);
    expect(html).toContain('<summary class="callout-title">Callouts</summary>');
    expect(html).toContain("<p>eerste regel<br>tweede regel</p>");
  });
});

describe("markdown: Obsidian Bases (backlog 173)", () => {
  const note = (title: string, body: string): Note => ({
    v: 1,
    title,
    folder: "Boeken",
    body,
    pinned: false,
    id: title,
    revision: 1,
    created_at: "2026-11-01T10:00:00Z",
    updated_at: "2026-12-01T10:00:00Z",
    deleted_at: null,
  });
  const index = buildIndex([
    note("Dune", "---\nstatus: gelezen\nscore: 5\n---\n#boek"),
    note("Solaris", "---\nstatus: <img src=x onerror=alert(1)>\nscore: 3\n---\n#boek"),
  ]);
  const yaml = 'filters: file.hasTag("boek")\nviews:\n  - type: table\n    name: Alles\n    order: [file.name, status, score]\n    summaries:\n      score: Average\n  - type: cards\n    name: Kaarten\n';
  const bases: RenderContext["bases"] = (source, opts) => runBase(source, index, { view: opts.view ?? undefined });
  const requested: string[] = [];
  let loaded = false;
  const files: RenderContext["files"] = {
    find: (name) => (name.toLowerCase() === "boeken.base" ? { id: "f1", name: "Bases/Boeken.base", size: 200, created_at: "" } : null),
    dataUrl: () => (loaded ? `data:application/octet-stream;base64,${btoa(String.fromCharCode(...new TextEncoder().encode(yaml)))}` : undefined),
    request: (id) => requested.push(id),
    broken: () => false,
  };
  const c: RenderContext = { index, apps: [], bases, files };

  it("een ```base-blok wordt een tabel met links, samenvatting en uitleg", () => {
    const html = renderBody("```base\n" + yaml + "```", c);
    expect(html).toContain('class="dataview base-view"');
    expect(html).toContain('<a class="wikilink" data-note="Dune">Dune</a>');
    expect(html).toMatch(/<tfoot>.*Gemiddelde<\/span> 4<\/td>/);
    expect(html).toContain("Weergave Alles · 2 resultaten · ook: Kaarten");
    expect(html).not.toContain("<img");
    expect(html).toContain("&lt;img src=x onerror=alert(1)&gt;");
  });

  it("![[Boeken.base#Kaarten]] ontsleutelt de bijlage en toont die weergave", () => {
    loaded = false;
    expect(renderBody("![[Boeken.base#Kaarten]]", c)).toContain("Base Bases/Boeken.base ontsleutelen…");
    expect(requested).toEqual(["f1"]);
    loaded = true;
    const html = renderBody("![[Boeken.base#Kaarten]]", c);
    expect(html).toContain('<div class="embed-title">Boeken › Kaarten</div>');
    expect(html).toContain('<li>De weergave "cards" toont VaultX als tabel.</li>');
  });

  it("zonder de plugin blijft het broncode en een bijlage", () => {
    const off = { ...c, bases: undefined };
    expect(renderBody("```base\nfilters: x\n```", off)).toContain('class="code-block"');
    loaded = true;
    expect(renderBody("![[Boeken.base]]", off)).toContain('class="file-link"');
  });
});

describe("markdown: Excalidraw-tekeningen (plugin excalidraw, backlog 196)", () => {
  const scene = (text: string) =>
    JSON.stringify({
      type: "excalidraw",
      elements: [
        { type: "rectangle", x: 0, y: 0, width: 120, height: 60, strokeColor: "#1e1e1e" },
        { type: "text", x: 10, y: 20, width: 100, height: 25, text, fontSize: 20 },
        { type: "image", x: 200, y: 0, width: 40, height: 40, fileId: "f0to" },
      ],
      appState: { viewBackgroundColor: "#ffffff" },
      files: {},
    });
  const drawingMd = (text: string) =>
    "---\nexcalidraw-plugin: parsed\ntags: [excalidraw]\n---\n" +
    "==⚠  Switch to EXCALIDRAW VIEW in the MORE OPTIONS menu of this document. ⚠== You can decompress Drawing data with the command palette: 'Decompress current Excalidraw file'. For more info check in plugin settings under 'Saving'\n\n" +
    "Uitleg over **het netwerk**.\n\n# Excalidraw Data\n\n## Text Elements\n" + text + " ^abc\n\n## Embedded Files\nf0to: [[foto.png]]\n\n" +
    "%%\n## Drawing\n```json\n" + scene(text) + "\n```\n%%";
  const mk = (title: string, folder: string, body: string): Note => ({
    v: 1,
    title,
    folder,
    body,
    pinned: false,
    id: title,
    revision: 1,
    created_at: "",
    updated_at: "",
    deleted_at: null,
  });
  const schets = mk("Schets.excalidraw", "Tekeningen", drawingMd("Router <b>kelder</b>"));
  const gewoon = mk("Gewoon", "", "# Gewoon\n\n## Drawing\nGeen tekening.");
  const index = buildIndex([schets, gewoon]);
  const png = "data:image/png;base64,iVBORw0KGgo=";
  const svgExport = "data:image/svg+xml;base64,PHN2Zy8+";
  const legacy = JSON.stringify({ type: "excalidraw", elements: [{ type: "ellipse", x: 0, y: 0, width: 50, height: 50 }] });
  const stored: Record<string, { name: string; url: string }> = {
    foto: { name: "Tekeningen/foto.png", url: png },
    oud: { name: "Archief/Oud.excalidraw", url: `data:application/octet-stream;base64,${btoa(legacy)}` },
  };
  let loaded = new Set<string>();
  const requested: string[] = [];
  const files: RenderContext["files"] = {
    find: (name) => {
      const n = name.toLowerCase();
      const hit = Object.entries(stored).find(([, f]) => f.name.toLowerCase() === n || f.name.toLowerCase().endsWith(`/${n}`));
      return hit ? { id: hit[0], name: hit[1].name, size: 100, created_at: "" } : null;
    },
    dataUrl: (id) => (loaded.has(id) ? stored[id].url : undefined),
    request: (id) => requested.push(id),
    broken: () => false,
  };
  const c: RenderContext = { index, apps: [], files, excalidraw: renderDrawing };

  it("herkent een tekening aan de eigenschappen of aan de naam met een sectie Drawing", () => {
    expect(isExcalidraw(schets)).toBe(true);
    expect(isExcalidraw({ title: "Oud.excalidraw", body: "tekst\n%%\n# Drawing\n{}" })).toBe(true);
    expect(isExcalidraw(gewoon)).toBe(false);
    expect(isExcalidraw({ title: "Plan.excalidraw", body: "Gewoon een notitie." })).toBe(false);
  });

  it("![[Schets.excalidraw]] tekent de tekening, met de teksten en een uitleg", () => {
    loaded = new Set();
    const html = renderBody("![[Schets.excalidraw]]", c);
    expect(html).toContain('<div class="embed excalidraw"><div class="embed-title"><a class="wikilink" data-note="Schets.excalidraw">');
    expect(html).toMatch(/<img class="note-img excalidraw-img" src="data:image\/svg\+xml;base64,[^"]+" alt="Tekening Schets">/);
    expect(html).toContain("Eenvoudige weergave door VaultX (1 afbeelding niet gevonden)");
    expect(html).toContain("<summary>Tekst in de tekening (1)</summary><ul><li>Router &lt;b&gt;kelder&lt;/b&gt;</li></ul>");
    expect(html).not.toContain("<b>kelder");
    expect(requested).toContain("foto"); // de afbeelding uit Embedded Files wordt ontsleuteld
    loaded = new Set(["foto"]);
    expect(renderBody("![[Schets.excalidraw|300]]", c)).toMatch(/alt="Tekening Schets" width="300">/);
    expect(renderBody("![[Schets.excalidraw]]", c)).not.toContain("niet gevonden");
  });

  it("de export uit Obsidian (Auto-export SVG) gaat voor op de eigen weergave", () => {
    stored.export = { name: "Tekeningen/Schets.excalidraw.svg", url: svgExport };
    loaded = new Set(["export"]);
    try {
      const html = renderBody("![[Schets.excalidraw]]", c);
      expect(html).toContain(`<img class="note-img" src="${svgExport}" alt="Tekening Schets">`);
      expect(html).not.toContain("Eenvoudige weergave");
    } finally {
      delete stored.export;
    }
  });

  it("een oudere tekening als bijlage (X.excalidraw): eerst ontsleutelen, dan tekenen; de export X.svg gaat voor", () => {
    loaded = new Set();
    requested.length = 0;
    expect(renderBody("![[Oud.excalidraw]]", c)).toContain("Tekening Archief/Oud.excalidraw ontsleutelen…");
    expect(requested).toEqual(["oud"]);
    loaded = new Set(["oud"]);
    const html = renderBody("![[Oud.excalidraw]]", c);
    expect(html).toContain('<a class="file-link" data-file="oud"');
    expect(html).toMatch(/excalidraw-img" src="data:image\/svg\+xml;base64,[^"]+" alt="Tekening Oud"/);
    stored.oudsvg = { name: "Archief/Oud.svg", url: svgExport };
    loaded.add("oudsvg");
    try {
      expect(renderBody("![[Oud.excalidraw]]", c)).toContain(`src="${svgExport}"`);
    } finally {
      delete stored.oudsvg;
    }
  });

  it("de geopende tekening: de tekening en de eigen tekst erboven, zonder de waarschuwing van de plugin", () => {
    loaded = new Set(["foto"]);
    const { props, html } = renderNote(schets.body, { ...c, self: schets.id });
    expect(props["excalidraw-plugin"]).toBe("parsed");
    expect(html).toMatch(/^<div class="excalidraw"><img class="note-img excalidraw-img"/);
    expect(html).toContain("<p>Uitleg over <strong>het netwerk</strong>.</p>");
    expect(html).not.toContain("Switch to EXCALIDRAW VIEW");
    expect(html).not.toContain("Excalidraw Data");
  });

  it("de tekenmodule laadt nog, of de plugin staat uit", () => {
    const loading = renderBody("![[Schets.excalidraw]]", { ...c, excalidraw: () => null });
    expect(loading).toContain("Tekening Schets laden…");
    const off = { ...c, excalidraw: undefined };
    expect(renderBody("![[Schets.excalidraw]]", off)).not.toContain("excalidraw-img");
    expect(renderNote(schets.body, { ...off, self: schets.id }).html).toContain("Excalidraw Data");
    expect(renderBody("![[Gewoon]]", c)).not.toContain("excalidraw");
  });
});
