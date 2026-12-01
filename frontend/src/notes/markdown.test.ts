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
