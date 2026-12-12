import { describe, expect, it } from "vitest";

import { escapeHtml, renderMarkdown } from "@/lib/legal-markdown";

describe("legal markdown sanitisation (WEB-010)", () => {
  it("escapes raw H1 text", () => {
    const html = renderMarkdown("# <img src=x onerror=alert(1)>");
    expect(html).toContain("&lt;img");
    expect(html).not.toContain("<img");
  });

  it("allows only safe link protocols", () => {
    const ok = renderMarkdown("[Terms](https://example.com/terms)");
    expect(ok).toContain('href="https://example.com/terms"');

    for (const bad of ["javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,x"]) {
      const html = renderMarkdown(`[Click](${bad})`);
      expect(html).not.toContain("<a href");
      expect(html).not.toContain(bad.replace(":", "&#"));
    }
  });

  it("escapes quotes so attributes cannot be broken out of", () => {
    expect(escapeHtml('" onmouseover="alert(1)')).toBe(
      "&quot; onmouseover=&quot;alert(1)",
    );
  });
});
