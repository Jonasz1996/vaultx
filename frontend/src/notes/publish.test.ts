// @vitest-environment jsdom
// jsdom: in happy-dom geeft DOMPurify de HTML ongefilterd terug (isSupported is daar false).
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { opensWithTitle, publicHtml } from "../pages/PublishedNote";
import { renderBody, renderNote } from "./markdown";
import { buildIndex, type Note } from "./model";
import { byteLength, cleanForPublish, fitImages, MAX_BYTES, preparePublish, publishedToken } from "./publish";
import { setLocale } from "../i18n";

// These tests check the Dutch texts.
beforeAll(() => setLocale("nl"));
afterAll(() => setLocale("en"));

const labels = { secret: "[verborgen]", tooBig: "[afbeelding weggelaten]" };
const PNG = "data:image/png;base64," + "A".repeat(400);

function note(id: string, title: string, body: string): Note {
  return { v: 1, id, title, folder: "", body, pinned: false, revision: 1, created_at: "", updated_at: "", deleted_at: null };
}

function html(root: DocumentFragment): string {
  const div = document.createElement("div");
  div.append(root.cloneNode(true));
  return div.innerHTML;
}

describe("cleanForPublish", () => {
  const index = buildIndex([
    note("a", "Runbook", ""),
    note("b", "Wachtwoorden", "Het geheime wachtwoord van de NAS"),
  ]);
  const ctx = { index, apps: [], self: "a" };

  it("maakt van links naar notities en tags gewone tekst en laat geheimen en ids weg", () => {
    const body = [
      "Zie [[Wachtwoorden]] en [[Bestaat niet]] #ops",
      "",
      "Code: ||hunter2||",
      "",
      "- [x] klaar",
      "- [ ] nog doen",
      "",
      "[extern](https://example.org/doc) en [intern](/vault)",
    ].join("\n");
    const rendered = renderNote(body, ctx).html;
    const out = cleanForPublish(rendered, labels);
    const text = html(out.root);
    expect(out.secrets).toBe(1);
    expect(text).not.toContain("hunter2");
    expect(text).toContain('<span class="secret-omitted">[verborgen]</span>');
    expect(text).not.toMatch(/data-|<input|<button|tabindex/);
    expect(text).toContain('<span class="wikilink">Wachtwoorden</span>');
    expect(text).toContain("Bestaat niet");
    expect(text).toContain('<span class="tag">#ops</span>');
    expect(text).toContain("☑");
    expect(text).toContain("☐");
    expect(text).toContain('href="https://example.org/doc"');
    expect(text).toContain('rel="noopener noreferrer nofollow"');
    expect(text).not.toContain('href="/vault"');
    expect(text).toContain("intern");
  });

  it("telt ingesloten notities en bijlagen, en haalt knoppen en afbeeldingen van elders weg", () => {
    const rendered =
      '<div class="embed"><div class="embed-title"><a class="wikilink" data-note="b">Wachtwoorden</a></div><p>tekst</p></div>' +
      '<p><a class="file-link" data-file="f1" title="Ontsleutelen">📎 contract.pdf</a></p>' +
      '<p><span class="file-loading">Afbeelding x.png ontsleutelen…</span></p>' +
      `<p><img class="note-img" src="${PNG}" alt="schema"><img src="https://tracker.example/pixel.png" alt="extern"></p>` +
      '<div class="code-block"><button type="button" class="code-copy">Kopiëren</button><pre><code>ls</code></pre></div>';
    const out = cleanForPublish(rendered, labels);
    const text = html(out.root);
    expect(out.embeds).toBe(1);
    expect(out.files).toBe(1);
    expect(out.loading).toBe(1);
    expect(text).not.toContain("<button");
    expect(text).not.toContain("file-loading");
    expect(text).not.toContain("tracker.example");
    expect(text).toContain('<span class="embed-missing">extern</span>');
    expect(text).toContain(`src="${PNG}"`);
    expect(text).toContain('<span class="file-link">📎 contract.pdf</span>');
  });
});

describe("fitImages", () => {
  it("haalt de grootste afbeeldingen eerst weg tot de pagina past", () => {
    const big = "data:image/png;base64," + "B".repeat(5000);
    const small = "data:image/png;base64," + "C".repeat(500);
    const { root } = cleanForPublish(`<p>tekst</p><img src="${small}"><img src="${big}">`, labels);
    const fit = fitImages(root, labels, 2000);
    expect(fit.dropped).toBe(1);
    expect(fit.html).toContain(small);
    expect(fit.html).not.toContain(big);
    expect(fit.html).toContain("[afbeelding weggelaten]");
    expect(fit.bytes).toBe(byteLength(fit.html));
    expect(fit.bytes).toBeLessThanOrEqual(2000);
  });

  it("past alles, dan blijft alles", async () => {
    const out = await preparePublish(`<p>Hallo <strong>wereld</strong></p><img src="${PNG}">`, labels);
    expect(out.dropped).toBe(0);
    expect(out.html).toContain(PNG);
    expect(out.bytes).toBeLessThan(MAX_BYTES);
  });
});

describe("publicHtml (de publieke pagina zuivert opnieuw)", () => {
  it("laat niets uitvoeren en niets van elders laden", () => {
    const out = publicHtml(
      [
        '<img src=x onerror="alert(1)">',
        '<img src="https://tracker.example/pixel.png">',
        `<img src="${PNG}" alt="ok">`,
        '<a href="javascript:alert(1)">js</a>',
        '<a href="/vault">kluis</a>',
        '<a href="https://example.org/">extern</a>',
        '<a href="#footnote-1">1</a>',
        "<script>alert(1)</script>",
        '<iframe src="https://example.org"></iframe>',
        "<style>body{display:none}</style>",
        '<form action="https://example.org"><input name="x"><button>Go</button></form>',
        '<p style="position:fixed">opmaak</p>',
      ].join(""),
    );
    expect(out).not.toMatch(/onerror|javascript:|<script|<iframe|<style|<form|<input|<button|style=|tracker\.example/);
    expect(out).toContain(`src="${PNG}"`);
    expect(out).toContain('<a href="https://example.org/" target="_blank" rel="noopener noreferrer nofollow">extern</a>');
    expect(out).toContain('<a href="#footnote-1">1</a>');
    expect(out).toContain("<a>kluis</a>");
    expect(out).toContain("opmaak");
  });

  it("toont de titel geen twee keer als de notitie ermee begint", () => {
    expect(opensWithTitle("<h1>Wifi thuis</h1><p>x</p>", "Wifi thuis")).toBe(true);
    expect(opensWithTitle("<h1>Iets anders</h1>", "Wifi thuis")).toBe(false);
    expect(opensWithTitle("<p>tekst</p><h1>Wifi thuis</h1>", "Wifi thuis")).toBe(false);
  });

  it("verandert niets aan de weergave van Notities zelf", () => {
    // De hooks van de publieke pagina zitten op een eigen DOMPurify.
    expect(renderBody("[kluis](/vault)", { index: buildIndex([]), apps: [] })).toContain('href="/vault"');
  });
});

describe("publishedToken", () => {
  it("leest enkel een geldig token uit het #-deel", () => {
    const token = "A".repeat(43);
    expect(publishedToken(`#${token}`)).toBe(token);
    expect(publishedToken("#kort")).toBe("");
    expect(publishedToken("")).toBe("");
    expect(publishedToken("#met spatie en meer tekens erbij")).toBe("");
  });
});
