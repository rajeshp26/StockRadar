// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

import {
  CSRF_COOKIE_NAME,
  CSRF_HEADER_NAME,
  generateCsrfToken,
} from "@/lib/csrf";

const fetchMock = vi.fn();

function mutationRequest(body: string, declaredLength?: number) {
  const token = generateCsrfToken();
  const headers = new Headers();
  headers.set("content-type", "application/json");
  headers.set("x-requested-with", "XMLHttpRequest");
  headers.set(CSRF_HEADER_NAME, token);
  if (declaredLength !== undefined) {
    headers.set("content-length", String(declaredLength));
  }
  headers.set("cookie", `${CSRF_COOKIE_NAME}=${token}; __session=test-session-token`);
  return new NextRequest("http://localhost/api/proxy/users/me", {
    method: "POST",
    headers,
    body,
  });
}

describe("proxy body limits & error hygiene (WEB-008)", () => {
  beforeEach(async () => {
    vi.stubEnv("NODE_ENV", "test");
    vi.stubEnv("CSRF_SECRET", "test-csrf-secret-for-proxy-tests");
    vi.stubEnv("PROXY_MAX_BODY_BYTES", "32");
    vi.stubEnv("PROXY_DEBUG_LOGS", "false");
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
    vi.unstubAllEnvs();
    vi.doUnmock("next/headers");
    vi.restoreAllMocks();
    vi.resetModules();
  });

  async function post(req: NextRequest) {
    const route = await import("@/app/api/proxy/[...path]/route");
    return route.POST(req, {
      params: Promise.resolve({ path: ["users", "me"] }),
    });
  }

  it("rejects a body whose declared Content-Length exceeds the cap", async () => {
    const res = await post(mutationRequest("{}", 9_999));
    expect(res.status).toBe(413);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("rejects an actually oversized body even when the declared length is small", async () => {
    const res = await post(mutationRequest("x".repeat(100), 2));
    expect(res.status).toBe(413);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards a body within the cap", async () => {
    const res = await post(mutationRequest("{}"));
    expect(res.status).toBe(200);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("returns a generic 502 without leaking upstream error text", async () => {
    fetchMock.mockRejectedValueOnce(
      new Error("ECONNREFUSED internal-host:8001 /secret/path")
    );
    const res = await post(mutationRequest("{}"));
    expect(res.status).toBe(502);
    const body = await res.json();
    expect(body).toEqual({ detail: "Bridge encountered an upstream error" });
    expect(JSON.stringify(body)).not.toContain("internal-host");
    expect(JSON.stringify(body)).not.toContain("ECONNREFUSED");
  });

  it("omits PROXY-DEBUG logs by default", async () => {
    const logSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    await post(mutationRequest("{}"));
    expect(logSpy.mock.calls.flat().join(" ")).not.toContain("[PROXY-DEBUG]");
    logSpy.mockRestore();
  });

  it("emits PROXY-DEBUG only when explicitly enabled outside production", async () => {
    vi.stubEnv("PROXY_DEBUG_LOGS", "true");
    vi.resetModules();
    const logSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    await post(mutationRequest("{}"));
    expect(logSpy.mock.calls.flat().join(" ")).toContain("[PROXY-DEBUG]");
    logSpy.mockRestore();
  });

  it("ignores PROXY_DEBUG_LOGS in production", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("PROXY_DEBUG_LOGS", "true");
    vi.resetModules();
    const logSpy = vi.spyOn(console, "log").mockImplementation(() => {});
    await post(mutationRequest("{}"));
    expect(logSpy.mock.calls.flat().join(" ")).not.toContain("[PROXY-DEBUG]");
    logSpy.mockRestore();
  });
});
