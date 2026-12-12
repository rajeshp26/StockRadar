// @vitest-environment node
import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { middleware } from "@/middleware";

function documentRequest() {
  return new NextRequest("http://localhost/login", {
    headers: { accept: "text/html,application/xhtml+xml" },
  });
}

function directive(header: string, name: string): string {
  return (
    header
      .split(";")
      .map((part) => part.trim())
      .find((part) => part.startsWith(`${name} `)) ?? ""
  );
}

function nonceFrom(csp: string): string {
  const match = csp.match(/'nonce-([^']+)'/);
  if (!match) throw new Error(`no nonce in CSP: ${csp}`);
  return match[1];
}

describe("production CSP nonce (WEB-011)", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
  });

  it("emits a fresh nonce and forwards it to the renderer", () => {
    vi.stubEnv("NODE_ENV", "production");
    const first = middleware(documentRequest());
    const second = middleware(documentRequest());

    const csp = first.headers.get("Content-Security-Policy") ?? "";
    const nonce = nonceFrom(csp);

    expect(csp).toContain(`'nonce-${nonce}' 'strict-dynamic'`);
    expect(directive(csp, "script-src")).not.toContain("unsafe-inline");
    expect(nonceFrom(second.headers.get("Content-Security-Policy") ?? "")).not.toBe(nonce);

    // Next.js reads these internal headers when rendering the document.
    expect(first.headers.get("x-middleware-request-x-nonce")).toBe(nonce);
    expect(first.headers.get("x-middleware-request-content-security-policy")).toContain(
      `'nonce-${nonce}'`,
    );
    expect(first.headers.get("Cache-Control")).toBe("private, no-store");
  });

  it("keeps runtime-injected styles working", () => {
    vi.stubEnv("NODE_ENV", "production");
    const csp = middleware(documentRequest()).headers.get("Content-Security-Policy") ?? "";

    expect(directive(csp, "style-src")).toBe("style-src 'self' 'unsafe-inline'");
    expect(directive(csp, "object-src")).toBe("object-src 'none'");
    expect(directive(csp, "frame-ancestors")).toBe("frame-ancestors 'none'");
  });

  it("honours report-only mode while still forwarding the nonce", () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("NEXT_PUBLIC_CSP_REPORT_ONLY", "true");
    const response = middleware(documentRequest());

    expect(response.headers.get("Content-Security-Policy")).toBeNull();
    expect(response.headers.get("Content-Security-Policy-Report-Only")).toContain("nonce-");
    expect(response.headers.get("x-middleware-request-x-nonce")).toBeTruthy();
  });

  it("uses the permissive dev CSP without a nonce", () => {
    vi.stubEnv("NODE_ENV", "development");
    const response = middleware(documentRequest());
    const csp = response.headers.get("Content-Security-Policy") ?? "";

    expect(csp).toContain("'unsafe-inline' 'unsafe-eval'");
    expect(csp).not.toContain("nonce-");
    expect(response.headers.get("x-middleware-request-x-nonce")).toBeNull();
  });
});
