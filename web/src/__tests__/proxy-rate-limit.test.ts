// @vitest-environment node
import { NextRequest } from "next/server";
import { describe, expect, it } from "vitest";

import {
  enforceProxyRateLimit,
  rateLimitIdentifier,
} from "@/lib/proxy-rate-limit";

function request(headers: HeadersInit = {}) {
  return new NextRequest("http://localhost/api/proxy/watchlists/stream", { headers });
}

describe("proxy rate-limit identity (WEB-021)", () => {
  it("buckets authenticated callers by a token fingerprint, never the token", () => {
    const token = "session-token-abcdefghijklmnop";
    const key = rateLimitIdentifier(request(), token);

    expect(key).toMatch(/^user:[0-9a-f]{8}$/);
    expect(key).not.toContain(token);
    expect(rateLimitIdentifier(request(), token)).toBe(key);
    expect(rateLimitIdentifier(request(), "a-different-token")).not.toBe(key);
  });

  it("uses only the first forwarded hop when auth is disabled", () => {
    const req = request({ "x-forwarded-for": "198.51.100.7, 10.0.0.1" });
    expect(rateLimitIdentifier(req, null)).toBe("ip:198.51.100.7");
    expect(rateLimitIdentifier(request(), null)).toBe("ip:unknown");
  });

  it("selects the SSE tier for stream paths and exposes a retry window", async () => {
    const decision = await enforceProxyRateLimit(
      request(),
      "GET",
      "watchlists/stream",
      `unique-sse-token-${Date.now()}`,
    );
    expect(decision.tier).toBe("sse");
    expect(decision.retryAfterSeconds).toBe(60);
  });
});
