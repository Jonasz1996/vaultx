// @vitest-environment jsdom
// jsdom: in happy-dom geeft DOMPurify de HTML ongefilterd terug (isSupported is daar false).
import { describe, expect, it } from "vitest";
import { renderBody } from "./markdown";
import { buildIndex } from "./model";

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
