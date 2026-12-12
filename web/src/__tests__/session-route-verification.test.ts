// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SignJWT } from "jose";
import { NextRequest } from "next/server";

const SECRET = "a-test-jwt-secret-that-is-long-enough-for-hs256";

function hs256Token(opts: { audience?: string; issuer?: string } = {}) {
  const builder = new SignJWT({ sub: "user-123" }).setProtectedHeader({ alg: "HS256" });
  if (opts.audience) builder.setAudience(opts.audience);
  if (opts.issuer) builder.setIssuer(opts.issuer);
  return builder.sign(new TextEncoder().encode(SECRET));
}

function sessionRequest(accessToken: string) {
  return new NextRequest("http://localhost/api/auth/session", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ accessToken }),
  });
}

describe("session route token verification (WEB-006)", () => {
  beforeEach(() => {
    vi.stubEnv("NODE_ENV", "test");
    vi.stubEnv("SUPABASE_JWT_SECRET", SECRET);
    vi.stubEnv("SUPABASE_JWT_JWK", "");
    vi.stubEnv("SUPABASE_JWT_ISSUER", "");
    vi.resetModules();
  });

  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  async function post(req: NextRequest) {
    const route = await import("@/app/api/auth/session/route");
    return route.POST(req);
  }

  it("accepts a valid HS256 token using the configured secret", async () => {
    const token = await hs256Token({ audience: "authenticated" });
    const res = await post(sessionRequest(token));
    expect(res.status).toBe(200);
    expect(res.cookies.get("__session")?.value).toBe(token);
    expect(res.cookies.get("__csrf")?.value).toBeTruthy();
  });

  it("rejects a token with the wrong audience", async () => {
    const token = await hs256Token({ audience: "someone-else" });
    const res = await post(sessionRequest(token));
    expect(res.status).toBe(401);
  });

  it("enforces a configured issuer when present", async () => {
    vi.stubEnv("SUPABASE_JWT_ISSUER", "https://expected.supabase.co/auth/v1");
    const token = await hs256Token({
      audience: "authenticated",
      issuer: "https://wrong.supabase.co/auth/v1",
    });
    const res = await post(sessionRequest(token));
    expect(res.status).toBe(401);
  });

  it("fails closed in production when no signing secret is configured", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("SUPABASE_JWT_SECRET", "");
    const token = await hs256Token({ audience: "authenticated" });
    const res = await post(sessionRequest(token));
    expect(res.status).toBe(401);
  });

  it("rejects unsupported signing algorithms", async () => {
    const token = await new SignJWT({ sub: "user-123", aud: "authenticated" })
      .setProtectedHeader({ alg: "HS384" })
      .sign(new TextEncoder().encode(SECRET));
    const res = await post(sessionRequest(token));
    expect(res.status).toBe(401);
  });
});
