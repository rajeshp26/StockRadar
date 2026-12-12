// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

import {
  CSRF_COOKIE_NAME,
  CSRF_HEADER_NAME,
  generateCsrfToken,
  validateRequestCsrf,
} from "@/lib/csrf";

function mutationRequest(headerToken: string | null, cookieToken: string | null, session = true) {
  const headers = new Headers();
  headers.set("content-type", "application/json");
  headers.set("x-requested-with", "XMLHttpRequest");
  if (headerToken) headers.set(CSRF_HEADER_NAME, headerToken);
  const cookies: string[] = [];
  if (cookieToken) cookies.push(`${CSRF_COOKIE_NAME}=${cookieToken}`);
  if (session) cookies.push("__session=test-session-token");
  if (cookies.length) headers.set("cookie", cookies.join("; "));
  return new NextRequest("http://localhost/api/proxy/users/me", {
    method: "PATCH",
    headers,
  });
}

describe("HMAC double-submit validator (WEB-003)", () => {
  it("accepts a matching, correctly signed token pair", () => {
    const token = generateCsrfToken();
    expect(validateRequestCsrf(mutationRequest(token, token))).toBe(true);
  });

  it("rejects a missing header or cookie", () => {
    const token = generateCsrfToken();
    expect(validateRequestCsrf(mutationRequest(null, token))).toBe(false);
    expect(validateRequestCsrf(mutationRequest(token, null))).toBe(false);
  });

  it("rejects two different valid tokens", () => {
    expect(
      validateRequestCsrf(mutationRequest(generateCsrfToken(), generateCsrfToken()))
    ).toBe(false);
  });

  it("rejects matching but unsigned/tampered tokens", () => {
    expect(validateRequestCsrf(mutationRequest("garbage.token", "garbage.token"))).toBe(false);
    const token = generateCsrfToken();
    const tampered = `${token.slice(0, -1)}${token.endsWith("a") ? "b" : "a"}`;
    expect(validateRequestCsrf(mutationRequest(tampered, tampered))).toBe(false);
  });
});

describe("proxy mutation path enforces CSRF (WEB-003)", () => {
  const fetchMock = vi.fn();

  beforeEach(async () => {
    fetchMock.mockReset();
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ ok: true }), {
        status: 200,
        headers: { "content-type": "application/json" },
      })
    );
    vi.stubGlobal("fetch", fetchMock);
    vi.doMock("next/headers", () => ({
      cookies: async () => ({
        get: (name: string) =>
          name === "__session" ? { value: "test-session-token" } : undefined,
      }),
    }));
    vi.resetModules();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.doUnmock("next/headers");
    vi.resetModules();
  });

  async function post(request: NextRequest) {
    const route = await import("@/app/api/proxy/[...path]/route");
    return route.POST(request, { params: Promise.resolve({ path: ["users", "me"] }) });
  }

  it("returns 403 when the CSRF token is absent", async () => {
    const res = await post(mutationRequest(null, null));
    expect(res.status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("returns 403 when the CSRF token is invalid", async () => {
    const res = await post(mutationRequest("garbage.token", "garbage.token"));
    expect(res.status).toBe(403);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards the request upstream when the CSRF token is valid", async () => {
    const token = generateCsrfToken();
    const res = await post(mutationRequest(token, token));
    expect(res.status).toBe(200);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
