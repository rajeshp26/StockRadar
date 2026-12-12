import { describe, expect, it } from "vitest";

import {
  LOCAL_DEV_EC_JWK,
  resolveSessionVerifyConfig,
} from "@/lib/session-verify-config";

describe("session verification config (WEB-006)", () => {
  it("uses the local EC JWK only outside production when no JWK is configured", () => {
    const dev = resolveSessionVerifyConfig({ NODE_ENV: "development" });
    expect(dev.ecJwk).toEqual(LOCAL_DEV_EC_JWK);
    expect(dev.jwtSecret).toBeNull();
    expect(dev.issuer).toBeNull();

    const test = resolveSessionVerifyConfig({ NODE_ENV: "test" });
    expect(test.ecJwk).toEqual(LOCAL_DEV_EC_JWK);
  });

  it("does not expose the local JWK in production and requires a signing config", () => {
    expect(() =>
      resolveSessionVerifyConfig({ NODE_ENV: "production" })
    ).toThrow(/SUPABASE_JWT_SECRET or SUPABASE_JWT_JWK/);

    const prod = resolveSessionVerifyConfig({
      NODE_ENV: "production",
      SUPABASE_JWT_SECRET: "configured-secret-value",
    });
    expect(prod.jwtSecret).toBe("configured-secret-value");
    expect(prod.ecJwk).toBeNull();
  });

  it("honours an explicitly configured JWK in any environment", () => {
    const jwk = { kty: "EC", crv: "P-256", x: "abc", y: "def" };
    const config = resolveSessionVerifyConfig({
      NODE_ENV: "production",
      SUPABASE_JWT_JWK: JSON.stringify(jwk),
    });
    expect(config.ecJwk).toEqual(jwk);
  });

  it("rejects a malformed JWK instead of silently falling back", () => {
    expect(() =>
      resolveSessionVerifyConfig({
        NODE_ENV: "development",
        SUPABASE_JWT_JWK: "not json",
      })
    ).toThrow(/valid JSON JWK/);
  });

  it("trims and exposes the optional issuer", () => {
    const config = resolveSessionVerifyConfig({
      NODE_ENV: "test",
      SUPABASE_JWT_ISSUER: "  https://project.supabase.co/auth/v1  ",
    });
    expect(config.issuer).toBe("https://project.supabase.co/auth/v1");
  });
});
