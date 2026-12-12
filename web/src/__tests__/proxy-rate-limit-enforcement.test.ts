// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NextRequest } from "next/server";

import {
  CSRF_COOKIE_NAME,
  CSRF_HEADER_NAME,
  generateCsrfToken,
} from "@/lib/csrf";

const { enforceMock } = vi.hoisted(() => ({ enforceMock: vi.fn() }));
const fetchMock = vi.fn();

function mutationRequest() {
  const token = generateCsrfToken();
  const headers = new Headers();
  headers.set("content-type", "application/json");
  headers.set("x-requested-with", "XMLHttpRequest");
  headers.set(CSRF_HEADER_NAME, token);
  headers.set("cookie", `${CSRF_COOKIE_NAME}=${token}; __session=test-session-token`);
  return new NextRequest("http://localhost/api/proxy/users/me", {
    method: "POST",
    headers,
    body: "{}",
  });
}

describe("proxy rate-limit enforcement (WEB-021)", () => {
  beforeEach(async () => {
    vi.stubEnv("NODE_ENV", "test");
    vi.stubEnv("CSRF_SECRET", "test-csrf-secret-for-rate-limit-tests");
    enforceMock.mockReset();
    fetchMock.mockReset();
    fetchMock.mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    vi.doMock("next/headers", () => ({
      cookies: async () => ({
        get: (name: string) =>
          name === "__session" ? { value: "test-session-token" } : undefined,
      }),
    }));
    vi.doMock("@/lib/proxy-rate-limit", () => ({
      enforceProxyRateLimit: enforceMock,
    }));
    vi.resetModules();
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
    vi.doUnmock("next/headers");
    vi.doUnmock("@/lib/proxy-rate-limit");
    vi.restoreAllMocks();
    vi.resetModules();
  });

  async function post() {
    const route = await import("@/app/api/proxy/[...path]/route");
    return route.POST(mutationRequest(), {
      params: Promise.resolve({ path: ["users", "me"] }),
    });
  }

  it("returns 429 with Retry-After before touching the upstream", async () => {
    enforceMock.mockResolvedValue({ allowed: false, tier: "write", retryAfterSeconds: 10 });
    const res = await post();

    expect(res.status).toBe(429);
    expect(res.headers.get("Retry-After")).toBe("10");
    expect(await res.json()).toEqual({ detail: "Too many requests" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("fails closed when the limiter backend throws", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    enforceMock.mockRejectedValue(new Error("redis unreachable"));
    const res = await post();

    expect(res.status).toBe(503);
    expect(await res.json()).toEqual({ detail: "Rate limiter temporarily unavailable" });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("forwards an allowed request upstream", async () => {
    enforceMock.mockResolvedValue({ allowed: true, tier: "write", retryAfterSeconds: 10 });
    const res = await post();

    expect(res.status).toBe(200);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
